from __future__ import annotations

import asyncio
import email
import imaplib
import io
import logging
import signal
import zipfile
from datetime import UTC, datetime
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, text

from app.core.config import get_config
from app.core.database import get_session_factory
from app.core.logging import configure_logging
from app.models.job import ProcessingJob
from app.models.mail import Attachment, EmailMessage
from app.services.parsers.detector import detect_file_format
from app.services.parsers.email_body_parser import is_likely_order_email_body
from app.services.settings_service import get_setting_group, open_imap_client, resolve_imap_password
from app.services.storage_service import save_bytes_to_storage
from app.workers.common import listen_pg_channels, update_heartbeat

logger = logging.getLogger(__name__)

SUPPORTED_EXTS = {".xls", ".xlsx", ".xlsm", ".docx", ".pdf", ".csv", ".html", ".htm", ".xml", ".zip"}
SUPPORTED_INNER_EXTS = SUPPORTED_EXTS - {".zip"}
SUPPORTED_MIME_EXT_MAP = {
    "application/pdf": ".pdf",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.ms-excel.sheet.macroenabled.12": ".xlsm",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "text/csv": ".csv",
    "application/csv": ".csv",
}
ZIP_MAX_FILES = 20
ZIP_MAX_TOTAL_BYTES = 50 * 1024 * 1024
IMAP_FETCH_CHUNK_SIZE = 10
IMAP_MAX_UIDS_PER_POLL = 200
IMAP_SOCKET_TIMEOUT_SEC = 45
_DUP_MESSAGE_ID_UIDS: dict[tuple[str, str, int], set[int]] = {}


def _strip_nul(val: str | None) -> str | None:
    if val is None:
        return None
    cleaned = val.replace("\x00", "")
    return cleaned or None


def _decode_mime_header(val: str | None) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out: list[str] = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return "".join(out).replace("\x00", "").replace("\r", "").replace("\n", " ").strip()


def _decode_zip_member_name(info: zipfile.ZipInfo) -> str:
    """Корректно декодирует кириллические имена файлов в ZIP-архивах (Windows CP866 / UTF-8)."""
    raw_name = info.filename
    if info.flag_bits & 0x800:
        return raw_name
    try:
        raw_bytes = raw_name.encode("cp437")
    except UnicodeEncodeError:
        return raw_name
    for enc in ("utf-8", "cp866", "cp1251"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_name


def _unpack_zip_attachments(zip_bytes: bytes, zip_name: str) -> list[tuple[str, bytes]]:
    """Безопасно распаковывает ZIP-вложение, возвращая только поддерживаемые файлы заявок."""
    extracted: list[tuple[str, bytes]] = []
    total_bytes = 0
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                member_name = _decode_zip_member_name(info)
                base_name = Path(member_name).name
                if (
                    not base_name
                    or base_name.startswith("._")
                    or "__MACOSX" in member_name.split("/")
                ):
                    continue
                ext = Path(base_name).suffix.lower()
                if ext not in SUPPORTED_INNER_EXTS:
                    continue
                if info.file_size > ZIP_MAX_TOTAL_BYTES or (total_bytes + info.file_size) > ZIP_MAX_TOTAL_BYTES:
                    logger.warning("ZIP '%s' exceeded size limit on member '%s'", zip_name, base_name)
                    break
                data = zf.read(info)
                total_bytes += len(data)
                if total_bytes > ZIP_MAX_TOTAL_BYTES:
                    break
                extracted.append((base_name, data))
                if len(extracted) >= ZIP_MAX_FILES:
                    break
    except zipfile.BadZipFile:
        logger.warning("Skipping corrupt ZIP attachment '%s'", zip_name)
    except Exception as exc:
        logger.warning("Failed to unpack ZIP attachment '%s': %s", zip_name, exc)
    return extracted


def _extract_email_parts(msg: Message) -> tuple[str | None, str | None, list[tuple[str, bytes]]]:
    text_parts: list[str] = []
    html_parts: list[str] = []
    files: list[tuple[str, bytes]] = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        disp = (part.get("Content-Disposition") or "").lower()
        filename = _decode_mime_header(part.get_filename()).strip(" \"'")
        ctype = (part.get_content_type() or "").lower()
        payload = part.get_payload(decode=True)
        if not payload:
            continue

        is_attachment = "attachment" in disp or bool(filename) or ctype in SUPPORTED_MIME_EXT_MAP
        if is_attachment:
            ext = Path(filename or "file.bin").suffix.lower() if filename else ""
            if ext in SUPPORTED_EXTS or ctype in SUPPORTED_MIME_EXT_MAP:
                fallback_ext = ext or SUPPORTED_MIME_EXT_MAP.get(ctype, ".bin")
                resolved_name = filename or f"attachment{fallback_ext}"
                if fallback_ext == ".zip" or ctype in ("application/zip", "application/x-zip-compressed"):
                    files.extend(_unpack_zip_attachments(payload, resolved_name))
                else:
                    files.append((resolved_name, payload))
            continue

        charset = part.get_content_charset() or "utf-8"
        decoded_txt = payload.decode(charset, errors="replace").replace("\x00", "")
        if ctype == "text/plain":
            text_parts.append(decoded_txt)
        elif ctype == "text/html":
            html_parts.append(decoded_txt)

    return (
        "\n".join(text_parts).strip() or None,
        "\n".join(html_parts).strip() or None,
        files,
    )


def _open_and_select_imap(
    imap_cfg: dict[str, Any], password: str
) -> tuple[imaplib.IMAP4 | imaplib.IMAP4_SSL, int, str, bool]:
    host = str(imap_cfg.get("host", "")).strip()
    port = int(imap_cfg.get("port", 993))
    security_mode = str(imap_cfg.get("security_mode", "ssl"))
    use_ssl = bool(imap_cfg.get("use_ssl", True))
    username = str(imap_cfg.get("username", "")).strip()
    folder = str(imap_cfg.get("folder", "INBOX")).strip() or "INBOX"
    mark_seen = bool(imap_cfg.get("mark_seen", False))

    client = open_imap_client(
        host=host,
        port=port,
        security_mode=security_mode,
        use_ssl=use_ssl,
        timeout=IMAP_SOCKET_TIMEOUT_SEC,
    )
    try:
        client.login(username, password)
        typ, _ = client.select(folder, readonly=not mark_seen)
        if typ != "OK":
            raise RuntimeError(f"Cannot select IMAP folder '{folder}'")

        _, uv_data = client.response("UIDVALIDITY")
        uidvalidity = int(uv_data[0]) if uv_data and uv_data[0] else 1
        return client, uidvalidity, folder, mark_seen
    except Exception:
        try:
            client.logout()
        except Exception:
            pass
        raise


def _sync_list_imap_new_uids(
    imap_cfg: dict[str, Any],
    password: str,
    known_by_uv: dict[int, set[int]],
    skip_by_uv: dict[int, set[int]] | None = None,
) -> tuple[int, list[int]]:
    client, uidvalidity, _folder, mark_seen = _open_and_select_imap(imap_cfg, password)
    try:
        criteria = "UNSEEN" if mark_seen else "ALL"
        typ, search_data = client.uid("SEARCH", None, criteria)
        if typ != "OK" or not search_data or not search_data[0]:
            return uidvalidity, []

        uids = [int(u) for u in search_data[0].split() if u.isdigit()]
        known = known_by_uv.get(uidvalidity, set())
        skipped = (skip_by_uv or {}).get(uidvalidity, set())
        # Новые письма идут первыми, чтобы свежие заявки сразу попадали в интерфейс
        pending_newest_first = [u for u in reversed(uids) if u not in known and u not in skipped]
        return uidvalidity, pending_newest_first
    finally:
        try:
            client.logout()
        except Exception:
            pass


def _sync_fetch_imap_uids(
    imap_cfg: dict[str, Any], password: str, uids: list[int]
) -> list[dict[str, Any]]:
    if not uids:
        return []
    client, _uidvalidity, _folder, mark_seen = _open_and_select_imap(imap_cfg, password)
    fetched: list[dict[str, Any]] = []
    fetch_cmd = "(RFC822)" if mark_seen else "(BODY.PEEK[])"
    try:
        for uid in uids:
            typ, msg_data = client.uid("FETCH", str(uid), fetch_cmd)
            if typ != "OK" or not msg_data:
                continue
            raw_bytes = b""
            for part in msg_data:
                if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                    raw_bytes = bytes(part[1])
                    break
            if raw_bytes:
                fetched.append({"uid": uid, "raw_bytes": raw_bytes})
        return fetched
    finally:
        try:
            client.logout()
        except Exception:
            pass


def _sync_fetch_imap_batch(
    imap_cfg: dict[str, Any], password: str, known_uids: set[int]
) -> tuple[int, list[dict[str, Any]]]:
    uidvalidity, pending = _sync_list_imap_new_uids(imap_cfg, password, {1: known_uids})
    target = pending[:50]
    return uidvalidity, _sync_fetch_imap_uids(imap_cfg, password, target)


def _remember_dup_uid(cache_key: tuple[str, str, int], uid: int) -> None:
    bucket = _DUP_MESSAGE_ID_UIDS.setdefault(cache_key, set())
    if len(bucket) > 5000:
        bucket.clear()
    bucket.add(uid)


async def _persist_imap_email(
    db: Any,
    msg: Message,
    raw_bytes: bytes,
    uid: int,
    uidvalidity: int,
    folder: str,
    allowed_senders: list[str],
    seen_msg_ids: set[str],
    dup_cache_key: tuple[str, str, int],
) -> tuple[str, int]:
    message_id = _strip_nul((msg.get("Message-ID") or "").strip()[:512] or None)
    if message_id:
        if message_id in seen_msg_ids:
            _remember_dup_uid(dup_cache_key, uid)
            return "skipped", 0
        dup = (
            await db.execute(
                select(EmailMessage.id).where(EmailMessage.message_id == message_id)
            )
        ).scalar_one_or_none()
        if dup:
            seen_msg_ids.add(message_id)
            _remember_dup_uid(dup_cache_key, uid)
            return "skipped", 0
        seen_msg_ids.add(message_id)

    sender_name_raw, sender_addr = parseaddr(msg.get("From") or "")
    sender_email = _strip_nul(sender_addr.lower().strip() or None)
    sender_name = _strip_nul(_decode_mime_header(sender_name_raw) or None)

    if allowed_senders:
        domain = sender_email.split("@")[-1] if sender_email and "@" in sender_email else ""
        if not sender_email or (sender_email not in allowed_senders and domain not in allowed_senders):
            logger.info("Skipping email from %s (not in allowed_senders)", sender_email or "<empty>")
            return "skipped", 0

    subject = _strip_nul(_decode_mime_header(msg.get("Subject")) or None)
    received_at = None
    if msg.get("Date"):
        try:
            dt = parsedate_to_datetime(msg["Date"])
            received_at = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except Exception:
            received_at = None

    jobs_added = 0
    async with db.begin_nested():
        raw_eml_path_str: str | None = None
        try:
            eml_path, _ = save_bytes_to_storage(raw_bytes, f"uid_{uid}.eml", subdir="emails")
            raw_eml_path_str = str(eml_path)
        except ValueError as eml_exc:
            logger.warning("Skipping raw .eml archival for uid=%s: %s", uid, eml_exc)

        body_text, body_html, attachments = _extract_email_parts(msg)

        email_row = EmailMessage(
            imap_folder=folder,
            uidvalidity=uidvalidity,
            imap_uid=uid,
            message_id=message_id,
            sender_email=sender_email,
            sender_name=sender_name,
            subject=subject,
            received_at=received_at,
            raw_eml_path=raw_eml_path_str,
            body_text=_strip_nul(body_text),
            body_html=_strip_nul(body_html),
        )
        db.add(email_row)
        await db.flush()

        if attachments:
            for fname, data in attachments:
                try:
                    async with db.begin_nested():
                        att_path, digest = save_bytes_to_storage(data, fname, subdir="attachments")
                        fmt = detect_file_format(att_path, fname)
                        att = Attachment(
                            email_id=email_row.id,
                            filename=fname[:512],
                            detected_format=fmt,
                            sha256=digest,
                            file_size=len(data),
                            storage_path=str(att_path),
                            source_type="imap",
                        )
                        db.add(att)
                        await db.flush()
                        db.add(ProcessingJob(attachment_id=att.id, status="pending"))
                        jobs_added += 1
                except Exception as att_exc:
                    logger.warning(
                        "Failed to store attachment '%s' in email uid=%s: %s",
                        fname,
                        uid,
                        att_exc,
                    )
        elif is_likely_order_email_body(subject, body_text, body_html):
            body_bytes = (body_html or body_text or "").encode("utf-8")
            att_path, digest = save_bytes_to_storage(body_bytes, "email_body.html", subdir="attachments")
            att = Attachment(
                email_id=email_row.id,
                filename=f"body_{uid}.html",
                detected_format="email_body",
                sha256=digest,
                file_size=len(body_bytes),
                storage_path=str(att_path),
                source_type="imap",
            )
            db.add(att)
            await db.flush()
            db.add(ProcessingJob(attachment_id=att.id, status="pending"))
            jobs_added += 1

    return "ingested", jobs_added


async def poll_imap_once() -> dict[str, Any]:
    cfg = get_config()
    factory = get_session_factory()
    async with factory() as db:
        imap_cfg = await get_setting_group(db, "imap")
        if not imap_cfg.get("enabled"):
            await update_heartbeat(db, "imap_ingestor", "idle", {"reason": "IMAP отключён в настройках"})
            return {"status": "disabled"}

        host = str(imap_cfg.get("host", "")).strip()
        username = str(imap_cfg.get("username", "")).strip()
        password = await resolve_imap_password(db)
        folder = str(imap_cfg.get("folder", "INBOX")).strip() or "INBOX"
        allowed_senders = [s.lower().strip() for s in (imap_cfg.get("allowed_senders") or []) if s.strip()]

        if not host or not username or not password:
            await update_heartbeat(
                db,
                "imap_ingestor",
                "waiting_config",
                {"reason": "Не задан host, username или /run/secrets/imap_password"},
            )
            return {"status": "missing_config"}

        known_rows = (
            await db.execute(
                select(EmailMessage.uidvalidity, EmailMessage.imap_uid).where(
                    EmailMessage.imap_folder == folder
                )
            )
        ).all()
        known_by_uv: dict[int, set[int]] = {}
        for uv, uid in known_rows:
            known_by_uv.setdefault(int(uv), set()).add(int(uid))

        db_scope = f"{host}:{username}:{cfg.database_url}"
        skip_by_uv = {
            uv: uids
            for (scope, f_name, uv), uids in _DUP_MESSAGE_ID_UIDS.items()
            if scope == db_scope and f_name == folder
        }

        try:
            uidvalidity, pending_uids = await asyncio.to_thread(
                _sync_list_imap_new_uids, imap_cfg, password, known_by_uv, skip_by_uv
            )
        except Exception as exc:
            logger.exception("IMAP list error")
            await update_heartbeat(db, "imap_ingestor", "error", {"error": str(exc)})
            return {"status": "error", "error": str(exc)}

        target_uids = pending_uids[:IMAP_MAX_UIDS_PER_POLL]
        dup_cache_key = (db_scope, folder, uidvalidity)

        if not target_uids:
            await update_heartbeat(
                db,
                "imap_ingestor",
                "ok",
                {
                    "folder": folder,
                    "last_batch_emails": 0,
                    "queued_jobs": 0,
                    "skipped_emails": 0,
                    "failed_emails": 0,
                    "pending_emails": 0,
                },
            )
            return {"status": "ok", "emails": 0, "jobs": 0, "skipped": 0, "failed": 0}

        total_emails = 0
        ingested_jobs = 0
        skipped_emails = 0
        failed_emails = 0
        seen_msg_ids: set[str] = set()

        for start in range(0, len(target_uids), IMAP_FETCH_CHUNK_SIZE):
            chunk_uids = target_uids[start : start + IMAP_FETCH_CHUNK_SIZE]
            try:
                batch = await asyncio.to_thread(
                    _sync_fetch_imap_uids, imap_cfg, password, chunk_uids
                )
            except Exception as exc:
                logger.exception("IMAP chunk fetch error (uids=%s)", chunk_uids)
                await update_heartbeat(
                    db,
                    "imap_ingestor",
                    "error",
                    {
                        "folder": folder,
                        "last_batch_emails": total_emails,
                        "queued_jobs": ingested_jobs,
                        "skipped_emails": skipped_emails,
                        "failed_emails": failed_emails,
                        "error": str(exc),
                    },
                )
                return {
                    "status": "error",
                    "error": str(exc),
                    "emails": total_emails,
                    "jobs": ingested_jobs,
                }

            chunk_jobs = 0
            for item in batch:
                total_emails += 1
                uid = item["uid"]
                raw_bytes = item["raw_bytes"]
                try:
                    msg = email.message_from_bytes(raw_bytes)
                    outcome, added = await _persist_imap_email(
                        db=db,
                        msg=msg,
                        raw_bytes=raw_bytes,
                        uid=uid,
                        uidvalidity=uidvalidity,
                        folder=folder,
                        allowed_senders=allowed_senders,
                        seen_msg_ids=seen_msg_ids,
                        dup_cache_key=dup_cache_key,
                    )
                    if outcome == "skipped":
                        skipped_emails += 1
                    else:
                        chunk_jobs += added
                        ingested_jobs += added
                except Exception as item_exc:
                    failed_emails += 1
                    logger.warning("Failed to ingest IMAP email uid=%s: %s", uid, item_exc)

            if chunk_jobs > 0 and db.bind and db.bind.dialect.name == "postgresql":
                await db.execute(text("SELECT pg_notify('jobs_available', 'imap')"))
            await db.commit()
            remaining = max(0, len(pending_uids) - (start + len(chunk_uids)))
            await update_heartbeat(
                db,
                "imap_ingestor",
                "syncing" if remaining > 0 else "ok",
                {
                    "folder": folder,
                    "last_batch_emails": total_emails,
                    "queued_jobs": ingested_jobs,
                    "skipped_emails": skipped_emails,
                    "failed_emails": failed_emails,
                    "pending_emails": remaining,
                },
            )

        return {
            "status": "ok",
            "emails": total_emails,
            "jobs": ingested_jobs,
            "skipped": skipped_emails,
            "failed": failed_emails,
            "remaining": max(0, len(pending_uids) - len(target_uids)),
        }


async def run_imap_ingestor() -> None:
    cfg = get_config()
    configure_logging(cfg.app.log_level)
    logger.info("Starting IMAP Ingestor worker")

    wakeup = asyncio.Event()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    listener_task = asyncio.create_task(
        listen_pg_channels(["settings_changed"], wakeup, stop)
    )
    try:
        while not stop.is_set():
            wakeup.clear()
            await poll_imap_once()
            factory = get_session_factory()
            async with factory() as db:
                imap_cfg = await get_setting_group(db, "imap")
                interval = max(5, int(imap_cfg.get("poll_interval_sec", cfg.workers.imap_default_poll_sec)))
            try:
                await asyncio.wait_for(wakeup.wait(), timeout=interval)
            except TimeoutError:
                pass
    finally:
        stop.set()
        listener_task.cancel()


if __name__ == "__main__":
    asyncio.run(run_imap_ingestor())
