from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import get_config
from app.core.database import get_engine
from app.core.logging import configure_logging, correlation_id_ctx, new_correlation_id


def _downgrade_schema_to_openapi_30(node: Any) -> Any:
    """Конвертирует Pydantic v2 / OpenAPI 3.1 (anyOf null, type list, const) в OpenAPI 3.0.2 для 1С."""
    if isinstance(node, list):
        return [_downgrade_schema_to_openapi_30(item) for item in node]
    if not isinstance(node, dict):
        return node

    out: dict[str, Any] = {}
    for k, v in node.items():
        out[k] = _downgrade_schema_to_openapi_30(v)

    if "contentMediaType" in out:
        out.pop("contentMediaType")
        out.setdefault("format", "binary")

    if "const" in out:
        val = out.pop("const")
        out["enum"] = [val]

    if "examples" in out and isinstance(out["examples"], list) and out["examples"]:
        vals = out.pop("examples")
        out.setdefault("example", vals[0])

    if isinstance(out.get("type"), list):
        non_null = [t for t in out["type"] if t != "null"]
        has_null = len(non_null) < len(out["type"])
        if len(non_null) == 1:
            out["type"] = non_null[0]
            if has_null:
                out["nullable"] = True

    if "anyOf" in out and isinstance(out["anyOf"], list):
        variants = out["anyOf"]
        non_null_variants = [v for v in variants if not (isinstance(v, dict) and v.get("type") == "null")]
        has_null = len(non_null_variants) < len(variants)
        if has_null and len(non_null_variants) == 1:
            merged = dict(non_null_variants[0])
            del out["anyOf"]
            for k, v in out.items():
                if k not in merged:
                    merged[k] = v
            if "$ref" in merged and len(merged) > 1:
                ref_val = merged.pop("$ref")
                merged["allOf"] = [{"$ref": ref_val}]
            merged["nullable"] = True
            return merged
        if has_null and len(non_null_variants) > 1:
            out["anyOf"] = non_null_variants
            out["nullable"] = True

    if isinstance(out.get("exclusiveMinimum"), (int, float)):
        out["minimum"] = out.pop("exclusiveMinimum")
        out["exclusiveMinimum"] = True
    if isinstance(out.get("exclusiveMaximum"), (int, float)):
        out["maximum"] = out.pop("exclusiveMaximum")
        out["exclusiveMaximum"] = True

    return out


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = get_config()
    configure_logging(cfg.app.log_level)
    try:
        yield
    finally:
        await get_engine().dispose()


OPENAPI_TAGS = [
    {
        "name": "Интеграция с 1С",
        "description": (
            "Забор заявок системой 1С:Предприятие (Cursor Pull по `sync_seq`, GUID и фильтрам) "
            "и подтверждение загрузки (ACK / ошибка). Авторизация по заголовку `X-API-Key`."
        ),
    },
    {
        "name": "Заявки",
        "description": (
            "Загрузка и разбор заявок (`.xls` BIFF8, `.xlsx`, `.pdf` + OCR, `.csv`, `.html`, тело письма), "
            "фильтрация по ИНН/дате отгрузки/адресу/GUID, ручная проверка и выгрузка эталонного 15-колоночного шаблона."
        ),
    },
    {
        "name": "Адреса ФИАС/ГАР",
        "description": "Обогащение городов/регионов, сокращения БСП (`г.о.`, `м.р-н`, `вн.тер.г.`, `м.о.`, `г.п.`, `с.п.`), публичный ФИАС/ГАР ФНС, локальный кэш `pg_trgm`.",
    },
    {
        "name": "Профили таблиц",
        "description": "Сохранённые сопоставления колонок Excel/PDF для постоянных контрагентов.",
    },
    {
        "name": "Настройки",
        "description": "Настройка почты IMAP (SSL/STARTTLS/порты/логин/пароль), адресного движка ФИАС, OCR и срока хранения заявок (Retention).",
    },
    {"name": "Авторизация", "description": "Вход, выход и проверка сессии оператора Web UI."},
    {"name": "Состояние системы", "description": "Мониторинг БД PostgreSQL, воркеров (`imap_ingestor`, `parser_worker`) и лимитов."},
]


def create_app() -> FastAPI:
    cfg = get_config()
    application = FastAPI(
        title=cfg.app.name,
        version=cfg.app.version,
        openapi_tags=OPENAPI_TAGS,
        description=(
            "## Сервис разбора заявок, нормализации адресов ФИАС/ГАР и интеграции с 1С\n\n"
            "### Жизненный цикл заявки\n"
            "1. **Загрузка и разбор**: письмо с IMAP или загрузка через Web UI → парсинг к эталонному 15-колоночному шаблону.\n"
            "2. **Нормализация адресов**: очистка ПДн (152-ФЗ), автодополнение города/региона, "
            "сокращения по справочнику 1С `МуниципальныеРайоны` (`г.о.`, `м.р-н`, `вн.тер.г.`, `м.о.`, `г.п.`, `вн.р-н`, `с.п.`, `меж.тер.`), "
            "проверка по публичному ФИАС/ГАР ФНС и локальному кэшу `pg_trgm`.\n"
            "3. **Статусы**:\n"
            "   - `needs_review` (*На проверке*) — часть адресов/полей требует внимания оператора (или уверенность ниже порога).\n"
            "   - `ready_for_1c` (*Готова для 1С*) — все ключевые поля и адреса подтверждены (или включена автоотправка).\n"
            "   - `synced_to_1c` (*Выгружена в 1С*) — 1С подтвердила создание документа через `POST /api/v1/1c/orders/ack`.\n"
            "   - `error_1c` (*Ошибка 1С*) — 1С вернула ошибку записи для разбора оператором.\n"
            "4. **Выборка в 1С**: `GET /api/v1/1c/orders` с фильтрацией по `order_guid`, `row_guid`, `inn`, `departure_date` (`ДД.ММ.ГГГГ` / `YYYY-MM-DD`), "
            "`departure_date_from`, `departure_date_to`, `address`, `origin_address`, `dest_address` и `include_needs_review`.\n"
            "5. **Автоочистка (Retention)**: по умолчанию заявки старше **14 дней** удаляются автоматически по мере появления новых и по расписанию воркера (кэш ФИАС и профили сохраняются)."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.security.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        cid = request.headers.get("X-Correlation-ID") or new_correlation_id()
        token = correlation_id_ctx.set(cid)
        try:
            response = await call_next(request)
            response.headers["X-Correlation-ID"] = cid
            return response
        finally:
            correlation_id_ctx.reset(token)

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            content={
                "error_code": "INTERNAL_ERROR",
                "detail": str(exc),
                "correlation_id": correlation_id_ctx.get("-"),
            },
        )

    application.include_router(api_router, prefix="/api/v1")

    def custom_openapi() -> dict[str, Any]:
        if application.openapi_schema:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            openapi_version="3.0.2",
            description=application.description,
            tags=application.openapi_tags,
            routes=application.routes,
        )
        schema["openapi"] = "3.0.2"
        schema = _downgrade_schema_to_openapi_30(schema)
        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]
    return application


app = create_app()
