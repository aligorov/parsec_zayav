from __future__ import annotations

import csv
import io
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mail import Attachment, EmailMessage
from app.models.order import Order, OrderItem
from app.models.profile import ParsingProfile
from app.schemas.orders import OrderReviewUpdate
from app.services.address.bsp_builder import build_bsp_address
from app.services.address.engine import AddressResolution, resolve_address, upsert_address_cache
from app.services.address.enricher import validate_address_completeness
from app.services.address.preprocessor import preprocess_address
from app.services.dedup_service import apply_duplicate_check
from app.services.order_filters import parse_ru_date
from app.services.parsers.email_body_parser import parse_email_body
from app.services.parsers.normalizer import (
    CANONICAL_HEADERS_ROW1,
    CANONICAL_HEADERS_ROW2,
    ExtractedOrderPayload,
    build_order_payload,
    parse_document_file,
    sanitize_spreadsheet_cell,
)
from app.services.parsers.temperature import normalize_temperature_regime
from app.services.retention_service import cleanup_expired_orders
from app.services.settings_service import get_setting_group


async def next_sync_seq(db: AsyncSession) -> int:
    if db.bind and db.bind.dialect.name == "postgresql":
        res = await db.execute(text("SELECT nextval('orders_sync_seq_seq')"))
        return int(res.scalar_one())
    res = await db.execute(text("SELECT COALESCE(MAX(sync_seq), 0) + 1 FROM orders"))
    return int(res.scalar_one())


_PUBLIC_EMAIL_DOMAINS = {
    "mail.ru",
    "bk.ru",
    "list.ru",
    "inbox.ru",
    "internet.ru",
    "yandex.ru",
    "ya.ru",
    "gmail.com",
    "rambler.ru",
    "outlook.com",
    "hotmail.com",
    "icloud.com",
    "grando.pro",
    "grando-logistik.ru",
}


async def _lookup_sender_defaults(
    db: AsyncSession, sender_email: str | None
) -> tuple[str | None, str | None]:
    """Ищет ИНН и адрес склада погрузки из предыдущих подтверждённых/готовых заявок того же отправителя."""
    if not sender_email or "@" not in sender_email:
        return None, None
    sender_low = sender_email.lower().strip()
    domain = sender_low.split("@")[-1]

    # 1. Сначала ищем по точному email отправителя
    exact_rows = (
        await db.execute(
            select(Order.counterparty_inn, Order.origin_raw_address)
            .where(
                Order.sender_email == sender_low,
                Order.status.in_(("ready_for_1c", "synced_to_1c")),
                Order.is_duplicate.is_(False),
            )
            .order_by(Order.sync_seq.desc())
            .limit(10)
        )
    ).all()

    default_inn = next((r[0] for r in exact_rows if r[0]), None)
    default_origin = next((r[1] for r in exact_rows if r[1]), None)

    # 2. Если не нашли и домен корпоративный (не публичный и не внутренний) — ищем по домену
    if (not default_inn or not default_origin) and domain and domain not in _PUBLIC_EMAIL_DOMAINS:
        dom_rows = (
            await db.execute(
                select(Order.counterparty_inn, Order.origin_raw_address)
                .where(
                    Order.sender_email.ilike(f"%@{domain}"),
                    Order.status.in_(("ready_for_1c", "synced_to_1c")),
                    Order.is_duplicate.is_(False),
                )
                .order_by(Order.sync_seq.desc())
                .limit(10)
            )
        ).all()
        if not default_inn:
            default_inn = next((r[0] for r in dom_rows if r[0]), None)
        if not default_origin:
            default_origin = next((r[1] for r in dom_rows if r[1]), None)

    return default_inn, default_origin


async def _find_matching_profile(
    db: AsyncSession, header_hash: str, sender_email: str | None
) -> ParsingProfile | None:
    if not header_hash:
        return None
    domain = sender_email.split("@")[-1].lower() if sender_email and "@" in sender_email else None
    if domain:
        res = await db.execute(
            select(ParsingProfile)
            .where(
                ParsingProfile.header_hash == header_hash,
                ParsingProfile.sender_domain == domain,
                ParsingProfile.is_active.is_(True),
            )
            .limit(1)
        )
        prof = res.scalar_one_or_none()
        if prof:
            return prof

    res = await db.execute(
        select(ParsingProfile)
        .where(
            ParsingProfile.header_hash == header_hash,
            ParsingProfile.sender_domain.is_(None),
            ParsingProfile.is_active.is_(True),
        )
        .limit(1)
    )
    return res.scalar_one_or_none()


def _clip_str(val: str | None, max_len: int) -> str | None:
    if val is None:
        return None
    cleaned = str(val).replace("\x00", "")
    if not cleaned:
        return None
    return cleaned[:max_len]


def _clamp_numeric(
    val: Decimal | float | int | None,
    precision: int,
    scale: int,
    field_label: str,
    warnings: list[str],
) -> Decimal | None:
    if val is None:
        return None
    try:
        dec = val if isinstance(val, Decimal) else Decimal(str(val))
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    quant = Decimal(10) ** -scale
    try:
        q = dec.quantize(quant, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        warnings.append(f"Числовое поле «{field_label}» ({val}) некорректно и было очищено")
        return None
    max_abs = (Decimal(10) ** (precision - scale)) - quant
    if abs(q) > max_abs:
        warnings.append(
            f"Числовое поле «{field_label}» ({dec}) превысило предел БД и было очищено (исходное значение сохранено в raw_row)"
        )
        return None
    return q


async def process_attachment_to_order(
    db: AsyncSession,
    attachment_id: uuid.UUID,
    existing_order_id: uuid.UUID | None = None,
) -> Order:
    attachment = await db.get(Attachment, attachment_id)
    if not attachment:
        raise ValueError(f"Attachment {attachment_id} not found")

    email: EmailMessage | None = None
    if attachment.email_id:
        email = await db.get(EmailMessage, attachment.email_id)

    ocr_cfg = await get_setting_group(db, "ocr")
    ocr_engine = str(ocr_cfg.get("engine", "auto"))
    ocr_dpi = int(ocr_cfg.get("dpi", 200))
    min_chars = int(ocr_cfg.get("min_text_chars_per_page", 30))

    file_path = Path(attachment.storage_path)
    if attachment.detected_format == "email_body" and email:
        doc = parse_email_body(email.body_html, email.body_text)
    else:
        doc = parse_document_file(
            file_path,
            filename=attachment.filename,
            ocr_engine=ocr_engine,
            ocr_dpi=ocr_dpi,
            min_text_chars_per_page=min_chars,
        )
        if attachment.detected_format != doc.detected_format:
            attachment.detected_format = doc.detected_format

    initial_payload: ExtractedOrderPayload = build_order_payload(
        doc,
        email_subject=email.subject if email else None,
        email_body_text=email.body_text if email else None,
        filename=attachment.filename,
    )
    sender_email = email.sender_email if email else None
    profile = await _find_matching_profile(db, initial_payload.header_hash, sender_email)
    if profile and not initial_payload.non_order_reason:
        payload = build_order_payload(
            doc,
            saved_column_map=profile.column_map,
            email_subject=email.subject if email else None,
            email_body_text=email.body_text if email else None,
            filename=attachment.filename,
        )
    else:
        payload = initial_payload

    non_order_rejected = bool(payload.non_order_reason)

    # Автодополнение ИНН и адреса погрузки по истории подтверждённых заявок того же отправителя
    sender_autofill_warnings: list[str] = []
    if not non_order_rejected and sender_email and payload.items:
        need_inn = not payload.counterparty_inn or any(not it.customer_inn for it in payload.items)
        need_origin = not payload.origin_raw_address or any(not it.origin_raw_address for it in payload.items)
        if need_inn or need_origin:
            def_inn, def_origin = await _lookup_sender_defaults(db, sender_email)
            if def_inn and need_inn:
                if not payload.counterparty_inn:
                    payload.counterparty_inn = def_inn
                for it in payload.items:
                    if not it.customer_inn:
                        it.customer_inn = def_inn
                sender_autofill_warnings.append(
                    f"ИНН заказчика ({def_inn}) подставлен по профилю отправителя"
                )
            if def_origin and need_origin:
                if not payload.origin_raw_address:
                    payload.origin_raw_address = def_origin
                for it in payload.items:
                    if not it.origin_raw_address:
                        it.origin_raw_address = def_origin
                sender_autofill_warnings.append(
                    "Адрес погрузки подставлен по профилю отправителя"
                )

    min_order_date_raw = str(ocr_cfg.get("min_order_date", "01.12.2026") or "").strip()
    cutoff_date = parse_ru_date(min_order_date_raw)
    date_warnings: list[str] = []
    date_rejected_all = False
    if cutoff_date is not None and not non_order_rejected:
        cutoff_label = cutoff_date.strftime("%d.%m.%Y")
        orig_items_count = len(payload.items)
        if orig_items_count > 0:
            kept_items = []
            for it in payload.items:
                eff_dt = parse_ru_date(it.departure_date) or parse_ru_date(payload.order_date)
                if eff_dt is None or eff_dt >= cutoff_date:
                    it.line_no = len(kept_items) + 1
                    kept_items.append(it)
            skipped_old = orig_items_count - len(kept_items)
            if not kept_items:
                date_rejected_all = True
                date_warnings.append(
                    f"Заявка отклонена: дата отправления всех строк раньше {cutoff_label}"
                )
            elif skipped_old > 0:
                payload.items = kept_items
                kept_origins = [it.origin_raw_address for it in kept_items if it.origin_raw_address]
                kept_dests = [it.raw_address for it in kept_items if it.raw_address]
                if kept_origins:
                    payload.origin_raw_address = kept_origins[0]
                if kept_dests:
                    payload.raw_address = kept_dests[0]
                date_warnings.append(
                    f"Пропущено строк с датой отправления ранее {cutoff_label}: {skipped_old}"
                )
        else:
            doc_dt = parse_ru_date(payload.order_date)
            if doc_dt is not None and doc_dt < cutoff_date:
                date_rejected_all = True
                date_warnings.append(
                    f"Заявка отклонена: дата документа ({payload.order_date}) раньше {cutoff_label}"
                )

    # Дедупликация разрешения адресов внутри одного документа (отправления и разгрузки)
    context_hints = {
        "filename": attachment.filename,
        "subject": email.subject if email else None,
        "sender_email": sender_email,
    }
    memo: dict[str, AddressResolution] = {}

    async def _resolve_memo(raw: str | None) -> AddressResolution | None:
        if not raw or not raw.strip():
            return None
        key = raw.strip()
        if key not in memo:
            memo[key] = await resolve_address(db, key, context_hints=context_hints)
        return memo[key]

    resolved_items: list[OrderItem] = []
    any_item_needs_review = False
    overflow_warnings: list[str] = []

    if date_rejected_all or non_order_rejected:
        doc_origin_res = None
        doc_dest_res = None
    else:
        doc_origin_res = await _resolve_memo(payload.origin_raw_address)
        doc_dest_res = await _resolve_memo(payload.raw_address)

        for item in payload.items:
            orig_r = await _resolve_memo(item.origin_raw_address)
            dest_r = await _resolve_memo(item.raw_address)

            if orig_r and orig_r.needs_review:
                any_item_needs_review = True
            if dest_r and dest_r.needs_review:
                any_item_needs_review = True
            if not orig_r and not dest_r:
                any_item_needs_review = True

            comment_parts = [p for p in (item.comment, orig_r.extracted_comment if orig_r else None, dest_r.extracted_comment if dest_r else None) if p]
            merged_item_comment = "; ".join(dict.fromkeys(comment_parts)) or None
            safe_raw_row = (
                {
                    str(k).replace("\x00", ""): (v.replace("\x00", "") if isinstance(v, str) else v)
                    for k, v in (item.raw_row or {}).items()
                }
                if item.raw_row
                else {}
            )

            resolved_items.append(
                OrderItem(
                    line_no=item.line_no,
                    customer_inn=_clip_str(item.customer_inn, 16),
                    row_num_raw=_clip_str(item.row_num_raw, 32),
                    document_number=_clip_str(item.document_number, 128),
                    transport_type=_clip_str(item.transport_type, 128),
                    origin_raw_address=item.origin_raw_address.replace("\x00", "") if item.origin_raw_address else None,
                    origin_normalized_address=orig_r.normalized_address if orig_r else None,
                    origin_confidence=orig_r.confidence if orig_r else None,
                    origin_source=_clip_str(orig_r.source, 32) if orig_r else None,
                    origin_fias_id=_clip_str(orig_r.fias_id, 36) if orig_r else None,
                    origin_postal_code=_clip_str(orig_r.postal_code, 10) if orig_r else None,
                    origin_fias_details=orig_r.fias_details if orig_r else {},
                    origin_bsp_address=orig_r.bsp_address if orig_r else {},
                    departure_date=_clip_str(item.departure_date, 64),
                    consignee=_clip_str(item.consignee, 512),
                    raw_address=item.raw_address.replace("\x00", "") if item.raw_address else None,
                    normalized_address=dest_r.normalized_address if dest_r else None,
                    address_confidence=dest_r.confidence if dest_r else None,
                    dest_source=_clip_str(dest_r.source, 32) if dest_r else None,
                    fias_id=_clip_str(dest_r.fias_id, 36) if dest_r else None,
                    dest_postal_code=_clip_str(dest_r.postal_code, 10) if dest_r else None,
                    dest_fias_details=dest_r.fias_details if dest_r else {},
                    bsp_address=dest_r.bsp_address if dest_r else {},
                    arrival_date=_clip_str(item.arrival_date, 64),
                    pallets=_clamp_numeric(item.pallets, 12, 2, "Паллеты", overflow_warnings),
                    weight_kg=_clamp_numeric(item.weight_kg, 14, 3, "Вес (кг)", overflow_warnings),
                    volume_m3=_clamp_numeric(item.volume_m3, 14, 4, "Объём (м³)", overflow_warnings),
                    temperature_regime=_clip_str(item.temperature_regime, 64),
                    cost=_clamp_numeric(item.cost, 14, 2, "Стоимость", overflow_warnings),
                    comment=merged_item_comment.replace("\x00", "") if merged_item_comment else None,
                    article=_clip_str(item.article, 128),
                    name=(item.name or "").replace("\x00", ""),
                    unit=_clip_str(item.unit, 32),
                    quantity=_clamp_numeric(item.quantity, 14, 4, "Количество", overflow_warnings),
                    price=_clamp_numeric(item.price, 14, 2, "Цена", overflow_warnings),
                    total=_clamp_numeric(item.total, 14, 2, "Сумма", overflow_warnings),
                    raw_row=safe_raw_row,
                )
            )

    addr_cfg = await get_setting_group(db, "address")
    auto_send_to_1c = bool(addr_cfg.get("auto_send_to_1c", False))
    gate_warnings: list[str] = []

    if date_rejected_all or non_order_rejected:
        order_status = "rejected"
    else:
        # Если шапочные адреса пусты, но в строках они есть — подтягиваем первый адрес в карточку документа
        if not doc_origin_res:
            first_orig_raw = next((oi.origin_raw_address for oi in resolved_items if oi.origin_raw_address), None)
            if first_orig_raw:
                doc_origin_res = await _resolve_memo(first_orig_raw)
                payload.origin_raw_address = first_orig_raw
        if not doc_dest_res:
            first_dest_raw = next((oi.raw_address for oi in resolved_items if oi.raw_address), None)
            if first_dest_raw:
                doc_dest_res = await _resolve_memo(first_dest_raw)
                payload.raw_address = first_dest_raw

        has_any_address = bool(
            doc_origin_res
            or doc_dest_res
            or any(oi.raw_address or oi.origin_raw_address for oi in resolved_items)
        )
        doc_origin_needs_review = bool(doc_origin_res and doc_origin_res.needs_review)
        doc_dest_needs_review = bool(doc_dest_res and doc_dest_res.needs_review) or (not doc_dest_res and not doc_origin_res)
        needs_review = doc_origin_needs_review or doc_dest_needs_review or any_item_needs_review or len(resolved_items) == 0
        if auto_send_to_1c and len(resolved_items) > 0:
            if has_any_address:
                needs_review = False
            else:
                needs_review = True
                gate_warnings.append(
                    "Автовыгрузка в 1С заблокирована: не распознан ни один адрес погрузки/разгрузки"
                )
        order_status = "needs_review" if needs_review else "ready_for_1c"

    order: Order | None = None
    if existing_order_id:
        order = await db.get(Order, existing_order_id)
    else:
        existing_q = await db.execute(
            select(Order).where(Order.attachment_id == attachment.id).limit(1)
        )
        order = existing_q.scalar_one_or_none()

    if order is None:
        order = Order(
            attachment_id=attachment.id,
            sync_seq=await next_sync_seq(db),
        )
        db.add(order)
        await db.flush()
    else:
        await db.execute(delete(OrderItem).where(OrderItem.order_id == order.id))
        if order_status == "ready_for_1c":
            order.sync_seq = await next_sync_seq(db)

    merged_doc_comments = "; ".join(
        p
        for p in (
            payload.delivery_comment,
            doc_origin_res.extracted_comment if doc_origin_res else None,
            doc_dest_res.extracted_comment if doc_dest_res else None,
        )
        if p
    ) or None

    order.profile_id = profile.id if profile else None
    order.status = order_status
    if order.onec_status != "imported":
        order.onec_status = "pending"
    order.order_number = _clip_str(payload.order_number, 128)
    order.order_date = _clip_str(payload.order_date, 64)
    order.sender_email = _clip_str(sender_email, 320)
    order.subject = (email.subject if email else attachment.filename) or None
    order.counterparty_inn = _clip_str(payload.counterparty_inn, 16)
    order.counterparty_name = _clip_str(payload.counterparty_name, 512)
    order.delivery_comment = merged_doc_comments

    order.origin_raw_address = doc_origin_res.raw_address if doc_origin_res else None
    order.origin_normalized_address = doc_origin_res.normalized_address if doc_origin_res else None
    order.origin_confidence = doc_origin_res.confidence if doc_origin_res else 0.0
    order.origin_source = _clip_str(doc_origin_res.source, 32) if doc_origin_res else "none"
    order.origin_fias_id = _clip_str(doc_origin_res.fias_id, 36) if doc_origin_res else None
    order.origin_postal_code = _clip_str(doc_origin_res.postal_code, 10) if doc_origin_res else None
    order.origin_bsp_address = doc_origin_res.bsp_address if doc_origin_res else {}

    order.raw_address = doc_dest_res.raw_address if doc_dest_res else None
    order.cleaned_address = doc_dest_res.cleaned_address if doc_dest_res else None
    order.normalized_address = doc_dest_res.normalized_address if doc_dest_res else None
    order.address_confidence = doc_dest_res.confidence if doc_dest_res else 0.0
    order.address_source = _clip_str(doc_dest_res.source, 32) if doc_dest_res else "none"
    order.fias_id = _clip_str(doc_dest_res.fias_id, 36) if doc_dest_res else None
    order.gar_object_id = doc_dest_res.gar_object_id if doc_dest_res else None
    order.postal_code = _clip_str(doc_dest_res.postal_code, 10) if doc_dest_res else None
    order.oktmo = _clip_str(doc_dest_res.oktmo, 16) if doc_dest_res else None
    order.okato = _clip_str(doc_dest_res.okato, 16) if doc_dest_res else None
    dest_details_saved = dict(doc_dest_res.fias_details) if doc_dest_res else {}
    dest_details_saved["origin_validation_issues"] = doc_origin_res.issues if doc_origin_res else []
    order.fias_details = dest_details_saved
    order.bsp_address = doc_dest_res.bsp_address if doc_dest_res else {}

    all_warnings = list(payload.warnings)
    for w in (*sender_autofill_warnings, *date_warnings, *overflow_warnings, *gate_warnings):
        if w not in all_warnings:
            all_warnings.append(w)
    for label, res_obj in (("Отправление", doc_origin_res), ("Разгрузка", doc_dest_res)):
        if res_obj and res_obj.issues:
            summary = f"{label}: " + "; ".join(res_obj.issues[:3])
            if summary not in all_warnings:
                all_warnings.append(summary)

    for oi in resolved_items:
        oi.order_id = order.id
        db.add(oi)

    _is_dup, _orig_id, dup_warnings = await apply_duplicate_check(db, order, resolved_items)
    for dw in dup_warnings:
        if dw not in all_warnings:
            all_warnings.append(dw)

    order.preview_data = payload.preview_data
    order.parse_warnings = all_warnings

    await db.commit()
    await db.refresh(order)
    # Автоудаление устаревших заявок по мере появления новых
    try:
        await cleanup_expired_orders(db)
    except Exception:
        pass
    return order


def _build_manual_bsp(
    raw_addr: str | None,
    norm_addr: str,
    fias_id: str | None,
    postal_code: str | None,
    oktmo: str | None,
    okato: str | None,
    fias_details: dict[str, Any] | None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    pre = preprocess_address(raw_addr or norm_addr)
    details = dict(fias_details or {})
    if fias_id:
        details["fias_id"] = fias_id
    if postal_code:
        details["postal_code"] = postal_code
    if oktmo:
        details["oktmo"] = oktmo
    if okato:
        details["okato"] = okato
    details["validation_issues"] = validate_address_completeness(
        raw_address=raw_addr,
        normalized_address=norm_addr,
        house_num=pre.house_num or str(details.get("house") or ""),
        postal_code=postal_code or details.get("postal_code"),
        fias_id=fias_id or details.get("fias_id"),
        fias_details=details,
    )
    bsp = build_bsp_address(
        normalized_address=norm_addr,
        postal_code=postal_code or details.get("postal_code"),
        oktmo=oktmo or details.get("oktmo"),
        okato=okato or details.get("okato"),
        fias_details=details,
        house_number=pre.house_num or details.get("house"),
        corpus=pre.corpus or details.get("corpus"),
        building=pre.building or details.get("building"),
        flat=pre.flat or details.get("flat"),
    )
    return pre.cleaned_full, details, bsp


async def apply_manual_review(
    db: AsyncSession, order: Order, patch: OrderReviewUpdate
) -> Order:
    order.order_number = patch.order_number
    order.order_date = patch.order_date
    order.counterparty_inn = patch.counterparty_inn
    order.counterparty_name = patch.counterparty_name
    order.delivery_comment = patch.delivery_comment

    # Destination (Адрес разгрузки)
    raw_dest = patch.raw_address if patch.raw_address is not None else (order.raw_address or patch.normalized_address)
    cleaned_dest, dest_details, dest_bsp = _build_manual_bsp(
        raw_dest,
        patch.normalized_address,
        patch.fias_id,
        patch.postal_code,
        patch.oktmo or order.oktmo,
        patch.okato or order.okato,
        patch.fias_details or order.fias_details,
    )
    order.raw_address = raw_dest
    order.cleaned_address = cleaned_dest
    order.normalized_address = patch.normalized_address
    order.fias_id = patch.fias_id or dest_details.get("fias_id")
    order.gar_object_id = patch.gar_object_id
    order.postal_code = patch.postal_code or dest_details.get("postal_code")
    order.oktmo = patch.oktmo or dest_details.get("oktmo")
    order.okato = patch.okato or dest_details.get("okato")
    order.fias_details = dest_details
    order.bsp_address = dest_bsp
    order.address_confidence = 1.0
    order.address_source = "manual"

    if patch.remember_in_cache and raw_dest and patch.normalized_address:
        await upsert_address_cache(
            db,
            raw_address=raw_dest,
            normalized_address=patch.normalized_address,
            source="manual",
            confidence=1.0,
            is_verified=True,
            fias_id=order.fias_id,
            gar_object_id=order.gar_object_id,
            postal_code=order.postal_code,
            oktmo=order.oktmo,
            okato=order.okato,
            fias_details=dest_details,
        )

    # Origin (Адрес отправления)
    if patch.origin_normalized_address:
        raw_orig = patch.origin_raw_address if patch.origin_raw_address is not None else (order.origin_raw_address or patch.origin_normalized_address)
        _, orig_details, orig_bsp = _build_manual_bsp(
            raw_orig,
            patch.origin_normalized_address,
            patch.origin_fias_id,
            patch.origin_postal_code,
            None,
            None,
            patch.origin_fias_details,
        )
        order.origin_raw_address = raw_orig
        order.origin_normalized_address = patch.origin_normalized_address
        order.origin_fias_id = patch.origin_fias_id or orig_details.get("fias_id")
        order.origin_postal_code = patch.origin_postal_code or orig_details.get("postal_code")
        order.origin_bsp_address = orig_bsp
        order.origin_confidence = 1.0
        order.origin_source = "manual"

        if patch.remember_in_cache and raw_orig:
            await upsert_address_cache(
                db,
                raw_address=raw_orig,
                normalized_address=patch.origin_normalized_address,
                source="manual",
                confidence=1.0,
                is_verified=True,
                fias_id=order.origin_fias_id,
                postal_code=order.origin_postal_code,
                fias_details=orig_details,
            )

    reviewed_items: list[OrderItem] = []
    if patch.items is not None:
        await db.execute(delete(OrderItem).where(OrderItem.order_id == order.id))
        for idx, item_in in enumerate(patch.items, start=1):
            orig_norm = item_in.origin_normalized_address or item_in.origin_raw_address
            orig_bsp_row = {}
            if orig_norm:
                _, o_det, orig_bsp_row = _build_manual_bsp(
                    item_in.origin_raw_address,
                    orig_norm,
                    item_in.origin_fias_id,
                    item_in.origin_postal_code,
                    None,
                    None,
                    item_in.origin_fias_details,
                )
                if patch.remember_in_cache and item_in.origin_raw_address and item_in.origin_normalized_address:
                    await upsert_address_cache(
                        db,
                        raw_address=item_in.origin_raw_address,
                        normalized_address=item_in.origin_normalized_address,
                        source="manual",
                        confidence=1.0,
                        is_verified=True,
                        fias_id=item_in.origin_fias_id,
                        postal_code=item_in.origin_postal_code,
                        fias_details=o_det,
                    )

            dest_norm = item_in.normalized_address or item_in.raw_address
            dest_bsp_row = {}
            if dest_norm:
                _, d_det, dest_bsp_row = _build_manual_bsp(
                    item_in.raw_address,
                    dest_norm,
                    item_in.fias_id,
                    item_in.dest_postal_code,
                    None,
                    None,
                    item_in.dest_fias_details,
                )
                if patch.remember_in_cache and item_in.raw_address and item_in.normalized_address:
                    await upsert_address_cache(
                        db,
                        raw_address=item_in.raw_address,
                        normalized_address=item_in.normalized_address,
                        source="manual",
                        confidence=1.0,
                        is_verified=True,
                        fias_id=item_in.fias_id,
                        postal_code=item_in.dest_postal_code,
                        fias_details=d_det,
                    )

            new_oi = OrderItem(
                order_id=order.id,
                line_no=idx,
                customer_inn=item_in.customer_inn,
                row_num_raw=item_in.row_num_raw or str(idx),
                document_number=item_in.document_number,
                transport_type=item_in.transport_type,
                origin_raw_address=item_in.origin_raw_address,
                origin_normalized_address=item_in.origin_normalized_address,
                origin_confidence=1.0 if item_in.origin_normalized_address else None,
                origin_source="manual" if item_in.origin_normalized_address else None,
                origin_fias_id=item_in.origin_fias_id,
                origin_postal_code=item_in.origin_postal_code,
                origin_fias_details=item_in.origin_fias_details or {},
                origin_bsp_address=orig_bsp_row,
                departure_date=item_in.departure_date,
                consignee=item_in.consignee,
                raw_address=item_in.raw_address,
                normalized_address=item_in.normalized_address,
                address_confidence=1.0 if item_in.normalized_address else None,
                dest_source="manual" if item_in.normalized_address else None,
                fias_id=item_in.fias_id,
                dest_postal_code=item_in.dest_postal_code,
                dest_fias_details=item_in.dest_fias_details or {},
                bsp_address=dest_bsp_row,
                arrival_date=item_in.arrival_date,
                pallets=item_in.pallets,
                weight_kg=item_in.weight_kg,
                volume_m3=item_in.volume_m3,
                temperature_regime=normalize_temperature_regime(item_in.temperature_regime),
                cost=item_in.cost,
                comment=item_in.comment,
                article=item_in.article,
                name=item_in.name or (f"Накладная {item_in.document_number}" if item_in.document_number else f"Рейс {idx}"),
                unit=item_in.unit,
                quantity=item_in.quantity or item_in.pallets,
                price=item_in.price or item_in.cost,
                total=item_in.total or item_in.cost,
                raw_row={},
            )
            db.add(new_oi)
            reviewed_items.append(new_oi)
    else:
        reviewed_items = list(order.items)

    if patch.approve_for_1c:
        order.status = "ready_for_1c"
        order.onec_status = "pending"
        order.onec_error = None
        order.sync_seq = await next_sync_seq(db)

    if patch.is_duplicate is not None:
        order.is_duplicate = patch.is_duplicate
        if not patch.is_duplicate:
            order.duplicate_of_order_id = None
        for ri in reviewed_items:
            ri.is_duplicate = patch.is_duplicate
            if not patch.is_duplicate:
                ri.duplicate_of_order_id = None
    else:
        await apply_duplicate_check(db, order, reviewed_items)

    await db.commit()
    await db.refresh(order)
    return order


def _canonical_row_values(
    order: Order,
    it: OrderItem,
    idx: int,
    *,
    include_guids: bool = False,
) -> list[Any]:
    def _num(val: Decimal | None) -> float | None:
        return float(val) if val is not None else None

    row = [
        sanitize_spreadsheet_cell(it.customer_inn or order.counterparty_inn),
        sanitize_spreadsheet_cell(it.row_num_raw or str(idx)),
        sanitize_spreadsheet_cell(it.document_number or order.order_number),
        sanitize_spreadsheet_cell(it.transport_type),
        sanitize_spreadsheet_cell(
            it.origin_normalized_address
            or it.origin_raw_address
            or order.origin_normalized_address
            or order.origin_raw_address
        ),
        sanitize_spreadsheet_cell(it.departure_date or order.order_date),
        sanitize_spreadsheet_cell(it.consignee or order.counterparty_name),
        sanitize_spreadsheet_cell(
            it.normalized_address
            or it.raw_address
            or order.normalized_address
            or order.raw_address
        ),
        sanitize_spreadsheet_cell(it.arrival_date),
        _num(it.pallets),
        _num(it.weight_kg),
        _num(it.volume_m3),
        sanitize_spreadsheet_cell(it.temperature_regime),
        _num(it.cost if it.cost is not None else it.total),
        sanitize_spreadsheet_cell(it.comment or order.delivery_comment),
    ]
    if include_guids:
        row.extend([str(order.id), str(it.id)])
    return row


def export_orders_to_canonical_xlsx_bytes(
    orders_with_items: list[tuple[Order, list[OrderItem]]],
    *,
    include_guids: bool = False,
) -> bytes:
    """Формирует эталонный 15-колоночный Excel с 2-строчной шапкой и защитой от Formula Injection."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Эталон"

    hdr1 = list(CANONICAL_HEADERS_ROW1)
    hdr2 = list(CANONICAL_HEADERS_ROW2)
    merge_cols = [*range(1, 10), *range(13, 16)]
    col_widths = [16, 6, 22, 16, 42, 16, 26, 42, 16, 12, 12, 12, 22, 14, 28]
    if include_guids:
        hdr1.extend(["GUID заявки", "GUID строки"])
        hdr2.extend(["", ""])
        merge_cols.extend([16, 17])
        col_widths.extend([38, 38])

    ws.append(hdr1)
    ws.append(hdr2)

    header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    header_font = Font(bold=True, size=10)
    center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Вертикальное объединение колонок 1..9 (A..I) и 13..15 (M..O), т.к. 10..12 (J..L) имеют подзаголовки в строке 2
    for col_idx in merge_cols:
        ws.merge_cells(start_row=1, start_column=col_idx, end_row=2, end_column=col_idx)

    total_cols = len(hdr1)
    for r in (1, 2):
        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center_align

    row_counter = 1
    for order, items in orders_with_items:
        for it in items:
            ws.append(_canonical_row_values(order, it, row_counter, include_guids=include_guids))
            row_counter += 1

    for i, w in enumerate(col_widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(i)
        ws.column_dimensions[col_letter].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_orders_to_canonical_csv_bytes(
    orders_with_items: list[tuple[Order, list[OrderItem]]],
    *,
    include_guids: bool = False,
) -> bytes:
    """Формирует эталонный CSV с точной 2-строчной шапкой (UTF-8 BOM)."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=",", lineterminator="\r\n")
    hdr1 = list(CANONICAL_HEADERS_ROW1)
    hdr2 = list(CANONICAL_HEADERS_ROW2)
    if include_guids:
        hdr1.extend(["GUID заявки", "GUID строки"])
        hdr2.extend(["", ""])
    writer.writerow(hdr1)
    writer.writerow(hdr2)

    row_counter = 1
    for order, items in orders_with_items:
        for it in items:
            vals = _canonical_row_values(order, it, row_counter, include_guids=include_guids)
            writer.writerow(["" if v is None else v for v in vals])
            row_counter += 1

    return buf.getvalue().encode("utf-8-sig")


def export_order_to_xlsx_bytes(
    order: Order,
    items: list[OrderItem],
    *,
    include_guids: bool = False,
) -> bytes:
    return export_orders_to_canonical_xlsx_bytes([(order, items)], include_guids=include_guids)
