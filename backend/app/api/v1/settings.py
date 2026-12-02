from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_ui_user
from app.core.config import get_config
from app.core.database import get_db
from app.core.security import generate_api_token
from app.models.api_token import ApiToken
from app.schemas.settings import (
    AddressSettingsSchema,
    AllSettingsOut,
    ApiTokenCreateIn,
    ApiTokenCreatedOut,
    ApiTokenOut,
    ImapSettingsSchema,
    OcrSettingsSchema,
    RetentionSettingsSchema,
)
from app.services.address.dadata_client import probe_dadata_connection
from app.services.retention_service import cleanup_expired_orders
from app.services.settings_service import (
    get_all_settings,
    get_setting_group,
    open_imap_client,
    resolve_dadata_keys,
    resolve_imap_password,
    save_dadata_keys_override,
    save_imap_password_override,
    update_setting_group,
)

router = APIRouter(
    prefix="/settings",
    tags=["Настройки"],
    dependencies=[Depends(get_current_ui_user)],
)


def _sanitize_imap_out(raw_imap: dict, has_password: bool) -> ImapSettingsSchema:
    clean = dict(raw_imap)
    clean.pop("password", None)
    sec_mode = str(clean.get("security_mode") or ("ssl" if clean.get("use_ssl", True) else "none")).lower()
    if sec_mode == "tls":
        sec_mode = "starttls"
    clean["security_mode"] = sec_mode
    clean["use_ssl"] = sec_mode == "ssl"
    clean["password"] = None
    clean["password_configured"] = has_password
    return ImapSettingsSchema.model_validate(clean)


def _sanitize_address_out(
    raw_addr: dict, has_api_key: bool, has_secret_key: bool
) -> AddressSettingsSchema:
    clean = dict(raw_addr)
    clean["dadata_api_key"] = None
    clean["dadata_secret_key"] = None
    clean["clear_dadata_keys"] = False
    clean["dadata_api_key_configured"] = has_api_key
    clean["dadata_secret_key_configured"] = has_secret_key
    return AddressSettingsSchema.model_validate(clean)


@router.get(
    "",
    response_model=AllSettingsOut,
    summary="Получить текущие настройки системы",
    description="Возвращает настройки IMAP (без пароля), адресного движка ФИАС/ГАР/DaData (без ключей), OCR, политики хранения (Retention) и статус секретов.",
)
async def read_settings(db: AsyncSession = Depends(get_db)) -> AllSettingsOut:
    cfg = get_config()
    all_cfg = await get_all_settings(db)
    imap_pw = await resolve_imap_password(db)
    dadata_api, dadata_sec = await resolve_dadata_keys(db)
    return AllSettingsOut(
        imap=_sanitize_imap_out(all_cfg["imap"], bool(imap_pw)),
        address=_sanitize_address_out(all_cfg["address"], bool(dadata_api), bool(dadata_sec)),
        ocr=OcrSettingsSchema.model_validate(all_cfg["ocr"]),
        retention=RetentionSettingsSchema.model_validate(all_cfg["retention"]),
        secrets_status={
            "db_password": bool(cfg.secrets.db_password),
            "imap_password": bool(imap_pw),
            "dadata_api_key": bool(dadata_api),
            "dadata_secret_key": bool(dadata_sec),
            "onec_api_key": bool(cfg.secrets.onec_api_key),
        },
    )


@router.put(
    "/imap",
    response_model=ImapSettingsSchema,
    summary="Сохранить настройки почты (IMAP)",
    description="Сохраняет сервер, порт, режим шифрования (SSL / STARTTLS / без шифрования), логин, пароль (опционально) и отправляет NOTIFY воркеру.",
)
async def save_imap(
    payload: ImapSettingsSchema, db: AsyncSession = Depends(get_db)
) -> ImapSettingsSchema:
    data = payload.model_dump()
    new_pw = data.pop("password", None)
    data.pop("password_configured", None)
    mode = str(data.get("security_mode") or "ssl").lower()
    if mode == "tls":
        mode = "starttls"
    data["security_mode"] = mode
    data["use_ssl"] = mode == "ssl"

    if new_pw is not None and new_pw != "":
        await save_imap_password_override(db, new_pw)
    updated = await update_setting_group(db, "imap", data)
    has_pw = bool(await resolve_imap_password(db))
    return _sanitize_imap_out(updated, has_pw)


@router.put(
    "/address",
    response_model=AddressSettingsSchema,
    summary="Сохранить настройки адресного движка (DaData / ФИАС)",
    description="Сохраняет режим DaData, приоритет провайдеров, пороги уверенности и (опционально) зашифрованные ключи DaData в PostgreSQL.",
)
async def save_address(
    payload: AddressSettingsSchema, db: AsyncSession = Depends(get_db)
) -> AddressSettingsSchema:
    data = payload.model_dump()
    new_api = data.pop("dadata_api_key", None)
    new_sec = data.pop("dadata_secret_key", None)
    clear_keys = bool(data.pop("clear_dadata_keys", False))
    data.pop("dadata_api_key_configured", None)
    data.pop("dadata_secret_key_configured", None)

    if clear_keys or (new_api and new_api.strip()) or (new_sec and new_sec.strip()):
        await save_dadata_keys_override(
            db,
            api_key=new_api,
            secret_key=new_sec,
            clear=clear_keys,
        )

    updated = await update_setting_group(db, "address", data)
    dadata_api, dadata_sec = await resolve_dadata_keys(db)
    return _sanitize_address_out(updated, bool(dadata_api), bool(dadata_sec))


@router.post(
    "/dadata/test",
    summary="Проверить подключение и ключи DaData",
    description="Выполняет тестовый запрос в DaData (/suggest и, при наличии Secret-ключа, /clean) и возвращает форматированный пример адреса.",
)
async def test_dadata_connection(db: AsyncSession = Depends(get_db)) -> dict:
    return await probe_dadata_connection(db)


@router.put("/ocr", response_model=OcrSettingsSchema, summary="Сохранить настройки OCR (RapidOCR / Tesseract)")
async def save_ocr(
    payload: OcrSettingsSchema, db: AsyncSession = Depends(get_db)
) -> OcrSettingsSchema:
    updated = await update_setting_group(db, "ocr", payload.model_dump())
    return OcrSettingsSchema.model_validate(updated)


@router.put("/retention", response_model=RetentionSettingsSchema, summary="Сохранить политику хранения заявок (Retention)")
async def save_retention(
    payload: RetentionSettingsSchema, db: AsyncSession = Depends(get_db)
) -> RetentionSettingsSchema:
    updated = await update_setting_group(db, "retention", payload.model_dump())
    return RetentionSettingsSchema.model_validate(updated)


@router.post("/retention/cleanup", summary="Удалить устаревшие заявки вручную")
async def run_retention_cleanup(db: AsyncSession = Depends(get_db)) -> dict:
    return await cleanup_expired_orders(db, force=True)


def _sync_test_imap(
    host: str,
    port: int,
    security_mode: str,
    use_ssl: bool,
    username: str,
    password: str,
    folder: str,
) -> dict:
    if not host or not username or not password:
        return {
            "ok": False,
            "error": "Не заполнены IMAP-сервер, логин или пароль почты",
        }
    client = None
    try:
        client = open_imap_client(
            host=host,
            port=port,
            security_mode=security_mode,
            use_ssl=use_ssl,
            timeout=10,
        )
        client.login(username, password)
        typ, data = client.select(folder, readonly=True)
        count = int(data[0].decode()) if typ == "OK" and data and data[0] else 0
        return {"ok": True, "messages_in_folder": count}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass


@router.post(
    "/imap/test",
    summary="Проверить подключение к почте (IMAP)",
    description="Выполняет тестовый вход в IMAP (SSL / STARTTLS / без шифрования) и возвращает число писем в выбранной папке.",
)
async def test_imap_connection(db: AsyncSession = Depends(get_db)) -> dict:
    imap_cfg = await get_setting_group(db, "imap")
    imap_pw = await resolve_imap_password(db)
    return await asyncio.to_thread(
        _sync_test_imap,
        str(imap_cfg.get("host", "")),
        int(imap_cfg.get("port", 993)),
        str(imap_cfg.get("security_mode", "ssl")),
        bool(imap_cfg.get("use_ssl", True)),
        str(imap_cfg.get("username", "")),
        imap_pw,
        str(imap_cfg.get("folder", "INBOX")),
    )


@router.get(
    "/tokens",
    response_model=list[ApiTokenOut],
    summary="Список созданных Bearer / API-токенов",
    description="Возвращает метаданные выпущенных токенов (только префикс, без секретного значения).",
)
async def list_api_tokens(db: AsyncSession = Depends(get_db)) -> list[ApiTokenOut]:
    rows = (
        await db.execute(select(ApiToken).order_by(ApiToken.created_at.desc()))
    ).scalars().all()
    return [ApiTokenOut.model_validate(r) for r in rows]


@router.post(
    "/tokens",
    response_model=ApiTokenCreatedOut,
    status_code=status.HTTP_201_CREATED,
    summary="Создать новый Bearer / API-токен",
    description=(
        "Генерирует персональный токен (`gk_tok_...`), сохраняет в PostgreSQL его SHA-256 хэш и возвращает полный токен один раз. "
        "Токен со scope `all` работает и в `Authorization: Bearer ...` (Swagger / API заявок), и в 1С (`X-API-Key` / `Bearer`)."
    ),
)
async def create_api_token(
    payload: ApiTokenCreateIn, db: AsyncSession = Depends(get_db)
) -> ApiTokenCreatedOut:
    raw, prefix, digest = generate_api_token()
    expires_at = (
        datetime.now(UTC) + timedelta(days=payload.expires_days)
        if payload.expires_days is not None
        else None
    )
    tok = ApiToken(
        name=payload.name.strip(),
        scope=payload.scope,
        token_prefix=prefix,
        token_hash=digest,
        is_active=True,
        expires_at=expires_at,
    )
    db.add(tok)
    await db.commit()
    await db.refresh(tok)
    return ApiTokenCreatedOut(
        **ApiTokenOut.model_validate(tok).model_dump(),
        token=raw,
    )


@router.delete(
    "/tokens/{token_id}",
    summary="Отозвать (удалить) Bearer-токен",
)
async def delete_api_token(token_id: UUID, db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    tok = await db.get(ApiToken, token_id)
    if not tok:
        raise HTTPException(status_code=404, detail="Токен не найден")
    await db.delete(tok)
    await db.commit()
    return {"status": "deleted"}
