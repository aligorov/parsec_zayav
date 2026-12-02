from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderItem
from app.services.order_filters import parse_ru_date

_DOC_PREFIX_RE = re.compile(r"^(?:№|n[oо]\.?|#)\s*", re.IGNORECASE)
_QUOTE_RE = re.compile(r"[«»\"'`„“”]+")


def normalize_doc_number(raw: str | None) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = _DOC_PREFIX_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def normalize_consignee(raw: str | None) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = _QUOTE_RE.sub("", s).replace("ё", "е").replace("Ё", "Е")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def normalize_departure_date(raw: str | None) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    dt = parse_ru_date(s)
    if dt is not None:
        return dt.isoformat()
    return re.sub(r"\s+", " ", s).lower()


def compute_duplicate_key(
    *,
    inn: str | None,
    document_number: str | None,
    departure_date: str | None,
    consignee: str | None,
) -> str | None:
    """Формирует нормализованный ключ дубля: ИНН + номер документа + дата отправления + грузополучатель."""
    n_inn = re.sub(r"\D", "", inn or "")
    n_doc = normalize_doc_number(document_number)
    n_date = normalize_departure_date(departure_date)
    n_cons = normalize_consignee(consignee)
    if not (n_inn and n_doc and n_date and n_cons):
        return None
    return f"{n_inn}|{n_doc}|{n_date}|{n_cons}"[:512]


def _resolve_order_and_item_keys(
    *,
    order_inn: str | None,
    order_number: str | None,
    order_date: str | None,
    order_consignee: str | None,
    items: list[tuple[Any, str | None, str | None, str | None, str | None]],
) -> tuple[str | None, list[tuple[Any, str | None]]]:
    first_item_inn = next((x[1] for x in items if x[1]), None)
    first_item_doc = next((x[2] for x in items if x[2]), None)
    first_item_date = next((x[3] for x in items if x[3]), None)
    first_item_cons = next((x[4] for x in items if x[4]), None)

    eff_order_inn = order_inn or first_item_inn
    eff_order_doc = order_number or first_item_doc
    eff_order_date = order_date or first_item_date
    eff_order_cons = order_consignee or first_item_cons

    order_key = compute_duplicate_key(
        inn=eff_order_inn,
        document_number=eff_order_doc,
        departure_date=eff_order_date,
        consignee=eff_order_cons,
    )
    resolved_items: list[tuple[Any, str | None]] = []
    for ref, i_inn, i_doc, i_date, i_cons in items:
        item_key = compute_duplicate_key(
            inn=i_inn or eff_order_inn,
            document_number=i_doc or eff_order_doc,
            departure_date=i_date or eff_order_date,
            consignee=i_cons or eff_order_cons,
        )
        resolved_items.append((ref, item_key))
    return order_key, resolved_items


async def apply_duplicate_check(
    db: AsyncSession,
    order: Order,
    items: list[OrderItem],
) -> tuple[bool, UUID | None, list[str]]:
    """Проверяет дубли по (ИНН + № документа + дата отправления + грузополучатель) среди более ранних заявок."""
    order_key, item_keys = _resolve_order_and_item_keys(
        order_inn=order.counterparty_inn,
        order_number=order.order_number,
        order_date=order.order_date,
        order_consignee=order.counterparty_name,
        items=[(it, it.customer_inn, it.document_number, it.departure_date, it.consignee) for it in items],
    )
    order.duplicate_key = order_key or next((k for _, k in item_keys if k), None)
    for it, ikey in item_keys:
        it.duplicate_key = ikey
        it.is_duplicate = False
        it.duplicate_of_order_id = None

    if order.status == "rejected":
        order.is_duplicate = False
        order.duplicate_of_order_id = None
        return False, None, []

    all_keys = {k for k in [order_key, *(k for _, k in item_keys)] if k}
    if not all_keys:
        order.is_duplicate = False
        order.duplicate_of_order_id = None
        return False, None, []

    earlier_clauses = [
        Order.id != order.id,
        Order.status != "rejected",
        Order.is_duplicate.is_(False),
    ]
    if order.created_at is not None:
        earlier_clauses.append(
            or_(
                Order.created_at < order.created_at,
                sa.and_(Order.created_at == order.created_at, Order.sync_seq < order.sync_seq),
            )
        )

    matched_orders: dict[str, tuple[UUID, int]] = {}
    order_hits = (
        await db.execute(
            select(Order.duplicate_key, Order.id, Order.sync_seq)
            .where(*earlier_clauses, Order.duplicate_key.in_(all_keys))
            .order_by(Order.created_at.asc(), Order.sync_seq.asc())
        )
    ).all()
    for dkey, oid, oseq in order_hits:
        if dkey and dkey not in matched_orders:
            matched_orders[dkey] = (oid, int(oseq or 0))

    item_hits = (
        await db.execute(
            select(OrderItem.duplicate_key, Order.id, Order.sync_seq)
            .join(Order, OrderItem.order_id == Order.id)
            .where(*earlier_clauses, OrderItem.duplicate_key.in_(all_keys))
            .order_by(Order.created_at.asc(), Order.sync_seq.asc())
        )
    ).all()
    for dkey, oid, oseq in item_hits:
        if dkey and dkey not in matched_orders:
            matched_orders[dkey] = (oid, int(oseq or 0))

    dup_items = 0
    primary_match: tuple[UUID, int] | None = None
    for it, ikey in item_keys:
        if ikey and ikey in matched_orders:
            it.is_duplicate = True
            it.duplicate_of_order_id = matched_orders[ikey][0]
            dup_items += 1
            if primary_match is None:
                primary_match = matched_orders[ikey]

    if primary_match is None and order_key and order_key in matched_orders:
        primary_match = matched_orders[order_key]

    order_is_dup = False
    if items:
        order_is_dup = dup_items > 0 and dup_items == len(items)
    elif order_key and order_key in matched_orders:
        order_is_dup = True

    warnings: list[str] = []
    if order_is_dup and primary_match is not None:
        order.is_duplicate = True
        order.duplicate_of_order_id = primary_match[0]
        warnings.append(
            f"Дубль заявки (совпадает ИНН, номер документа, дата отправления и грузополучатель с заявкой #{primary_match[1]}) — в 1С не передаётся"
        )
    elif dup_items > 0 and primary_match is not None:
        order.is_duplicate = False
        order.duplicate_of_order_id = primary_match[0]
        warnings.append(
            f"Обнаружены дубликаты строк по ИНН+документу+дате+грузополучателю ({dup_items} из {len(items)}) — дублирующие строки не передаются в 1С"
        )
    else:
        order.is_duplicate = False
        order.duplicate_of_order_id = None

    return order.is_duplicate, order.duplicate_of_order_id, warnings


def backfill_duplicates_sync(bind: sa.engine.Connection) -> int:
    """Размечает duplicate_key / is_duplicate / duplicate_of_order_id по всей БД в хронологическом порядке."""
    order_rows = bind.execute(
        sa.text(
            """
            SELECT id, sync_seq, status, counterparty_inn, order_number, order_date, counterparty_name
            FROM orders
            ORDER BY created_at ASC, sync_seq ASC, id ASC
            """
        )
    ).fetchall()
    item_rows = bind.execute(
        sa.text(
            """
            SELECT id, order_id, customer_inn, document_number, departure_date, consignee
            FROM order_items
            ORDER BY line_no ASC
            """
        )
    ).fetchall()

    items_by_order: dict[Any, list[tuple[Any, str | None, str | None, str | None, str | None]]] = {}
    for it_id, o_id, i_inn, i_doc, i_date, i_cons in item_rows:
        items_by_order.setdefault(o_id, []).append((it_id, i_inn, i_doc, i_date, i_cons))

    seen_originals: dict[str, tuple[Any, int]] = {}
    marked_orders = 0

    for o_id, sync_seq, status, o_inn, o_doc, o_date, o_cons in order_rows:
        o_items = items_by_order.get(o_id, [])
        order_key, resolved_items = _resolve_order_and_item_keys(
            order_inn=o_inn,
            order_number=o_doc,
            order_date=o_date,
            order_consignee=o_cons,
            items=o_items,
        )
        eff_order_key = order_key or next((k for _, k in resolved_items if k), None)

        dup_items = 0
        primary_orig: Any = None
        for it_id, ikey in resolved_items:
            is_it_dup = bool(status != "rejected" and ikey and ikey in seen_originals)
            orig_id = seen_originals[ikey][0] if is_it_dup and ikey else None
            if is_it_dup:
                dup_items += 1
                if primary_orig is None:
                    primary_orig = orig_id
            bind.execute(
                sa.text(
                    """
                    UPDATE order_items
                    SET duplicate_key = :dkey,
                        is_duplicate = :is_dup,
                        duplicate_of_order_id = :orig_id
                    WHERE id = :it_id
                    """
                ),
                {
                    "dkey": ikey,
                    "is_dup": is_it_dup,
                    "orig_id": orig_id,
                    "it_id": it_id,
                },
            )

        if primary_orig is None and status != "rejected" and order_key and order_key in seen_originals:
            primary_orig = seen_originals[order_key][0]

        order_is_dup = False
        if status != "rejected":
            if resolved_items:
                order_is_dup = dup_items > 0 and dup_items == len(resolved_items)
            elif order_key and order_key in seen_originals:
                order_is_dup = True

        bind.execute(
            sa.text(
                """
                UPDATE orders
                SET duplicate_key = :dkey,
                    is_duplicate = :is_dup,
                    duplicate_of_order_id = :orig_id
                WHERE id = :o_id
                """
            ),
            {
                "dkey": eff_order_key,
                "is_dup": order_is_dup,
                "orig_id": primary_orig if (order_is_dup or dup_items > 0) else None,
                "o_id": o_id,
            },
        )
        if order_is_dup:
            marked_orders += 1

        if status != "rejected" and not order_is_dup:
            if order_key and order_key not in seen_originals:
                seen_originals[order_key] = (o_id, int(sync_seq or 0))
            for _it_id, ikey in resolved_items:
                if ikey and ikey not in seen_originals:
                    seen_originals[ikey] = (o_id, int(sync_seq or 0))

    return marked_orders
