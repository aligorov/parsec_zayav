from __future__ import annotations

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_current_ui_user
from app.core.database import get_db
from app.models.job import ProcessingJob
from app.models.mail import Attachment
from app.models.order import Order, OrderItem
from app.schemas.orders import (
    FlatOrderItemOut,
    OneCOrderDTO,
    OrderDetailOut,
    OrderItemOut,
    OrderReviewUpdate,
    OrderSummaryOut,
)
from app.services.address.enricher import resolve_stored_issues
from app.services.onec_service import _to_onec_dto
from app.services.order_filters import (
    OrderFilterParams,
    filter_order_items,
    query_orders_with_filters,
)
from app.services.order_service import (
    apply_manual_review,
    export_order_to_xlsx_bytes,
    export_orders_to_canonical_csv_bytes,
    export_orders_to_canonical_xlsx_bytes,
    process_attachment_to_order,
)
from app.services.parsers.detector import detect_file_format
from app.services.storage_service import save_bytes_to_storage

router = APIRouter(prefix="/orders", tags=["Заявки"], dependencies=[Depends(get_current_ui_user)])


def _order_to_summary(order: Order, items_count: int) -> OrderSummaryOut:
    details = order.fias_details or {}
    origin_issues = (
        resolve_stored_issues(
            raw_address=order.origin_raw_address,
            normalized_address=order.origin_normalized_address,
            postal_code=order.origin_postal_code,
            fias_id=order.origin_fias_id,
            fias_details=details,
            details_key="origin_validation_issues",
        )
        if (order.origin_raw_address or order.origin_normalized_address)
        else []
    )
    dest_issues = (
        resolve_stored_issues(
            raw_address=order.raw_address,
            normalized_address=order.normalized_address,
            postal_code=order.postal_code,
            fias_id=order.fias_id,
            fias_details=details,
        )
        if (order.raw_address or order.normalized_address)
        else ["Адрес разгрузки не заполнен"]
    )
    return OrderSummaryOut(
        id=order.id,
        order_guid=order.id,
        sync_seq=order.sync_seq,
        attachment_id=order.attachment_id,
        status=order.status,
        is_duplicate=bool(order.is_duplicate),
        duplicate_of_order_id=order.duplicate_of_order_id,
        onec_status=order.onec_status,
        onec_guid=order.onec_guid,
        onec_number=order.onec_number,
        onec_error=order.onec_error,
        order_number=order.order_number,
        order_date=order.order_date,
        sender_email=order.sender_email,
        subject=order.subject,
        counterparty_inn=order.counterparty_inn,
        counterparty_name=order.counterparty_name,
        origin_raw_address=order.origin_raw_address,
        origin_normalized_address=order.origin_normalized_address,
        origin_confidence=float(order.origin_confidence or 0.0),
        origin_fias_id=order.origin_fias_id,
        raw_address=order.raw_address,
        normalized_address=order.normalized_address,
        address_confidence=float(order.address_confidence or 0.0),
        address_source=order.address_source,
        fias_id=order.fias_id,
        postal_code=order.postal_code,
        origin_issues=origin_issues,
        dest_issues=dest_issues,
        items_count=items_count,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def _item_to_out_dict(it: OrderItem) -> dict:
    return {
        "id": it.id,
        "row_guid": it.id,
        "line_no": it.line_no,
        "customer_inn": it.customer_inn,
        "row_num_raw": it.row_num_raw,
        "document_number": it.document_number,
        "transport_type": it.transport_type,
        "origin_raw_address": it.origin_raw_address,
        "origin_normalized_address": it.origin_normalized_address,
        "origin_confidence": it.origin_confidence,
        "origin_source": it.origin_source,
        "origin_fias_id": it.origin_fias_id,
        "origin_postal_code": it.origin_postal_code,
        "origin_fias_details": it.origin_fias_details or {},
        "origin_bsp_address": it.origin_bsp_address or {},
        "origin_issues": (
            resolve_stored_issues(
                raw_address=it.origin_raw_address,
                normalized_address=it.origin_normalized_address,
                postal_code=it.origin_postal_code,
                fias_id=it.origin_fias_id,
                fias_details=it.origin_fias_details or {},
            )
            if (it.origin_raw_address or it.origin_normalized_address)
            else []
        ),
        "departure_date": it.departure_date,
        "consignee": it.consignee,
        "raw_address": it.raw_address,
        "normalized_address": it.normalized_address,
        "address_confidence": it.address_confidence,
        "dest_source": it.dest_source,
        "fias_id": it.fias_id,
        "dest_postal_code": it.dest_postal_code,
        "dest_fias_details": it.dest_fias_details or {},
        "bsp_address": it.bsp_address or {},
        "dest_issues": (
            resolve_stored_issues(
                raw_address=it.raw_address,
                normalized_address=it.normalized_address,
                postal_code=it.dest_postal_code,
                fias_id=it.fias_id,
                fias_details=it.dest_fias_details or {},
            )
            if (it.raw_address or it.normalized_address)
            else []
        ),
        "arrival_date": it.arrival_date,
        "pallets": float(it.pallets) if it.pallets is not None else None,
        "weight_kg": float(it.weight_kg) if it.weight_kg is not None else None,
        "volume_m3": float(it.volume_m3) if it.volume_m3 is not None else None,
        "temperature_regime": it.temperature_regime,
        "cost": float(it.cost) if it.cost is not None else None,
        "comment": it.comment,
        "article": it.article,
        "name": it.name,
        "unit": it.unit,
        "quantity": float(it.quantity) if it.quantity is not None else None,
        "price": float(it.price) if it.price is not None else None,
        "total": float(it.total) if it.total is not None else None,
        "is_duplicate": bool(it.is_duplicate),
        "duplicate_of_order_id": it.duplicate_of_order_id,
    }


@router.get("/stats", summary="Сводная статистика по заявкам и очереди задач")
async def orders_stats(db: AsyncSession = Depends(get_db)) -> dict:
    order_rows = (
        await db.execute(select(Order.status, func.count(Order.id)).group_by(Order.status))
    ).all()
    job_rows = (
        await db.execute(
            select(ProcessingJob.status, func.count(ProcessingJob.id)).group_by(ProcessingJob.status)
        )
    ).all()
    quarantine_jobs = (
        await db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.status == "quarantine")
            .order_by(ProcessingJob.updated_at.desc())
            .limit(20)
        )
    ).scalars().all()
    duplicates_count = (
        await db.execute(select(func.count(Order.id)).where(Order.is_duplicate.is_(True)))
    ).scalar_one()
    return {
        "orders_by_status": {s: c for s, c in order_rows},
        "duplicates_count": int(duplicates_count or 0),
        "jobs_by_status": {s: c for s, c in job_rows},
        "quarantine": [
            {
                "id": str(j.id),
                "attachment_id": str(j.attachment_id),
                "attempts": j.attempts,
                "last_error": j.last_error,
                "updated_at": j.updated_at.isoformat() if j.updated_at else None,
            }
            for j in quarantine_jobs
        ],
    }


@router.post(
    "/quarantine/retry",
    summary="Повторно запустить задачи из карантина",
    description="Переводит задачи очереди обработки из статуса `quarantine` обратно в `pending` и уведомляет `parser_worker`.",
)
async def retry_quarantine_jobs(db: AsyncSession = Depends(get_db)) -> dict:
    jobs = (
        await db.execute(select(ProcessingJob).where(ProcessingJob.status == "quarantine"))
    ).scalars().all()
    for job in jobs:
        job.status = "pending"
        job.attempts = 0
        job.locked_by = None
        job.locked_at = None
        job.last_error = None
    if jobs:
        await db.commit()
        if db.bind and db.bind.dialect.name == "postgresql":
            await db.execute(text("SELECT pg_notify('jobs_available', 'quarantine_retry')"))
            await db.commit()
    return {"retried_jobs": len(jobs)}


@router.post(
    "/reparse-all",
    summary="Перепарсить все существующие заявки",
    description="Повторно применяет парсер таблиц и нормализатор адресов ко всем заявкам в базе (PDF-документы ставятся в очередь OCR-воркера).",
)
async def reparse_all_orders(db: AsyncSession = Depends(get_db)) -> dict:
    all_orders = (await db.execute(select(Order).order_by(Order.created_at.asc()))).scalars().all()
    reparsed = 0
    queued_pdf = 0
    failed: list[str] = []
    for o in all_orders:
        att = await db.get(Attachment, o.attachment_id)
        if att and att.detected_format == "pdf":
            job = ProcessingJob(attachment_id=att.id, status="pending")
            db.add(job)
            queued_pdf += 1
        else:
            try:
                await process_attachment_to_order(db, o.attachment_id, existing_order_id=o.id)
                reparsed += 1
            except Exception as exc:
                await db.rollback()
                failed.append(f"{o.id}: {exc}")
    if queued_pdf > 0:
        await db.commit()
        if db.bind and db.bind.dialect.name == "postgresql":
            await db.execute(text("SELECT pg_notify('jobs_available', 'reparse_all')"))
            await db.commit()
    return {"total_orders": len(all_orders), "reparsed": reparsed, "queued_pdf": queued_pdf, "failed": failed}


def _filter_params(
    q: str | None = Query(
        default=None,
        description="Общий текстовый поиск (номер документа, контрагент, ИНН, адрес, грузополучатель, email)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "doc_number": {"summary": "По номеру заявки", "value": "5672"},
            "consignee": {"summary": "По грузополучателю", "value": "Светофор"},
        },
    ),
    order_guid: UUID | None = Query(
        default=None,
        description="Отбор по GUID заявки (`order_guid`), например `550e8400-e29b-41d4-a716-446655440000`",
    ),
    row_guid: UUID | None = Query(
        default=None,
        description="Отбор по GUID табличной строки (`row_guid`), например `550e8400-e29b-41d4-a716-446655440001`",
    ),
    inn: str | None = Query(
        default=None,
        description="ИНН заказчика (полное или частичное совпадение на уровне шапки и строк)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "grando": {"summary": "ИНН 7718980630", "value": "7718980630"},
            "ostankino": {"summary": "ИНН 7701808423", "value": "7701808423"},
        },
    ),
    departure_date: str | None = Query(
        default=None,
        description="Точная дата отгрузки (`ДД.ММ.ГГГГ` или `YYYY-MM-DD`)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "ru_date": {"summary": "Формат ДД.ММ.ГГГГ", "value": "04.12.2026"},
            "iso_date": {"summary": "Формат YYYY-MM-DD", "value": "2026-12-04"},
        },
    ),
    departure_date_from: str | None = Query(
        default=None,
        description="Дата отгрузки с (включительно, `ДД.ММ.ГГГГ` или `YYYY-MM-DD`)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "start": {"summary": "С 01.12.2026", "value": "01.12.2026"},
        },
    ),
    departure_date_to: str | None = Query(
        default=None,
        description="Дата отгрузки по (включительно, `ДД.ММ.ГГГГ` или `YYYY-MM-DD`)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "end": {"summary": "По 31.12.2026", "value": "31.12.2026"},
        },
    ),
    address: str | None = Query(
        default=None,
        description="Подстрока в адресе отправления или разгрузки (сыром или нормализованном)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "city": {"summary": "По городу (Москва)", "value": "Москва"},
            "street": {"summary": "По улице (Почтовая)", "value": "Почтовая"},
        },
    ),
    origin_address: str | None = Query(
        default=None,
        description="Подстрока в адресе отправления (погрузки)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "dolg": {"summary": "Долгопрудный", "value": "Долгопрудный"},
        },
    ),
    dest_address: str | None = Query(
        default=None,
        description="Подстрока в адресе разгрузки (доставки)",
        openapi_examples={
            "none": {"summary": "Без фильтра", "value": ""},
            "spb": {"summary": "Санкт-Петербург", "value": "Санкт-Петербург"},
        },
    ),
) -> OrderFilterParams:
    return OrderFilterParams(
        q=q,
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


@router.get(
    "/export-canonical.xlsx",
    summary="Массовая выгрузка в эталонный Excel (.xlsx)",
    description=(
        "Выгружает отобранные по фильтрам заявки в эталонном 15-колоночном формате "
        "(при `include_guids=true` добавляются `GUID заявки` и `GUID строки`).\n\n"
        "**Примеры запросов:**\n"
        "- По ИНН с GUID: `/api/v1/orders/export-canonical.xlsx?inn=7718980630&include_guids=true`\n"
        "- По периоду отгрузки и адресу: `/api/v1/orders/export-canonical.xlsx?departure_date_from=01.12.2026&departure_date_to=31.12.2026&address=Москва`"
    ),
)
async def export_bulk_canonical_xlsx(
    status_filter: str | None = Query(default=None, alias="status", description="Фильтр по статусу заявки (включая `duplicate`)"),
    is_duplicate: bool | None = Query(default=None, description="Фильтр по признаку дубля (`true` / `false`)"),
    after_seq: int | None = Query(default=None, ge=0, description="Монотонный курсор `sync_seq`"),
    limit: int = Query(default=500, ge=1, le=2000, description="Максимум заявок для выгрузки"),
    include_guids: bool = Query(default=False, description="Включать колонки GUID заявки и GUID строки"),
    filters: OrderFilterParams = Depends(_filter_params),
    db: AsyncSession = Depends(get_db),
) -> Response:
    stmt = _build_filtered_orders_stmt(
        status_filter=status_filter,
        is_duplicate=is_duplicate,
        after_seq=after_seq,
    )
    orders = await query_orders_with_filters(db, stmt, filters, offset=0, limit=limit)
    data = export_orders_to_canonical_xlsx_bytes(
        [(o, filter_order_items(o, filters)) for o in orders],
        include_guids=include_guids,
    )
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="canonical_orders.xlsx"'},
    )


@router.get(
    "/export-canonical.csv",
    summary="Массовая выгрузка в эталонный CSV",
    description="Выгружает отобранные заявки в CSV (UTF-8 с BOM) с эталонной 2-строчной шапкой.",
)
async def export_bulk_canonical_csv(
    status_filter: str | None = Query(default=None, alias="status", description="Фильтр по статусу заявки (включая `duplicate`)"),
    is_duplicate: bool | None = Query(default=None, description="Фильтр по признаку дубля (`true` / `false`)"),
    after_seq: int | None = Query(default=None, ge=0, description="Монотонный курсор `sync_seq`"),
    limit: int = Query(default=500, ge=1, le=2000, description="Максимум заявок для выгрузки"),
    include_guids: bool = Query(default=False, description="Включать колонки GUID заявки и GUID строки"),
    filters: OrderFilterParams = Depends(_filter_params),
    db: AsyncSession = Depends(get_db),
) -> Response:
    stmt = _build_filtered_orders_stmt(
        status_filter=status_filter,
        is_duplicate=is_duplicate,
        after_seq=after_seq,
    )
    orders = await query_orders_with_filters(db, stmt, filters, offset=0, limit=limit)
    data = export_orders_to_canonical_csv_bytes(
        [(o, filter_order_items(o, filters)) for o in orders],
        include_guids=include_guids,
    )
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="canonical_orders.csv"'},
    )


def _build_filtered_orders_stmt(
    *,
    status_filter: str | None,
    is_duplicate: bool | None,
    after_seq: int | None,
):
    stmt = select(Order).options(selectinload(Order.items))
    if after_seq is not None:
        stmt = stmt.where(Order.sync_seq > after_seq).order_by(Order.sync_seq.asc())
    else:
        stmt = stmt.order_by(Order.created_at.desc())

    if status_filter == "duplicate":
        stmt = stmt.where(Order.is_duplicate.is_(True))
    elif status_filter:
        stmt = stmt.where(Order.status == status_filter)
    if is_duplicate is not None:
        stmt = stmt.where(Order.is_duplicate.is_(is_duplicate))
    return stmt


@router.get(
    "/items",
    response_model=list[FlatOrderItemOut],
    summary="Построчный список рейсов/заявок из таблиц с фильтрами",
    description=(
        "Возвращает табличные строки (`order_items`) всех загруженных файлов в плоском виде (1 запись = 1 строка таблицы, "
        "удобно для многострочных Excel/PDF вроде 607-строчных файлов) с фильтрацией по ИНН, дате отгрузки, адресам, GUID, курсору `after_seq` и пагинацией.\n\n"
        "**Примеры запросов:**\n"
        "- Первые 50 строк: `/api/v1/orders/items?limit=50&offset=0`\n"
        "- По курсору `sync_seq`: `/api/v1/orders/items?after_seq=100&limit=100`\n"
        "- По дате отгрузки: `/api/v1/orders/items?departure_date=01.12.2025&limit=50`\n"
        "- По периоду отгрузки: `/api/v1/orders/items?departure_date_from=01.12.2025&departure_date_to=31.12.2025`\n"
        "- По адресу доставки: `/api/v1/orders/items?dest_address=Шушары`\n"
        "- По ИНН и строке: `/api/v1/orders/items?inn=7730248208&row_guid=<UUID>`"
    ),
)
async def list_order_items(
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="Статус документа (`needs_review`, `ready_for_1c`, `synced_to_1c`, `error_1c`, `rejected`, `duplicate`)",
        openapi_examples={
            "none": {"summary": "Все статусы", "value": ""},
            "needs_review": {"summary": "На проверке", "value": "needs_review"},
            "ready_for_1c": {"summary": "Готовы для 1С", "value": "ready_for_1c"},
        },
    ),
    is_duplicate: bool | None = Query(
        default=None,
        description="Фильтр по признаку дубля (`true` — только дубли, `false` — без дублей)",
    ),
    after_seq: int | None = Query(
        default=None,
        ge=0,
        description="Монотонный курсор `sync_seq`: если задан, возвращает строки заявок с `sync_seq > after_seq` по возрастанию `sync_seq`",
    ),
    filters: OrderFilterParams = Depends(_filter_params),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[FlatOrderItemOut]:
    stmt = _build_filtered_orders_stmt(
        status_filter=status_filter,
        is_duplicate=None if is_duplicate is True else is_duplicate,
        after_seq=after_seq,
    )
    orders = await query_orders_with_filters(db, stmt, filters, offset=0, limit=500)
    flat_items: list[FlatOrderItemOut] = []
    for o in orders:
        for it in filter_order_items(o, filters):
            row_is_dup = bool(o.is_duplicate or it.is_duplicate)
            if is_duplicate is not None and row_is_dup != is_duplicate:
                continue
            flat_items.append(
                FlatOrderItemOut(
                    **_item_to_out_dict(it),
                    order_guid=o.id,
                    sync_seq=o.sync_seq,
                    order_status=o.status,
                    sender_email=o.sender_email,
                    subject=o.subject,
                )
            )
    return flat_items[offset : offset + limit]


@router.get(
    "",
    response_model=list[OrderSummaryOut],
    summary="Список заявок (документов) с фильтрами",
    description=(
        "Возвращает список загруженных заявок (документов) с фильтрацией по статусу, ИНН, дате отгрузки, адресам, GUID и курсору `after_seq`.\n\n"
        "> **Важно:** 1 элемент ответа = 1 загруженный файл/документ (поле `items_count` показывает число подходящих строк внутри файла; "
        "получить строки таблицы плоским списком можно через `GET /api/v1/orders/items?limit=50&offset=0`, а для регламентного забора в 1С — `GET /api/v1/1c/orders`). "
        "Состояние очереди задач и карантина см. в `GET /api/v1/orders/stats`.\n\n"
        "**Примеры запросов с фильтрами:**\n"
        "- Все документы (по умолчанию, новые сверху): `/api/v1/orders?limit=50&offset=0`\n"
        "- Инкрементально по курсору `sync_seq`: `/api/v1/orders?limit=100&departure_date_from=01.12.2026&after_seq=0`\n"
        "- Построчный список всех строк (для многострочных Excel): `/api/v1/orders/items?limit=50&offset=0`\n"
        "- По статусу: `/api/v1/orders?status=needs_review` или `/api/v1/orders?status=ready_for_1c`\n"
        "- По ИНН заказчика: `/api/v1/orders?inn=7718980630`\n"
        "- По точной дате отгрузки: `/api/v1/orders?departure_date=04.12.2026`\n"
        "- По периоду отгрузки: `/api/v1/orders?departure_date_from=01.12.2026&departure_date_to=31.12.2026`\n"
        "- По адресу (погрузка или выгрузка): `/api/v1/orders?address=Почтовая`\n"
        "- По адресам отправления и назначения: `/api/v1/orders?origin_address=Москва&dest_address=Санкт-Петербург`\n"
        "- По GUID документа или строки: `/api/v1/orders?order_guid=<UUID>` или `/api/v1/orders?row_guid=<UUID>`\n"
        "- Комбинированный фильтр: `/api/v1/orders?inn=7718980630&departure_date_from=01.12.2026&address=Литвиново`"
    ),
)
async def list_orders(
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="Статус заявки (`needs_review`, `ready_for_1c`, `synced_to_1c`, `error_1c`, `rejected`, `duplicate`)",
        openapi_examples={
            "none": {"summary": "Все статусы", "value": ""},
            "needs_review": {"summary": "На проверке", "value": "needs_review"},
            "ready_for_1c": {"summary": "Готовы для 1С", "value": "ready_for_1c"},
            "synced_to_1c": {"summary": "Выгружены в 1С", "value": "synced_to_1c"},
            "duplicate": {"summary": "Только дубли", "value": "duplicate"},
        },
    ),
    is_duplicate: bool | None = Query(
        default=None,
        description="Фильтр по признаку дубля (`true` — только дубли, `false` — без дублей)",
    ),
    after_seq: int | None = Query(
        default=None,
        ge=0,
        description="Монотонный курсор `sync_seq`: если задан, возвращает заявки с `sync_seq > after_seq` по возрастанию `sync_seq`",
    ),
    filters: OrderFilterParams = Depends(_filter_params),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[OrderSummaryOut]:
    stmt = _build_filtered_orders_stmt(
        status_filter=status_filter,
        is_duplicate=is_duplicate,
        after_seq=after_seq,
    )
    rows = await query_orders_with_filters(db, stmt, filters, offset=offset, limit=limit)
    return [_order_to_summary(o, len(filter_order_items(o, filters))) for o in rows]


@router.post(
    "/upload",
    status_code=status.HTTP_201_CREATED,
    summary="Загрузить файл заявки вручную",
    description="Принимает `.xls`, `.xlsx`, `.pdf`, `.csv`, `.html`, `.xml`. По умолчанию ставит в очередь воркера (`parser_worker`); при `process_now=true` разбирает синхронно.",
)
async def upload_order_file(
    file: UploadFile = File(...),
    process_now: bool = Query(default=False, description="Если true — разобрать синхронно (для быстрой отладки)"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    raw_bytes = await file.read()
    filename = file.filename or "upload.bin"
    try:
        path, digest = save_bytes_to_storage(raw_bytes, filename, subdir="manual")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    detected_fmt = detect_file_format(path, filename)
    att = Attachment(
        filename=filename,
        detected_format=detected_fmt,
        sha256=digest,
        file_size=len(raw_bytes),
        storage_path=str(path),
        source_type="manual_upload",
    )
    db.add(att)
    await db.flush()

    if process_now:
        job = ProcessingJob(attachment_id=att.id, status="done", attempts=1)
        db.add(job)
        await db.commit()
        order = await process_attachment_to_order(db, att.id)
        return {
            "attachment_id": str(att.id),
            "job_id": str(job.id),
            "order_id": str(order.id),
            "status": order.status,
            "detected_format": att.detected_format,
        }

    job = ProcessingJob(attachment_id=att.id, status="pending")
    db.add(job)
    await db.commit()
    if db.bind and db.bind.dialect.name == "postgresql":
        await db.execute(text("SELECT pg_notify('jobs_available', :jid)"), {"jid": str(job.id)})
        await db.commit()

    return {
        "attachment_id": str(att.id),
        "job_id": str(job.id),
        "order_id": None,
        "status": "queued",
        "detected_format": detected_fmt,
    }


@router.get("/{order_id}", response_model=OrderDetailOut, summary="Карточка заявки и табличные строки")
async def get_order(order_id: UUID, db: AsyncSession = Depends(get_db)) -> OrderDetailOut:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    att = await db.get(Attachment, order.attachment_id)
    return OrderDetailOut(
        **_order_to_summary(order, len(order.items)).model_dump(),
        profile_id=order.profile_id,
        delivery_comment=order.delivery_comment,
        cleaned_address=order.cleaned_address,
        origin_source=order.origin_source,
        origin_postal_code=order.origin_postal_code,
        origin_bsp_address=order.origin_bsp_address or {},
        gar_object_id=order.gar_object_id,
        oktmo=order.oktmo,
        okato=order.okato,
        fias_details=order.fias_details or {},
        bsp_address=order.bsp_address or {},
        preview_data=order.preview_data or {},
        parse_warnings=order.parse_warnings or [],
        detected_format=att.detected_format if att else "unknown",
        filename=att.filename if att else "",
        items=[OrderItemOut(**_item_to_out_dict(it)) for it in order.items],
    )


@router.patch("/{order_id}/review", response_model=OrderDetailOut, summary="Сохранить правки оператора и утвердить для 1С")
async def review_order(
    order_id: UUID,
    patch: OrderReviewUpdate,
    db: AsyncSession = Depends(get_db),
) -> OrderDetailOut:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    await apply_manual_review(db, order, patch)
    return await get_order(order_id, db)


@router.post("/{order_id}/reparse", response_model=OrderDetailOut, summary="Перепарсить заявку (включая OCR для PDF через worker)")
async def reparse_order(order_id: UUID, db: AsyncSession = Depends(get_db)) -> OrderDetailOut:
    import asyncio
    from app.core.database import get_session_factory

    order = await db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    att = await db.get(Attachment, order.attachment_id)
    if att and att.detected_format == "pdf":
        # Скан-PDF требуют RapidOCR/Tesseract, установленных в контейнере parser_worker
        job = ProcessingJob(attachment_id=att.id, status="pending")
        db.add(job)
        await db.commit()
        if db.bind and db.bind.dialect.name == "postgresql":
            await db.execute(text("SELECT pg_notify('jobs_available', :jid)"), {"jid": str(job.id)})
            await db.commit()
        poll_factory = get_session_factory()
        for _ in range(50):
            await asyncio.sleep(0.5)
            async with poll_factory() as poll_db:
                status_val = (
                    await poll_db.execute(select(ProcessingJob.status).where(ProcessingJob.id == job.id))
                ).scalar_one_or_none()
                if status_val in ("done", "quarantine"):
                    break
        await db.rollback()
        db.expire_all()
        return await get_order(order_id, db)

    await process_attachment_to_order(db, order.attachment_id, existing_order_id=order.id)
    return await get_order(order_id, db)


@router.post("/{order_id}/reject", response_model=OrderDetailOut, summary="Отклонить заявку")
async def reject_order(order_id: UUID, db: AsyncSession = Depends(get_db)) -> OrderDetailOut:
    order = await db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    order.status = "rejected"
    await db.commit()
    return await get_order(order_id, db)


@router.post(
    "/{order_id}/duplicate",
    response_model=OrderDetailOut,
    summary="Установить или снять признак дубля",
    description="Позволяет вручную пометить заявку как дубль (не отдавать в 1С) или снять признак дубля.",
)
async def set_order_duplicate_flag(
    order_id: UUID,
    is_duplicate: bool = Query(default=True, description="`true` — пометить как дубль, `false` — снять метку дубля"),
    db: AsyncSession = Depends(get_db),
) -> OrderDetailOut:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    order.is_duplicate = is_duplicate
    if not is_duplicate:
        order.duplicate_of_order_id = None
    for it in order.items:
        it.is_duplicate = is_duplicate
        if not is_duplicate:
            it.duplicate_of_order_id = None
    await db.commit()
    return await get_order(order_id, db)


@router.get("/{order_id}/file", summary="Скачать/открыть исходный файл заявки")
async def download_original_file(order_id: UUID, db: AsyncSession = Depends(get_db)):
    order = await db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    att = await db.get(Attachment, order.attachment_id)
    if not att:
        raise HTTPException(status_code=404, detail="Файл вложения не найден")
    path = Path(att.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Файл отсутствует на диске")
    media_type = "application/pdf" if att.detected_format == "pdf" else "application/octet-stream"
    return FileResponse(
        path=path,
        media_type=media_type,
        filename=att.filename,
        content_disposition_type="inline" if att.detected_format == "pdf" else "attachment",
    )


@router.get("/{order_id}/export.xlsx", summary="Выгрузить одну заявку в эталонный .XLSX")
async def export_order_xlsx(
    order_id: UUID,
    include_guids: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> Response:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    data = export_order_to_xlsx_bytes(order, order.items, include_guids=include_guids)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="canonical_{order_id}.xlsx"'},
    )


@router.get("/{order_id}/export.csv", summary="Выгрузить одну заявку в эталонный .CSV")
async def export_order_csv(
    order_id: UUID,
    include_guids: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> Response:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    data = export_orders_to_canonical_csv_bytes([(order, order.items)], include_guids=include_guids)
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="canonical_{order_id}.csv"'},
    )


@router.get("/{order_id}/1c-payload", response_model=OneCOrderDTO, summary="Предпросмотр JSON для 1С (включая БСП и GUID)")
async def preview_1c_payload(order_id: UUID, db: AsyncSession = Depends(get_db)) -> OneCOrderDTO:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    return _to_onec_dto(order)
