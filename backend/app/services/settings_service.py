from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import imaplib
import json
import os
import ssl
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.models.settings import AppSetting
from app.services.address.rc_aliases import DEFAULT_RC_ALIASES

DEFAULT_SETTINGS: dict[str, dict[str, Any]] = {
    "imap": {
        "enabled": False,
        "host": "",
        "port": 993,
        "security_mode": "ssl",  # ssl | starttls | none
        "use_ssl": True,
        "username": "",
        "folder": "INBOX",
        "mark_seen": False,
        "poll_interval_sec": 30,
        "allowed_senders": [],
    },
    "address": {
        "dadata_mode": "suggest_ui_only",  # disabled | clean_auto | suggest_ui_only | suggest_hybrid
        "dadata_daily_limit": 10000,
        "prefer_dadata": True,
        "pg_trgm_threshold": 0.72,
        "auto_approve_threshold": 0.85,
        "use_local_gar": True,
        "use_fias_public_api": True,
        "auto_enrich_city": True,
        "default_city_hint": "",
        "default_region_hint": "",
        "require_house_fias_for_auto": False,
        "auto_send_to_1c": False,
    },
    "ocr": {
        "engine": "auto",  # auto | rapidocr | tesseract
        "dpi": 200,
        "min_text_chars_per_page": 30,
        "min_order_date": "01.12.2026",
    },
    "retention": {
        "enabled": True,
        "retention_days": 14,
        "delete_statuses": [
            "synced_to_1c",
            "rejected",
            "needs_review",
            "ready_for_1c",
            "error_1c",
        ],
    },
    "rc_aliases": {
        "items": copy.deepcopy(DEFAULT_RC_ALIASES),
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


async def get_all_settings(db: AsyncSession) -> dict[str, dict[str, Any]]:
    result = await db.execute(select(AppSetting))
    rows = result.scalars().all()
    merged = copy.deepcopy(DEFAULT_SETTINGS)
    for row in rows:
        if row.key in merged and isinstance(row.value, dict):
            merged[row.key] = _deep_merge(merged[row.key], row.value)
        else:
            merged[row.key] = row.value
    return merged


async def get_setting_group(db: AsyncSession, key: str) -> dict[str, Any]:
    all_cfg = await get_all_settings(db)
    return all_cfg.get(key, {})


async def update_setting_group(
    db: AsyncSession, key: str, value: dict[str, Any]
) -> dict[str, Any]:
    base = DEFAULT_SETTINGS.get(key, {})
    existing = await db.get(AppSetting, key)
    current = _deep_merge(base, existing.value) if existing else copy.deepcopy(base)
    updated = _deep_merge(current, value)

    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = (
            pg_insert(AppSetting)
            .values(key=key, value=updated)
            .on_conflict_do_update(
                index_elements=[AppSetting.key],
                set_={"value": updated},
            )
        )
        await db.execute(stmt)
        await db.execute(
            text("SELECT pg_notify('settings_changed', :payload)"),
            {"payload": json.dumps({"key": key})},
        )
    else:
        if existing:
            existing.value = updated
        else:
            db.add(AppSetting(key=key, value=updated))
    await db.commit()
    return updated


def _xor_keystream(secret_key: str, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    key_bytes = secret_key.encode("utf-8")
    while len(out) < length:
        block = hmac.new(key_bytes, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


async def _save_encrypted_secret_blob(db: AsyncSession, setting_key: str, plain_data: dict[str, str]) -> None:
    """Шифрует и сохраняет словарь секретов в app_settings (stream+HMAC от ui_secret_key)."""
    cfg = get_config()
    nonce = os.urandom(16)
    raw = json.dumps(plain_data, ensure_ascii=False).encode("utf-8")
    stream = _xor_keystream(cfg.secrets.ui_secret_key, nonce, len(raw))
    cipher = bytes(a ^ b for a, b in zip(raw, stream))
    tag = hmac.new(cfg.secrets.ui_secret_key.encode("utf-8"), nonce + cipher, hashlib.sha256).digest()
    payload = {
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "cipher": base64.b64encode(cipher).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
    }
    await update_setting_group(db, setting_key, payload)


async def _load_encrypted_secret_blob(db: AsyncSession, setting_key: str) -> dict[str, str] | None:
    """Расшифровывает словарь секретов из app_settings или возвращает None при отсутствии/неверном HMAC."""
    cfg = get_config()
    row = await db.get(AppSetting, setting_key)
    if not (row and isinstance(row.value, dict) and row.value.get("cipher")):
        return None
    try:
        nonce = base64.b64decode(row.value["nonce"])
        cipher = base64.b64decode(row.value["cipher"])
        tag = base64.b64decode(row.value["tag"])
        expected_tag = hmac.new(
            cfg.secrets.ui_secret_key.encode("utf-8"), nonce + cipher, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(tag, expected_tag):
            return None
        stream = _xor_keystream(cfg.secrets.ui_secret_key, nonce, len(cipher))
        decoded = bytes(a ^ b for a, b in zip(cipher, stream)).decode("utf-8")
        parsed = json.loads(decoded)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


async def save_imap_password_override(db: AsyncSession, plain_password: str) -> None:
    """Сохраняет пароль IMAP в app_settings в зашифрованном виде (AES-эквивалент stream+HMAC от ui_secret_key)."""
    await _save_encrypted_secret_blob(db, "imap_secret", {"value": plain_password})


async def resolve_imap_password(db: AsyncSession) -> str:
    """Возвращает пароль IMAP: приоритет у сохранённого через UI в БД, иначе /run/secrets/imap_password."""
    cfg = get_config()
    blob = await _load_encrypted_secret_blob(db, "imap_secret")
    if blob and isinstance(blob.get("value"), str):
        return blob["value"]
    row = await db.get(AppSetting, "imap_secret")
    # Обратная совместимость со старым форматом хранения единичного пароля (v1 без json-словаря)
    if row and isinstance(row.value, dict) and row.value.get("cipher"):
        try:
            nonce = base64.b64decode(row.value["nonce"])
            cipher = base64.b64decode(row.value["cipher"])
            tag = base64.b64decode(row.value["tag"])
            expected_tag = hmac.new(
                cfg.secrets.ui_secret_key.encode("utf-8"), nonce + cipher, hashlib.sha256
            ).digest()
            if hmac.compare_digest(tag, expected_tag):
                stream = _xor_keystream(cfg.secrets.ui_secret_key, nonce, len(cipher))
                raw_text = bytes(a ^ b for a, b in zip(cipher, stream)).decode("utf-8")
                if not raw_text.startswith("{"):
                    return raw_text
        except Exception:
            pass
    return cfg.secrets.imap_password


async def save_dadata_keys_override(
    db: AsyncSession,
    *,
    api_key: str | None = None,
    secret_key: str | None = None,
    clear: bool = False,
) -> None:
    """Сохраняет API-ключ и Secret-ключ DaData в app_settings в зашифрованном виде."""
    if clear:
        await _save_encrypted_secret_blob(db, "dadata_secrets", {"api_key": "", "secret_key": ""})
        return
    current = await _load_encrypted_secret_blob(db, "dadata_secrets") or {}
    next_api = api_key.strip() if api_key is not None and api_key.strip() else str(current.get("api_key") or "")
    next_sec = (
        secret_key.strip()
        if secret_key is not None and secret_key.strip()
        else str(current.get("secret_key") or "")
    )
    await _save_encrypted_secret_blob(db, "dadata_secrets", {"api_key": next_api, "secret_key": next_sec})


async def resolve_dadata_keys(db: AsyncSession) -> tuple[str, str]:
    """Возвращает (api_key, secret_key) DaData: приоритет у UI в БД, иначе /run/secrets/dadata_*."""
    cfg = get_config()
    blob = await _load_encrypted_secret_blob(db, "dadata_secrets") or {}
    ui_api = str(blob.get("api_key") or "").strip()
    ui_sec = str(blob.get("secret_key") or "").strip()
    return (
        ui_api or cfg.secrets.dadata_api_key,
        ui_sec or cfg.secrets.dadata_secret_key,
    )


def open_imap_client(
    *,
    host: str,
    port: int,
    security_mode: str = "ssl",
    use_ssl: bool = True,
    timeout: int = 15,
) -> imaplib.IMAP4:
    """Создаёт IMAP-подключение (SSL / STARTTLS / без шифрования) с корректным TLS-контекстом."""
    mode = (security_mode or ("ssl" if use_ssl else "none")).lower().strip()
    if mode == "ssl":
        return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)
    client = imaplib.IMAP4(host, port, timeout=timeout)
    if mode in ("starttls", "tls"):
        client.starttls(ssl_context=ssl.create_default_context())
    return client
