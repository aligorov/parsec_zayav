from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_onec_api_key
from app.core.database import get_db
from app.schemas.orders import OneCAckRequest, OneCAckResponse, OneCOrdersPageOut
from app.services.onec_service import acknowledge_1c_orders, fetch_orders_for_1c
from app.services.order_filters import OrderFilterParams

router = APIRouter(
    prefix="/1c", tags=["Интеграция с 1С"], dependencies=[Depends(require_onec_api_key)]
)


@router.get(
    "/orders",
    response_model=OneCOrdersPageOut,
    summary="Получить пакет заявок для 1С (по курсору sync_seq, GUID и фильтрам)",
    description=(
        "Основной метод выгрузки заявок в 1С:Предприятие. Возвращает заявки со всеми строками (`items` + `row_guid`) "
        "в статусах `ready_for_1c`, `error_1c`, а при `include_needs_review=true` — также `needs_review` («На проверке»). "
        "Заявки и строки с признаком дубля (`is_duplicate=true`, совпадение по `ИНН + номер документа + дата отправления + грузополучатель`) в 1С не отдаются.\n\n"
        "- Каждая заявка содержит `order_guid`, а каждая табличная строка — `row_guid`.\n"
        "- Адреса отдаются в компактном формате БСП (`г.о.`, `м.р-н`, `вн.тер.г.`, `м.о.`, `г.п.`, `с.п.`) и в структуре `BSPAddressDTO`.\n\n"
        "**Примеры запросов с фильтрами для 1С:**\n"
        "- Инкрементальный забор по курсору: `/api/v1/1c/orders?after_seq=0&limit=50`\n"
        "- Включая заявки «На проверке»: `/api/v1/1c/orders?after_seq=0&include_needs_review=true`\n"
        "- По ИНН заказчика: `/api/v1/1c/orders?after_seq=0&inn=7718980630&include_needs_review=true`\n"
        "- По периоду отгрузки: `/api/v1/1c/orders?departure_date_from=01.12.2026&departure_date_to=31.12.2026`\n"
        "- По адресу погрузки/разгрузки: `/api/v1/1c/orders?origin_address=Москва&dest_address=Санкт-Петербург`\n"
        "- Точный добор по GUID заявки или строки: `/api/v1/1c/orders?order_guid=<UUID>&include_needs_review=true` или `?row_guid=<UUID>&include_needs_review=true`"
    ),
)
async def pull_orders_for_1c(
    after_seq: int = Query(default=0, ge=0, description="Монотонный курсор `sync_seq` последней принятой заявки (0 — с начала)"),
    limit: int = Query(default=50, ge=1, le=200, description="Максимальное число заявок в ответе (1..200)"),
    include_needs_review: bool = Query(default=False, description="Если `true` — отдавать также заявки в статусе «На проверке» (`needs_review`)"),
    order_guid: UUID | None = Query(default=None, description="Точный отбор по GUID заявки (`order_guid`)"),
    row_guid: UUID | None = Query(default=None, description="Отбор заявок, содержащих строку с указанным GUID (`row_guid`)"),
    inn: str | None = Query(
        default=None,
        description="Фильтр по ИНН заказчика (полное или частичное совпадение)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "sample": {"summary": "ИНН 7718980630", "value": "7718980630"},
        },
    ),
    departure_date: str | None = Query(
        default=None,
        description="Фильтр по дате отгрузки/отправления (`ДД.ММ.ГГГГ` или `YYYY-MM-DD`)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "ru_date": {"summary": "04.12.2026", "value": "04.12.2026"},
        },
    ),
    departure_date_from: str | None = Query(
        default=None,
        description="Дата отгрузки с (включительно, `ДД.ММ.ГГГГ` или `YYYY-MM-DD`)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "start": {"summary": "01.12.2026", "value": "01.12.2026"},
        },
    ),
    departure_date_to: str | None = Query(
        default=None,
        description="Дата отгрузки по (включительно, `ДД.ММ.ГГГГ` или `YYYY-MM-DD`)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "end": {"summary": "31.12.2026", "value": "31.12.2026"},
        },
    ),
    address: str | None = Query(
        default=None,
        description="Фильтр по подстроке в адресе отправления или разгрузки",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "street": {"summary": "Почтовая", "value": "Почтовая"},
        },
    ),
    origin_address: str | None = Query(
        default=None,
        description="Фильтр по подстроке в адресе отправления (погрузки)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "origin": {"summary": "Москва", "value": "Москва"},
        },
    ),
    dest_address: str | None = Query(
        default=None,
        description="Фильтр по подстроке в адресе разгрузки (доставки)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "dest": {"summary": "Санкт-Петербург", "value": "Санкт-Петербург"},
        },
    ),
    db: AsyncSession = Depends(get_db),
) -> OneCOrdersPageOut:
    filters = OrderFilterParams(
        order_guid=order_guid,
        row_guid=row_guid,
        inn=inn,
        departure_date=departure_date,
        departure_date_from=departure_date_from,
        departure_date_to=departure_date_to,
        address=address,
        origin_address=origin_address,
        dest_address=dest_address,
    )
    return await fetch_orders_for_1c(
        db,
        after_seq=after_seq,
        limit=limit,
        include_needs_review=include_needs_review,
        filters=filters,
    )


@router.post(
    "/orders/ack",
    response_model=OneCAckResponse,
    summary="Подтвердить приём заявок в 1С или вернуть ошибку",
    description=(
        "Фиксирует результат загрузки заявки в 1С: статус `imported` переводит заявку в `synced_to_1c` (с сохранением GUID и номера документа 1С), "
        "а `error` переводит заявку в `error_1c` для разбора оператором."
    ),
)
async def ack_1c_orders(
    payload: OneCAckRequest,
    db: AsyncSession = Depends(get_db),
) -> OneCAckResponse:
    return await acknowledge_1c_orders(db, payload)
