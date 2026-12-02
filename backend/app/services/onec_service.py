from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.order import Order, OrderItem
from app.schemas.common import BSPAddressDTO
from app.schemas.orders import (
    OneCAckRequest,
    OneCAckResponse,
    OneCOrderDTO,
    OneCOrderItemDTO,
    OneCOrdersPageOut,
)
from app.services.address.bsp_builder import build_bsp_address
from app.services.address.enricher import resolve_stored_issues
from app.services.order_filters import (
    OrderFilterParams,
    filter_order_items,
    query_orders_with_filters,
)


def _to_onec_dto(order: Order, items_override: list[OrderItem] | None = None) -> OneCOrderDTO:
    details = dict(order.fias_details or {})
    raw_bsp = dict(order.bsp_address or {})
    if not raw_bsp.get("value"):
        raw_bsp = build_bsp_address(
            normalized_address=order.normalized_address or order.raw_address or "",
            postal_code=order.postal_code,
            oktmo=order.oktmo,
            okato=order.okato,
            fias_details=details,
        )

    origin_bsp = None
    if order.origin_bsp_address and order.origin_bsp_address.get("value"):
        origin_bsp = BSPAddressDTO.model_validate(order.origin_bsp_address)

    item_dtos: list[OneCOrderItemDTO] = []
    source_items = items_override if items_override is not None else order.items
    for it in source_items:
        it_dest_bsp = (
            BSPAddressDTO.model_validate(it.bsp_address)
            if it.bsp_address and it.bsp_address.get("value")
            else None
        )
        it_orig_bsp = (
            BSPAddressDTO.model_validate(it.origin_bsp_address)
            if it.origin_bsp_address and it.origin_bsp_address.get("value")
            else None
        )
        item_dtos.append(
            OneCOrderItemDTO(
                id=it.id,
                row_guid=it.id,
                line_no=it.line_no,
                customer_inn=it.customer_inn or order.counterparty_inn,
                row_num=it.row_num_raw or str(it.line_no),
                document_number=it.document_number or order.order_number,
                transport_type=it.transport_type,
                origin_raw_address=it.origin_raw_address or order.origin_raw_address,
                origin_normalized_address=it.origin_normalized_address or order.origin_normalized_address,
                origin_confidence=it.origin_confidence,
                origin_fias_id=it.origin_fias_id or order.origin_fias_id,
                origin_postal_code=it.origin_postal_code or order.origin_postal_code,
                origin_bsp_address=it_orig_bsp or origin_bsp,
                origin_issues=resolve_stored_issues(
                    raw_address=it.origin_raw_address or order.origin_raw_address,
                    normalized_address=it.origin_normalized_address or order.origin_normalized_address,
                    postal_code=it.origin_postal_code or order.origin_postal_code,
                    fias_id=it.origin_fias_id or order.origin_fias_id,
                    fias_details=it.origin_fias_details or {},
                ),
                departure_date=it.departure_date or order.order_date,
                consignee=it.consignee or order.counterparty_name,
                dest_raw_address=it.raw_address or order.raw_address,
                dest_normalized_address=it.normalized_address or order.normalized_address,
                dest_confidence=it.address_confidence,
                dest_fias_id=it.fias_id or order.fias_id,
                dest_postal_code=it.dest_postal_code or order.postal_code,
                dest_bsp_address=it_dest_bsp,
                dest_issues=resolve_stored_issues(
                    raw_address=it.raw_address or order.raw_address,
                    normalized_address=it.normalized_address or order.normalized_address,
                    postal_code=it.dest_postal_code or order.postal_code,
                    fias_id=it.fias_id or order.fias_id,
                    fias_details=it.dest_fias_details or details,
                ),
                arrival_date=it.arrival_date,
                pallets=float(it.pallets) if it.pallets is not None else None,
                weight_kg=float(it.weight_kg) if it.weight_kg is not None else None,
                volume_m3=float(it.volume_m3) if it.volume_m3 is not None else None,
                temperature_regime=it.temperature_regime,
                cost=float(it.cost) if it.cost is not None else (float(it.total) if it.total is not None else None),
                comment=it.comment or order.delivery_comment,
                article=it.article,
                name=it.name,
                unit=it.unit,
                quantity=float(it.quantity) if it.quantity is not None else None,
                price=float(it.price) if it.price is not None else None,
                total=float(it.total) if it.total is not None else None,
                is_duplicate=bool(it.is_duplicate),
                duplicate_of_order_id=it.duplicate_of_order_id,
                raw_address=it.raw_address,
                normalized_address=it.normalized_address,
                fias_id=it.fias_id,
                bsp_address=it_dest_bsp,
            )
        )

    order_origin_issues = resolve_stored_issues(
        raw_address=order.origin_raw_address,
        normalized_address=order.origin_normalized_address,
        postal_code=order.origin_postal_code,
        fias_id=order.origin_fias_id,
        fias_details=details,
        details_key="origin_validation_issues",
    ) if (order.origin_raw_address or order.origin_normalized_address) else []
    order_dest_issues = resolve_stored_issues(
        raw_address=order.raw_address,
        normalized_address=order.normalized_address,
        postal_code=order.postal_code,
        fias_id=order.fias_id,
        fias_details=details,
    ) if (order.raw_address or order.normalized_address) else ["Адрес разгрузки не заполнен"]

    return OneCOrderDTO(
        id=order.id,
        order_guid=order.id,
        sync_seq=order.sync_seq,
        status=order.status,
        order_number=order.order_number,
        order_date=order.order_date,
        created_at=order.created_at.strftime("%Y-%m-%dT%H:%M:%S"),
        sender_email=order.sender_email,
        subject=order.subject,
        counterparty_inn=order.counterparty_inn,
        counterparty_name=order.counterparty_name,
        delivery_comment=order.delivery_comment,
        origin_raw_address=order.origin_raw_address,
        origin_normalized_address=order.origin_normalized_address,
        origin_confidence=float(order.origin_confidence),
        origin_fias_id=order.origin_fias_id,
        origin_postal_code=order.origin_postal_code,
        origin_bsp_address=origin_bsp,
        raw_address=order.raw_address,
        normalized_address=order.normalized_address,
        address_confidence=float(order.address_confidence),
        address_source=order.address_source,
        fias_id=order.fias_id,
        gar_object_id=order.gar_object_id,
        postal_code=order.postal_code,
        oktmo=order.oktmo,
        okato=order.okato,
        region_fias_id=details.get("region_fias_id"),
        area_fias_id=details.get("area_fias_id"),
        city_fias_id=details.get("city_fias_id"),
        settlement_fias_id=details.get("settlement_fias_id"),
        street_fias_id=details.get("street_fias_id"),
        house_fias_id=details.get("house_fias_id"),
        origin_issues=order_origin_issues,
        dest_issues=order_dest_issues,
        bsp_address=BSPAddressDTO.model_validate(raw_bsp),
        items=item_dtos,
    )


async def fetch_orders_for_1c(
    db: AsyncSession,
    *,
    after_seq: int = 0,
    limit: int = 50,
    include_needs_review: bool = False,
    filters: OrderFilterParams | None = None,
) -> OneCOrdersPageOut:
    allowed_statuses = ["ready_for_1c", "error_1c"]
    if include_needs_review:
        allowed_statuses.append("needs_review")

    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.sync_seq > after_seq,
            Order.status.in_(allowed_statuses),
            Order.is_duplicate.is_(False),
            Order.onec_status != "imported",
        )
        .order_by(Order.sync_seq.asc())
    )
    rows = await query_orders_with_filters(
        db,
        stmt,
        filters or OrderFilterParams(),
        offset=0,
        limit=limit,
        fetch_one_extra=True,
    )
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    active_filters = filters or OrderFilterParams()
    dtos = [
        _to_onec_dto(
            o,
            items_override=[it for it in filter_order_items(o, active_filters) if not it.is_duplicate],
        )
        for o in page_rows
    ]
    next_seq = page_rows[-1].sync_seq if page_rows else after_seq
    return OneCOrdersPageOut(items=dtos, next_seq=next_seq, has_more=has_more)


async def acknowledge_1c_orders(
    db: AsyncSession, payload: OneCAckRequest
) -> OneCAckResponse:
    imported = 0
    errors = 0
    not_found: list[UUID] = []
    now = datetime.now(UTC)

    for item in payload.results:
        order = await db.get(Order, item.order_id)
        if not order:
            not_found.append(item.order_id)
            continue
        if item.status == "imported":
            order.onec_status = "imported"
            order.status = "synced_to_1c"
            order.onec_guid = item.external_1c_guid
            order.onec_number = item.external_1c_number
            order.onec_error = None
            order.onec_synced_at = now
            imported += 1
        else:
            order.onec_status = "error"
            order.status = "error_1c"
            order.onec_error = item.error_message or "Unknown 1C error"
            errors += 1

    await db.commit()
    return OneCAckResponse(
        processed=imported + errors,
        imported=imported,
        errors=errors,
        not_found=not_found,
    )
