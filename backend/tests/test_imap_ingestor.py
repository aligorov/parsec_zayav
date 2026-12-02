from __future__ import annotations

from email.message import EmailMessage as MimeEmailMessage
from email.utils import formatdate
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_config
from app.models.job import ProcessingJob
from app.models.mail import Attachment, EmailMessage
from app.workers import imap_ingestor


async def _configure_imap_via_ui(api_client: AsyncClient, allowed_senders: list[str] | None = None) -> None:
    cfg = get_config()
    login_resp = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}
    save_resp = await api_client.put(
        "/api/v1/settings/imap",
        headers=headers,
        json={
            "enabled": True,
            "host": "imap.mail.ru",
            "port": 993,
            "security_mode": "ssl",
            "use_ssl": True,
            "username": "zayvkatle@grando.pro",
            "password": "test-ui-password",
            "folder": "INBOX",
            "mark_seen": False,
            "poll_interval_sec": 30,
            "allowed_senders": allowed_senders or [],
        },
    )
    assert save_resp.status_code == 200


def _make_email_bytes(
    *,
    subject: str,
    sender: str = "Logistics <ops@example.com>",
    message_id: str | None = None,
    body: str = "Заявка во вложении",
    attachments: list[tuple[str, str, bytes, str]] | None = None,
) -> bytes:
    msg = MimeEmailMessage()
    msg["From"] = sender
    msg["To"] = "zayvkatle@grando.pro"
    msg["Subject"] = subject
    msg["Date"] = formatdate(usegmt=True)
    if message_id:
        msg["Message-ID"] = message_id
    msg.set_content(body)
    for filename, maintype, data, disp in attachments or []:
        subtype = "octet-stream"
        if maintype == "pdf":
            mt, subtype = "application", "pdf"
        elif maintype == "xlsx":
            mt, subtype = "application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif maintype == "xlsm":
            mt, subtype = "application", "vnd.ms-excel.sheet.macroenabled.12"
        else:
            mt = "application"
        msg.add_attachment(
            data,
            maintype=mt,
            subtype=subtype,
            filename=filename or None,
            disposition=disp,
        )
    return msg.as_bytes()


class _FakeImapClient:
    """Минимальная заглушка IMAP4 для проверки чанкинга, дедупликации и повторных опросов."""

    def __init__(self, mailbox: dict[int, bytes], uidvalidity: int = 777) -> None:
        self.mailbox = mailbox
        self.uidvalidity = uidvalidity
        self.fetched_uids: list[int] = []

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        return "OK", [b"Logged in"]

    def select(self, folder: str, readonly: bool = True) -> tuple[str, list[bytes]]:
        return "OK", [str(len(self.mailbox)).encode()]

    def response(self, code: str) -> tuple[str, list[bytes | None]]:
        if code == "UIDVALIDITY":
            return "UIDVALIDITY", [str(self.uidvalidity).encode()]
        return code, [None]

    def uid(self, command: str, *args: Any) -> tuple[str, list[Any]]:
        cmd = command.upper()
        if cmd == "SEARCH":
            uid_list = " ".join(str(u) for u in sorted(self.mailbox)).encode()
            return "OK", [uid_list]
        if cmd == "FETCH":
            uid = int(args[0])
            self.fetched_uids.append(uid)
            raw = self.mailbox.get(uid)
            if raw is None:
                return "NO", []
            return "OK", [(f"{uid} (UID {uid} BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        return "BAD", []

    def logout(self) -> tuple[str, list[bytes]]:
        return "BYE", [b"bye"]


def test_extract_email_parts_handles_inline_pdf_xlsm_and_nul():
    raw = _make_email_bytes(
        subject="Заявка\x00 с вложением",
        body="Тело письма\x00 с таблицей",
        attachments=[
            ("", "pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n", "inline"),
            ("order_macro.xlsm", "xlsm", b"PK\x03\x04dummy-xlsm", "attachment"),
            ("logo.png", "octet-stream", b"\x89PNG\r\n\x1a\n", "inline"),
        ],
    )
    import email

    msg = email.message_from_bytes(raw)
    body_text, _body_html, files = imap_ingestor._extract_email_parts(msg)
    assert body_text is not None and "\x00" not in body_text
    names = [name for name, _ in files]
    assert "attachment.pdf" in names
    assert "order_macro.xlsm" in names
    assert all("logo.png" not in name for name in names)


async def test_poll_imap_chunks_many_emails_and_deduplicates_subsequent_polls(
    api_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    imap_ingestor._DUP_MESSAGE_ID_UIDS.clear()
    await _configure_imap_via_ui(api_client)

    # 23 письма с вложениями + 1 дубль Message-ID (как копия рассылки [transport])
    mailbox: dict[int, bytes] = {}
    for uid in range(1, 24):
        mailbox[uid] = _make_email_bytes(
            subject=f"Заявка #{uid}",
            message_id=f"<msg-{uid}@grando.pro>",
            attachments=[(f"order_{uid}.pdf", "pdf", b"%PDF-1.4\n%test\n", "attachment")],
        )
    mailbox[24] = _make_email_bytes(
        subject="[transport] Заявка #23 (дубль рассылки)",
        message_id="<msg-23@grando.pro>",
        attachments=[("order_23.pdf", "pdf", b"%PDF-1.4\n%test\n", "attachment")],
    )

    clients: list[_FakeImapClient] = []

    def _fake_open_imap_client(**_kwargs: Any) -> _FakeImapClient:
        cl = _FakeImapClient(mailbox, uidvalidity=9001)
        clients.append(cl)
        return cl

    factory = async_sessionmaker(db_session.bind, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(imap_ingestor, "get_session_factory", lambda: factory)
    monkeypatch.setattr(imap_ingestor, "open_imap_client", _fake_open_imap_client)

    res1 = await imap_ingestor.poll_imap_once()
    assert res1["status"] == "ok"
    assert res1["emails"] == 24
    assert res1["jobs"] == 23
    assert res1["skipped"] == 1
    assert res1["failed"] == 0

    stored_emails = (await db_session.execute(select(EmailMessage))).scalars().all()
    stored_atts = (await db_session.execute(select(Attachment))).scalars().all()
    stored_jobs = (await db_session.execute(select(ProcessingJob))).scalars().all()
    assert len(stored_emails) == 23
    assert len(stored_atts) == 23
    assert len(stored_jobs) == 23

    # Второй опрос с теми же 24 письмами не должен повторно выкачивать ни дубль Message-ID, ни старые UID
    before_clients = len(clients)
    res2 = await imap_ingestor.poll_imap_once()
    assert res2 == {"status": "ok", "emails": 0, "jobs": 0, "skipped": 0, "failed": 0}
    assert len(clients) == before_clients + 1  # только list UID, без chunk FETCH!
    assert clients[-1].fetched_uids == []

    # Новое 25-е письмо появляется сразу на следующем опросе
    mailbox[25] = _make_email_bytes(
        subject="Новая заявка #25",
        message_id="<msg-25@grando.pro>",
        attachments=[("order_25.xlsx", "xlsx", b"PK\x03\x04xl/", "attachment")],
    )
    res3 = await imap_ingestor.poll_imap_once()
    assert res3["status"] == "ok"
    assert res3["emails"] == 1
    assert res3["jobs"] == 1


async def test_poll_imap_isolates_oversized_attachment_from_valid_sibling(
    api_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    imap_ingestor._DUP_MESSAGE_ID_UIDS.clear()
    await _configure_imap_via_ui(api_client)

    # Имитируем письмо с одним валидным файлом и одним «битым» вложением при сохранении
    mailbox = {
        10: _make_email_bytes(
            subject="Два вложения\x00",
            message_id="<split-att@grando.pro>",
            attachments=[
                ("bad.pdf", "pdf", b"%PDF-1.4\nbad", "attachment"),
                ("good.xlsx", "xlsx", b"PK\x03\x04good", "attachment"),
            ],
        )
    }

    orig_save = imap_ingestor.save_bytes_to_storage

    def _selective_save(data: bytes, filename: str, subdir: str = "attachments", storage_dir=None):
        if filename == "bad.pdf":
            raise ValueError("File size exceeds limit")
        return orig_save(data, filename, subdir=subdir, storage_dir=storage_dir)

    factory = async_sessionmaker(db_session.bind, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(imap_ingestor, "get_session_factory", lambda: factory)
    monkeypatch.setattr(imap_ingestor, "open_imap_client", lambda **_kw: _FakeImapClient(mailbox))
    monkeypatch.setattr(imap_ingestor, "save_bytes_to_storage", _selective_save)

    res = await imap_ingestor.poll_imap_once()
    assert res["status"] == "ok"
    assert res["emails"] == 1
    assert res["jobs"] == 1
    atts = (await db_session.execute(select(Attachment))).scalars().all()
    assert [a.filename for a in atts] == ["good.xlsx"]
