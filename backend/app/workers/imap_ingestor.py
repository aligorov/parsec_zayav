from __future__ import annotations

import asyncio
import email
import imaplib
import logging
import signal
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
from app.services.settings_service import get_setting_group, open_imap_client, resolve_imap_password
from app.services.storage_service import save_bytes_to_storage
from app.workers.common import listen_pg_channels, update_heartbeat

logger = logging.getLogger(__name__)

SUPPORTED_EXTS = {".xls", ".xlsx", ".pdf", ".csv", ".html", ".htm", ".xml"}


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
    return "".join(out).strip()


def _extract_email_parts(msg: Message) -> tuple[str | None, str | None, list[tuple[str, bytes]]]:
    text_parts: list[str] = []
    html_parts: list[str] = []
    files: list[tuple[str, bytes]] = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        disp = (part.get("Content-Disposition") or "").lower()
        filename = _decode_mime_header(part.get_filename())
        ctype = (part.get_content_type() or "").lower()
        payload = part.get_payload(decode=True)
        if not payload:
            continue

        is_attachment = "attachment" in disp or bool(filename)
        if is_attachment:
            ext = Path(filename or "file.bin").suffix.lower()
            if ext in SUPPORTED_EXTS or ctype in (
                "application/pdf",
                "application/vnd.ms-excel",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "text/csv",
                "application/csv",
            ):
                files.append((filename or f"attachment{ext or '.bin'}", payload))
            continue

        charset = part.get_content_charset() or "utf-8"
        decoded_txt = payload.decode(charset, errors="replace")
        if ctype == "text/plain":
            text_parts.append(decoded_txt)
        elif ctype == "text/html":
            html_parts.append(decoded_txt)

    return (
        "\n".join(text_parts).strip() or None,
        "\n".join(html_parts).strip() or None,
        files,
    )


def _sync_fetch_imap_batch(
    imap_cfg: dict[str, Any], password: str, known_uids: set[int]
) -> tuple[int, list[dict[str, Any]]]:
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
        timeout=20,
    )
    fetched: list[dict[str, Any]] = []
    try:
        client.login(username, password)
        typ, _ = client.select(folder, readonly=not mark_seen)
        if typ != "OK":
            raise RuntimeError(f"Cannot select IMAP folder '{folder}'")

        # Read UIDVALIDITY
        _, uv_data = client.response("UIDVALIDITY")
        uidvalidity = int(uv_data[0]) if uv_data and uv_data[0] else 1

        criteria = "UNSEEN" if mark_seen else "ALL"
        typ, search_data = client.uid("SEARCH", None, criteria)
        if typ != "OK" or not search_data or not search_data[0]:
            return uidvalidity, []

        uids = [int(u) for u in search_data[0].split() if u.isdigit()]
        # Fetch newest up to 50 unseen/unknown messages per cycle
        new_uids = [u for u in uids if u not in known_uids][-50:]

        for uid in new_uids:
            fetch_cmd = "(RFC822)" if mark_seen else "(BODY.PEEK[])"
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
        return uidvalidity, fetched
    finally:
        try:
            client.logout()
        except Exception:
            pass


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
                select(EmailMessage.imap_uid).where(EmailMessage.imap_folder == folder)
            )
        ).scalars().all()
        known_uids = set(known_rows)

        try:
            uidvalidity, batch = await asyncio.to_thread(
                _sync_fetch_imap_batch, imap_cfg, password, known_uids
            )
        except Exception as exc:
            logger.exception("IMAP fetch error")
            await update_heartbeat(db, "imap_ingestor", "error", {"error": str(exc)})
            return {"status": "error", "error": str(exc)}

        ingested_jobs = 0
        skipped_emails = 0
        failed_emails = 0
        seen_msg_ids: set[str] = set()
        for item in batch:
            uid = item["uid"]
            raw_bytes = item["raw_bytes"]
            try:
                msg = email.message_from_bytes(raw_bytes)
                message_id = (msg.get("Message-ID") or "").strip()[:512] or None

                if message_id:
                    if message_id in seen_msg_ids:
                        skipped_emails += 1
                        continue
                    dup = (
                        await db.execute(
                            select(EmailMessage.id).where(EmailMessage.message_id == message_id)
                        )
                    ).scalar_one_or_none()
                    if dup:
                        seen_msg_ids.add(message_id)
                        skipped_emails += 1
                        continue
                    seen_msg_ids.add(message_id)

                sender_name_raw, sender_addr = parseaddr(msg.get("From") or "")
                sender_email = sender_addr.lower().strip() or None
                sender_name = _decode_mime_header(sender_name_raw) or None

                if allowed_senders and sender_email:
                    domain = sender_email.split("@")[-1]
                    if sender_email not in allowed_senders and domain not in allowed_senders:
                        logger.info("Skipping email from %s (not in allowed_senders)", sender_email)
                        skipped_emails += 1
                        continue

                subject = _decode_mime_header(msg.get("Subject")) or None
                received_at = None
                if msg.get("Date"):
                    try:
                        dt = parsedate_to_datetime(msg["Date"])
                        received_at = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
                    except Exception:
                        received_at = None

                async with db.begin_nested():
                    eml_path, _ = save_bytes_to_storage(raw_bytes, f"uid_{uid}.eml", subdir="emails")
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
                        raw_eml_path=str(eml_path),
                        body_text=body_text,
                        body_html=body_html,
                    )
                    db.add(email_row)
                    await db.flush()

                    if attachments:
                        for fname, data in attachments:
                            att_path, digest = save_bytes_to_storage(data, fname, subdir="attachments")
                            fmt = detect_file_format(att_path, fname)
                            att = Attachment(
                                email_id=email_row.id,
                                filename=fname,
                                detected_format=fmt,
                                sha256=digest,
                                file_size=len(data),
                                storage_path=str(att_path),
                                source_type="imap",
                            )
                            db.add(att)
                            await db.flush()
                            db.add(ProcessingJob(attachment_id=att.id, status="pending"))
                            ingested_jobs += 1
                    elif (body_html and "<table" in body_html.lower()) or (body_text and len(body_text) > 20):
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
                        ingested_jobs += 1
            except Exception as item_exc:
                failed_emails += 1
                logger.warning("Failed to ingest IMAP email uid=%s: %s", uid, item_exc)

        if ingested_jobs > 0:
            await db.execute(text("SELECT pg_notify('jobs_available', 'imap')"))
        await db.commit()
        await update_heartbeat(
            db,
            "imap_ingestor",
            "ok",
            {
                "folder": folder,
                "last_batch_emails": len(batch),
                "queued_jobs": ingested_jobs,
                "skipped_emails": skipped_emails,
                "failed_emails": failed_emails,
            },
        )
        return {"status": "ok", "emails": len(batch), "jobs": ingested_jobs, "skipped": skipped_emails, "failed": failed_emails}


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
            await poll_imap_once()
            factory = get_session_factory()
            async with factory() as db:
                imap_cfg = await get_setting_group(db, "imap")
                interval = max(5, int(imap_cfg.get("poll_interval_sec", cfg.workers.imap_default_poll_sec)))
            wakeup.clear()
            try:
                await asyncio.wait_for(wakeup.wait(), timeout=interval)
            except TimeoutError:
                pass
    finally:
        stop.set()
        listener_task.cancel()


if __name__ == "__main__":
    asyncio.run(run_imap_ingestor())
