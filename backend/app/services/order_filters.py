from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderItem

DATE_DDMMYYYY_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")
DATE_ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")


@dataclass
class OrderFilterParams:
    q: str | None = None
    order_guid: UUID | None = None
    row_guid: UUID | None = None
    inn: str | None = None
    departure_date: str | None = None
    departure_date_from: str | None = None
    departure_date_to: str | None = None
    address: str | None = None
    origin_address: str | None = None
    dest_address: str | None = None


def parse_ru_date(raw: str | None) -> date | None:
    s = (raw or "").strip()
    if not s:
        return None
    m_iso = DATE_ISO_RE.search(s)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass
    m_ru = DATE_DDMMYYYY_RE.search(s)
    if m_ru:
        day, month, yr = int(m_ru.group(1)), int(m_ru.group(2)), int(m_ru.group(3))
        if yr < 100:
            yr += 2000
        try:
            return date(yr, month, day)
        except ValueError:
            pass
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _date_search_variants(raw: str) -> list[str]:
    clean = raw.strip()
    variants = [clean] if clean else []
    parsed = parse_ru_date(clean)
    if parsed:
        for v in (
            parsed.strftime("%d.%m.%Y"),
            parsed.strftime("%Y-%m-%d"),
            parsed.strftime("%d.%m.%y"),
            parsed.strftime("%d/%m/%Y"),
        ):
            if v not in variants:
                variants.append(v)
    return variants


def _address_like_clauses(term: str, *, side: str = "any") -> list[Any]:
    pat = f"%{term.strip()}%"
    clauses: list[Any] = []
    if side in ("any", "origin"):
        clauses.extend(
            [
                Order.origin_raw_address.ilike(pat),
                Order.origin_normalized_address.ilike(pat),
                Order.items.any(OrderItem.origin_raw_address.ilike(pat)),
                Order.items.any(OrderItem.origin_normalized_address.ilike(pat)),
            ]
        )
    if side in ("any", "dest"):
        clauses.extend(
            [
                Order.raw_address.ilike(pat),
                Order.normalized_address.ilike(pat),
                Order.items.any(OrderItem.raw_address.ilike(pat)),
                Order.items.any(OrderItem.normalized_address.ilike(pat)),
            ]
        )
    return clauses


def apply_sql_order_filters(stmt: Select[tuple[Order]], filters: OrderFilterParams) -> Select[tuple[Order]]:
    if filters.order_guid is not None:
        stmt = stmt.where(Order.id == filters.order_guid)

    if filters.row_guid is not None:
        stmt = stmt.where(Order.items.any(OrderItem.id == filters.row_guid))

    if filters.q and filters.q.strip():
        pat = f"%{filters.q.strip()}%"
        stmt = stmt.where(
            or_(
                Order.order_number.ilike(pat),
                Order.counterparty_name.ilike(pat),
                Order.counterparty_inn.ilike(pat),
                Order.origin_raw_address.ilike(pat),
                Order.origin_normalized_address.ilike(pat),
                Order.raw_address.ilike(pat),
                Order.normalized_address.ilike(pat),
                Order.sender_email.ilike(pat),
                Order.subject.ilike(pat),
                Order.items.any(OrderItem.customer_inn.ilike(pat)),
                Order.items.any(OrderItem.document_number.ilike(pat)),
                Order.items.any(OrderItem.consignee.ilike(pat)),
                Order.items.any(OrderItem.origin_normalized_address.ilike(pat)),
                Order.items.any(OrderItem.normalized_address.ilike(pat)),
            )
        )

    if filters.inn and filters.inn.strip():
        digits = re.sub(r"\s+", "", filters.inn.strip())
        pat = f"%{digits}%"
        stmt = stmt.where(
            or_(
                Order.counterparty_inn.ilike(pat),
                Order.items.any(OrderItem.customer_inn.ilike(pat)),
            )
        )

    if filters.address and filters.address.strip():
        stmt = stmt.where(or_(*_address_like_clauses(filters.address, side="any")))

    if filters.origin_address and filters.origin_address.strip():
        stmt = stmt.where(or_(*_address_like_clauses(filters.origin_address, side="origin")))

    if filters.dest_address and filters.dest_address.strip():
        stmt = stmt.where(or_(*_address_like_clauses(filters.dest_address, side="dest")))

    if filters.departure_date and filters.departure_date.strip():
        variants = _date_search_variants(filters.departure_date)
        date_clauses = []
        for v in variants:
            pat = f"%{v}%"
            date_clauses.append(Order.order_date.ilike(pat))
            date_clauses.append(Order.items.any(OrderItem.departure_date.ilike(pat)))
        stmt = stmt.where(or_(*date_clauses))

    return stmt


def order_matches_date_range(
    order: Order,
    dt_from: date | None,
    dt_to: date | None,
) -> bool:
    if dt_from is None and dt_to is None:
        return True
    candidate_dates: list[date] = []
    for it in order.items or []:
        parsed_it = parse_ru_date(it.departure_date)
        if parsed_it:
            candidate_dates.append(parsed_it)
    parsed_hdr = parse_ru_date(order.order_date)
    if parsed_hdr:
        candidate_dates.append(parsed_hdr)

    if not candidate_dates:
        return False
    for d in candidate_dates:
        if dt_from and d < dt_from:
            continue
        if dt_to and d > dt_to:
            continue
        return True
    return False


async def query_orders_with_filters(
    db: AsyncSession,
    base_stmt: Select[tuple[Order]],
    filters: OrderFilterParams,
    *,
    offset: int = 0,
    limit: int = 50,
    fetch_one_extra: bool = False,
) -> list[Order]:
    """Выполняет фильтрацию по SQL + точному диапазону дат отгрузки (поддержка DD.MM.YYYY и YYYY-MM-DD)."""
    filtered_stmt = apply_sql_order_filters(base_stmt, filters)
    dt_from = parse_ru_date(filters.departure_date_from)
    dt_to = parse_ru_date(filters.departure_date_to)

    if dt_from is None and dt_to is None:
        final_limit = limit + 1 if fetch_one_extra else limit
        stmt = filtered_stmt.offset(offset).limit(final_limit)
        return list((await db.execute(stmt)).scalars().all())

    # При фильтре по диапазону дат читаем пакетами из БД, сохраняя точный порядок, offset и limit
    target_need = offset + limit + (1 if fetch_one_extra else 0)
    matched: list[Order] = []
    db_offset = 0
    chunk_size = max(100, min(500, target_need * 2))
    while len(matched) < target_need:
        batch = list((await db.execute(filtered_stmt.offset(db_offset).limit(chunk_size))).scalars().all())
        if not batch:
            break
        for o in batch:
            if order_matches_date_range(o, dt_from, dt_to):
                matched.append(o)
                if len(matched) >= target_need:
                    break
        if len(batch) < chunk_size:
            break
        db_offset += chunk_size

    return matched[offset : offset + limit + (1 if fetch_one_extra else 0)]
