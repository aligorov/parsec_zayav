from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.services.address.enricher import has_address_signals
from app.services.parsers.detector import detect_file_format
from app.services.parsers.excel_parser import (
    parse_csv_file,
    parse_html_table,
    parse_xls_biff,
    parse_xlsx,
    parse_xml_spreadsheetml,
)
from app.services.parsers.pdf_parser import parse_pdf
from app.services.parsers.temperature import normalize_temperature_regime
from app.services.parsers.types import ParsedDocument, ParsedSheet

# Эталонный 15-колоночный шаблон заявки (логистика / перевозки) + legacy товарные поля
CANONICAL_HEADERS_ROW1 = [
    "ИНН ЗАКАЗЧИКА",
    "№",
    "Номер документа (накладной)",
    "Вид перевозки",
    "Адрес отправления",
    "Дата отправления",
    "Грузополучатель",
    "Адрес разгрузки",
    "Дата прибытия",
    "",
    "",
    "",
    "Температурный режим перевозки",
    "Стоимость ",
    "комментарий",
]
CANONICAL_HEADERS_ROW2 = [
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "Паллет, шт.",
    "Вес, кг",
    "Объем, м3",
    "",
    "",
    "",
]

COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "customer_inn": (
        "инн заказчика",
        "инн клиента",
        "инн плательщика",
        "инн контрагента",
        "инн",
    ),
    "row_num": ("порядковый номер заявки", "№ п/п", "№", "п/п"),
    "document_number": (
        "номер документа (накладной)",
        "номер документа",
        "номер накладной",
        "накладная",
        "ттн",
        "номер заявки",
        "заказ №",
        "№ док",
    ),
    "transport_type": (
        "вид перевозки",
        "тип перевозки",
        "тип тс",
        "вид тс",
        "способ доставки",
        "перевозка",
    ),
    "origin_address": (
        "адрес отправления",
        "адрес погрузки",
        "адрес отгрузки",
        "адрес загрузки",
        "пункт отправления",
        "место погрузки",
        "откуда",
        "склад отгрузки",
    ),
    "departure_date": (
        "дата отправления",
        "дата погрузки",
        "дата отгрузки",
        "дата загрузки",
        "вывоз",
    ),
    "consignee": (
        "грузополучатель",
        "получатель",
        "торговая точка",
        "клиент",
        "покупатель",
    ),
    "dest_address": (
        "адрес разгрузки",
        "адрес доставки",
        "адрес выгрузки",
        "адрес получателя",
        "адрес грузополучателя",
        "адрес объекта",
        "пункт назначения",
        "место доставки",
        "куда",
        "адрес",
        "address",
    ),
    "arrival_date": (
        "дата прибытия",
        "дата доставки",
        "дата разгрузки",
        "дата выгрузки",
        "прибытие",
        "выгрузка",
    ),
    "pallets": (
        "паллет, шт",
        "паллет",
        "паллеты",
        "кол-во паллет",
        "количество паллет",
        "палл",
        "мест",
    ),
    "weight_kg": (
        "вес, кг",
        "вес кг",
        "вес, т",
        "вес",
        "масса, кг",
        "масса",
        "брутто",
    ),
    "volume_m3": (
        "объем, м3",
        "объём, м3",
        "объем м3",
        "объем",
        "объём",
        "м3",
    ),
    "temperature_regime": (
        "температурный режим перевозки",
        "температурный режим",
        "температура",
        "t режим",
        "темп. режим",
        "режим",
    ),
    "cost": (
        "сумма по тарифу",
        "стоимость перевозки",
        "стоимость",
        "ставка",
        "фрахт",
        "тариф",
        "итого",
        "сумма",
        "всего",
        "цена",
        "total",
        "price",
    ),
    "comment": (
        "комментарий",
        "коментарий",
        "временное окно",
        "примечание",
        "доп. информация",
        "контакты",
        "приемка",
        "comment",
    ),
    # Legacy товарные роли (если таблица представляет собой номенклатурную спецификацию)
    "article": ("артикул", "код", "sku", "кат. номер", "каталожный"),
    "name": ("наименование", "номенклатура", "товар", "продукция", "материал", "описание", "name"),
    "unit": ("ед. изм", "ед.", "единица", "unit"),
    "qty": ("количество", "кол-во", "кол.", "к-во", "план", "qty"),
}

INN_RE = re.compile(
    r"(?:ИНН|инн|HHH|ИHH|IHH|ИН\s+получателя|ИНН\s+заказчика)\s*[:№]?\s*(\d{10}(?:\d{2})?)",
    re.IGNORECASE,
)
COST_LINE_RE = re.compile(
    r"(?:Стоимость\s+(?:перевозки|доставки|услуг)|Ставка|Фрахт)\s*[:\-–]\s*([0-9][0-9\s]*(?:[.,]\d{1,2})?)",
    re.IGNORECASE,
)
ANY_INN_RE = re.compile(r"\b(\d{10}|\d{12})\b")
ORDER_NUM_RE = re.compile(
    r"(?:^|[\s«\"(])(?:Заявка\s+на\s+транспортные\s+услуги(?:\s+услуги)?|Заявка|Заказ|Счет|Счёт|Накладная|ТТН)\s*(?:покупателя|на\s+(?:доставку|перевозку))?\s*(?:№|N|#)\s*([A-Za-zА-Яа-я0-9/_-]{1,32})",
    re.IGNORECASE,
)
DATE_RE = re.compile(
    r"\b(\d{2}[./]\d{2}[./]\d{2,4}(?:\s+\d{1,2}:\d{2})?|\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2})?)\b"
)
ORIGIN_HEADER_RE = re.compile(
    r"(?:Адрес\s+(?:отправления|погрузки|отгрузки|загрузки)|Откуда)\s*[:\-–]\s*(.+)",
    re.IGNORECASE,
)
DEST_HEADER_RE = re.compile(
    r"(?:Адрес\s+(?:разгрузки|доставки|выгрузки|объекта|грузополучателя|получателя)|Куда|Объект|Адрес)\s*[:\-–]\s*(.+)",
    re.IGNORECASE,
)
HEADER_BUYER_RE = re.compile(
    r"(?:Заказчик|Покупатель|Плательщик|Клиент)\s*[:\-–]\s*(.+)",
    re.IGNORECASE,
)
HEADER_CONSIGNEE_RE = re.compile(
    r"(?:Грузополучатель|Получатель)\s*[:\-–]\s*(.+)",
    re.IGNORECASE,
)
TEMP_HEADER_RE = re.compile(
    r"(?:Температурный\s+режим(?:\s+перевозки)?|Температура|t\s*режим)\s*[:\-–]\s*(.+)",
    re.IGNORECASE,
)


@dataclass
class NormalizedItem:
    line_no: int
    customer_inn: str | None = None
    row_num_raw: str | None = None
    document_number: str | None = None
    transport_type: str | None = None
    origin_raw_address: str | None = None
    departure_date: str | None = None
    consignee: str | None = None
    raw_address: str | None = None  # Адрес разгрузки
    arrival_date: str | None = None
    pallets: Decimal | None = None
    weight_kg: Decimal | None = None
    volume_m3: Decimal | None = None
    temperature_regime: str | None = None
    cost: Decimal | None = None
    comment: str | None = None

    # Legacy commodity compatibility
    article: str | None = None
    name: str = ""
    unit: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    total: Decimal | None = None
    raw_row: dict[str, str] = field(default_factory=dict)


@dataclass
class ExtractedOrderPayload:
    detected_format: str
    sheet_name: str
    header_hash: str
    raw_headers: list[str]
    column_map: dict[str, int]
    order_number: str | None
    order_date: str | None
    counterparty_inn: str | None
    counterparty_name: str | None
    origin_raw_address: str | None
    raw_address: str | None
    delivery_comment: str | None
    items: list[NormalizedItem] = field(default_factory=list)
    preview_data: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def sanitize_spreadsheet_cell(value: Any) -> str:
    """Защита от Formula/CSV Injection при выгрузке в Excel/CSV."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        if re.fullmatch(r"-\d+(?:[.,]\d+)?", s.strip()) or re.fullmatch(
            r"[+\-]\d+(?:[.,]\d+)?(?:\s+[+\-]\d+(?:[.,]\d+)?)?", s.strip()
        ):
            return s
        return "'" + s
    return s


def parse_decimal(val: str | None) -> Decimal | None:
    if not val:
        return None
    cleaned = val.replace("\xa0", "").replace(" ", "").replace(",", ".")
    cleaned = re.sub(r"[^\d.\-]", "", cleaned)
    if not cleaned or cleaned in ("-", "."):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def normalize_inn(val: str | None) -> str | None:
    if not val:
        return None
    digits = re.sub(r"\D", "", val)
    if len(digits) in (10, 12):
        return digits
    m = ANY_INN_RE.search(val)
    return m.group(1) if m else (val.strip()[:16] or None)


def normalize_date_str(val: str | None) -> str | None:
    if not val or not val.strip():
        return None
    s = val.strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?", s)
    if m:
        base = f"{m.group(3)}.{m.group(2)}.{m.group(1)}"
        return f"{base} {m.group(4)}" if m.group(4) else base
    m2 = re.match(r"^(\d{2})[./](\d{2})[./](\d{2})(?:\s+(\d{1,2}:\d{2}))?$", s)
    if m2:
        base = f"{m2.group(1)}.{m2.group(2)}.20{m2.group(3)}"
        return f"{base} {m2.group(4)}" if m2.group(4) else base
    return s[:64]


_ORG_LIKE_CELL_RE = re.compile(
    r"(?:\b(?:ооо|оао|зао|пао|ао|тд|тк|гк|ип|чп|кфх)\b|перекрест|светофор|магнит|пятерочк|лента|дикси|ашан|вкусвилл|яндекс|технология|макрон|ивл)",
    re.IGNORECASE,
)


def _column_sample_bonus(role: str, col_idx: int, sample_rows: list[list[str]] | None) -> int:
    if not sample_rows:
        return 0
    vals = [r[col_idx].strip() for r in sample_rows if col_idx < len(r) and r[col_idx] and r[col_idx].strip()]
    if not vals:
        return 0
    total = len(vals)
    addr_hits = sum(1 for v in vals if has_address_signals(v))
    non_addr_hits = total - addr_hits
    if role in ("dest_address", "origin_address"):
        bonus = 0
        if addr_hits * 2 >= total:
            bonus += 50
        elif addr_hits > 0:
            bonus += 20
        elif non_addr_hits == total:
            bonus -= 60
        return bonus
    if role == "consignee":
        if non_addr_hits > 0 and addr_hits == 0:
            return 35
        if addr_hits * 2 >= total:
            return -35
    return 0


def infer_column_map(
    headers: list[str],
    saved_map: dict[str, Any] | None = None,
    sample_rows: list[list[str]] | None = None,
) -> dict[str, int]:
    result: dict[str, int] = {}
    if saved_map:
        for role, idx in saved_map.items():
            if isinstance(idx, int) and 0 <= idx < len(headers):
                result[role] = idx

    used_indices = set(result.values())
    # Разрешаем конфликт дублирующихся заголовков ("Адрес назначения" = Грузополучатель + реальный адрес)
    # Проводим подбор в два прохода: адресные поля со значимым контентом имеют приоритет над строками с ООО/ТД
    pass_order = [
        r for r in COLUMN_SYNONYMS if r in ("origin_address", "dest_address")
    ] + [
        r for r in COLUMN_SYNONYMS if r not in ("origin_address", "dest_address")
    ]
    for role in pass_order:
        if role in result:
            continue
        keywords = COLUMN_SYNONYMS[role]
        best_idx: int | None = None
        best_score = -999
        for idx, hdr in enumerate(headers):
            if idx in used_indices:
                continue
            low = hdr.lower().strip()
            for kw_pos, kw in enumerate(keywords):
                priority_bonus = max(0, 15 - kw_pos)
                if kw == low:
                    score = 200 + len(kw) + priority_bonus
                elif kw in low:
                    score = len(kw) * 2 + priority_bonus
                else:
                    continue
                score += _column_sample_bonus(role, idx, sample_rows)
                if score > best_score:
                    best_score = score
                    best_idx = idx
        if best_idx is not None and best_score > 0:
            result[role] = best_idx
            used_indices.add(best_idx)

    # Если грузополучатель не найден по заголовку, но осталась неиспользованная колонка "адрес ..." с названиями ООО/ТД — назначаем её в consignee
    if "consignee" not in result and sample_rows:
        for idx, hdr in enumerate(headers):
            if idx in used_indices:
                continue
            low = hdr.lower().strip()
            if any(w in low for w in ("назнач", "получат", "клиент", "точка")) and _column_sample_bonus("consignee", idx, sample_rows) > 0:
                result["consignee"] = idx
                used_indices.add(idx)
                break
    return result


def extract_metadata_from_lines(lines: list[str]) -> dict[str, str | None]:
    meta: dict[str, str | None] = {
        "order_number": None,
        "order_date": None,
        "counterparty_inn": None,
        "counterparty_name": None,
        "consignee": None,
        "origin_raw_address": None,
        "raw_address": None,
        "temperature_regime": None,
        "delivery_comment": None,
    }
    for line in lines:
        if not meta["counterparty_inn"]:
            m = INN_RE.search(line)
            if m:
                meta["counterparty_inn"] = m.group(1)
        if not meta["order_number"]:
            m = ORDER_NUM_RE.search(line)
            if m:
                num = m.group(1).strip(".,;:")
                if not num.lower().startswith(("от", "на", "по")):
                    meta["order_number"] = num
        if not meta["order_date"]:
            m = DATE_RE.search(line)
            if m:
                meta["order_date"] = normalize_date_str(m.group(1))
        if not meta["origin_raw_address"]:
            m = ORIGIN_HEADER_RE.search(line)
            if m:
                addr = m.group(1).strip(" ;.")
                if len(addr) >= 5 and has_address_signals(addr):
                    meta["origin_raw_address"] = addr
        if not meta["raw_address"]:
            m = DEST_HEADER_RE.search(line)
            if m:
                addr = m.group(1).strip(" ;.")
                if len(addr) >= 5 and has_address_signals(addr):
                    meta["raw_address"] = addr
        if not meta["counterparty_name"]:
            m = HEADER_BUYER_RE.search(line)
            if m:
                buyer = re.split(r"\bИНН\b", m.group(1), flags=re.IGNORECASE)[0].strip(" ,;.")
                if buyer:
                    meta["counterparty_name"] = buyer[:500]
        if not meta["consignee"]:
            m = HEADER_CONSIGNEE_RE.search(line)
            if m:
                cons = re.split(r"\bИНН\b", m.group(1), flags=re.IGNORECASE)[0].strip(" ,;.")
                if cons:
                    meta["consignee"] = cons[:500]
        if not meta["temperature_regime"]:
            m = TEMP_HEADER_RE.search(line)
            if m:
                meta["temperature_regime"] = normalize_temperature_regime(m.group(1).strip(" ;.")[:64])
    return meta


def parse_document_file(
    file_path: Path,
    filename: str = "",
    ocr_engine: str = "auto",
    ocr_dpi: int = 200,
    min_text_chars_per_page: int = 30,
) -> ParsedDocument:
    fmt = detect_file_format(file_path, filename)
    if fmt == "xls_biff":
        return parse_xls_biff(file_path)
    if fmt == "xlsx":
        return parse_xlsx(file_path)
    if fmt == "html_table":
        return parse_html_table(file_path)
    if fmt == "xml_ssml":
        return parse_xml_spreadsheetml(file_path)
    if fmt == "csv":
        return parse_csv_file(file_path)
    if fmt == "pdf":
        return parse_pdf(
            file_path,
            ocr_engine=ocr_engine,
            ocr_dpi=ocr_dpi,
            min_text_chars_per_page=min_text_chars_per_page,
        )
    raise ValueError(f"Unsupported or unrecognized file format: {fmt}")


CONSIGNEE_ADDR_SPLIT_RE = re.compile(
    r"^(?P<org>.+?(?:ООО|АО|ПАО|ЗАО|ОДО|ИП|ТК|Светофор|Магнит|Перекресток|Пятерочка|Лента|Отсрочка\)?)[^,]*?)\s+(?P<addr>(?:[1-6]\d{5}\s*,?\s*|г\.?\s*[А-ЯЁ]|Московская|Ленинградская|Вологодская|Архангельская|Псков|Великий\s+Новгород).*)$",
    re.IGNORECASE,
)


def _split_consignee_from_address(raw_addr: str | None) -> tuple[str | None, str | None]:
    if not raw_addr:
        return None, raw_addr
    m = CONSIGNEE_ADDR_SPLIT_RE.match(raw_addr.strip())
    if not m:
        return None, raw_addr
    org = m.group("org").strip(" ,;.")
    addr = m.group("addr").strip(" ,;.")
    if len(org) >= 3 and len(addr) >= 8:
        return org, addr
    return None, raw_addr


def _pick_best_sheet(doc: ParsedDocument) -> ParsedSheet | None:
    if not doc.sheets:
        return None
    scored: list[tuple[int, ParsedSheet]] = []
    for idx, sh in enumerate(doc.sheets):
        score = len(sh.rows) * 10 + len(sh.headers) * 3
        if sh.sheet_name == "TDSheet":
            score += 500
        # Предпочитаем листы, где реально распознались колонки логистического шаблона
        col_hits = len(infer_column_map(sh.headers))
        score += col_hits * 40
        score -= idx
        scored.append((score, sh))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


def _try_extract_key_value_order(
    doc: ParsedDocument,
    email_subject: str | None = None,
    email_body_text: str | None = None,
) -> ExtractedOrderPayload | None:
    """Извлекает единую каноническую строку из анкетного Договор-Заявка (PDF/скан с несколькими мини-таблицами)."""
    kv_pairs: list[tuple[str, str]] = []
    all_lines: list[str] = []
    if email_subject:
        all_lines.append(email_subject)
    if email_body_text:
        all_lines.extend(ln.strip() for ln in email_body_text.splitlines() if ln.strip())

    for sh in doc.sheets:
        for ln in sh.meta_lines:
            if ln not in all_lines:
                all_lines.append(ln)
        for row in sh.raw_grid:
            row_clean = [c.strip() for c in row if c and c.strip()]
            if len(row_clean) >= 2:
                # В 4-колоночных таблицах пары (col0->col1, col2->col3)
                for i in range(0, len(row) - 1, 2):
                    k = (row[i] or "").strip()
                    v = (row[i + 1] or "").strip()
                    if k and v and k != v:
                        kv_pairs.append((k, v))
            for c in row_clean:
                if c not in all_lines:
                    all_lines.append(c)

    if doc.full_text:
        for ln in doc.full_text.splitlines():
            s = ln.strip()
            if s and s not in all_lines:
                all_lines.append(s)

    joined_lower = " ".join(all_lines).lower()
    is_kv_form = any(
        marker in joined_lower
        for marker in ("место погрузки", "место выгрузки", "договор-заявк", "заявка на транспортные услуги")
    )
    if not is_kv_form:
        return None

    # Если при этом есть настоящая многострочная таблица с ≥3 колонками шаблона, не перехватываем
    for sh in doc.sheets:
        if len(sh.rows) >= 2 and len(infer_column_map(sh.headers)) >= 4:
            return None

    meta = extract_metadata_from_lines(all_lines)
    origin_addr = meta["origin_raw_address"]
    dest_addr = meta["raw_address"]
    dep_date = meta["order_date"]
    arr_date = None
    temp_regime = meta["temperature_regime"]
    weight_kg = None
    pallets = None
    volume_m3 = None
    cost = None
    cargo_notes: list[str] = []
    inns_found: list[str] = []

    for ln in all_lines:
        for m in INN_RE.finditer(ln):
            if m.group(1) not in inns_found:
                inns_found.append(m.group(1))
        if cost is None:
            cm = COST_LINE_RE.search(ln)
            if cm:
                cost = parse_decimal(cm.group(1))

    for raw_k, raw_v in kv_pairs:
        k = raw_k.lower().replace("bec", "вес").replace("kr", "кг").strip(" :")
        v = raw_v.strip()
        if any(p in k for p in ("место погрузки", "адрес погрузки", "адрес отправления")):
            if v and has_address_signals(v):
                origin_addr = origin_addr or v
        elif any(p in k for p in ("место выгрузки", "адрес выгрузки", "адрес разгрузки")):
            if v and has_address_signals(v):
                dest_addr = dest_addr or v
        elif any(p in k for p in ("дата погрузки", "дата отправления")):
            dm = DATE_RE.search(v)
            dep_date = normalize_date_str(dm.group(1)) if dm else v[:64]
            if dm and len(v) > len(dm.group(1)) + 2:
                cargo_notes.append(f"Погрузка: {v}")
        elif any(p in k for p in ("дата выгрузки", "дата прибытия", "дата доставки")):
            dm = DATE_RE.search(v)
            arr_date = normalize_date_str(dm.group(1)) if dm else v[:64]
        elif "вес" in k:
            weight_kg = weight_kg or parse_decimal(v)
        elif "паллет" in k:
            p_dec = parse_decimal(v)
            if p_dec is not None:
                pallets = pallets or p_dec
            else:
                cargo_notes.append(f"Паллеты: {v}")
        elif "объем" in k or "объём" in k:
            volume_m3 = volume_m3 or parse_decimal(v)
        elif "режим" in k or "температур" in k:
            temp_regime = temp_regime or v[:64]
        elif any(p in k for p in ("стоимость", "ставка", "фрахт")):
            cost = cost or parse_decimal(v)
        elif any(p in k for p in ("наименование", "груз", "тара", "конт. тел")):
            cargo_notes.append(f"{raw_k.rstrip(':')} {v}")

    temp_regime = normalize_temperature_regime(temp_regime)

    if not origin_addr and not dest_addr:
        return None

    customer_inn = inns_found[0] if inns_found else meta["counterparty_inn"]
    comment_str = "; ".join(dict.fromkeys(cargo_notes)) or None
    first_sh = doc.sheets[0]

    item = NormalizedItem(
        line_no=1,
        customer_inn=customer_inn,
        row_num_raw="1",
        document_number=meta["order_number"],
        transport_type="Авто",
        origin_raw_address=origin_addr,
        departure_date=dep_date,
        consignee=meta["consignee"],
        raw_address=dest_addr,
        arrival_date=arr_date,
        pallets=pallets,
        weight_kg=weight_kg,
        volume_m3=volume_m3,
        temperature_regime=temp_regime,
        cost=cost,
        comment=comment_str,
        name=f"Договор-заявка {meta['order_number'] or ''}".strip(),
        quantity=pallets,
        price=cost,
        total=cost,
        raw_row={k: v for k, v in kv_pairs[:20]},
    )

    return ExtractedOrderPayload(
        detected_format=doc.detected_format,
        sheet_name=first_sh.sheet_name,
        header_hash=first_sh.header_hash,
        raw_headers=first_sh.headers,
        column_map={},
        order_number=meta["order_number"],
        order_date=dep_date,
        counterparty_inn=customer_inn,
        counterparty_name=meta["counterparty_name"],
        origin_raw_address=origin_addr,
        raw_address=dest_addr,
        delivery_comment=comment_str,
        items=[item],
        preview_data={
            "sheet_name": first_sh.sheet_name,
            "source_kind": first_sh.source_kind,
            "headers": ["Поле", "Значение"],
            "rows": [[k, v] for k, v in kv_pairs[:50]],
            "meta_lines": all_lines[:30],
            "raw_grid": first_sh.raw_grid[:80],
        },
        warnings=list(doc.warnings),
    )


def build_order_payload(
    doc: ParsedDocument,
    saved_column_map: dict[str, Any] | None = None,
    email_subject: str | None = None,
    email_body_text: str | None = None,
) -> ExtractedOrderPayload:
    kv_payload = _try_extract_key_value_order(
        doc, email_subject=email_subject, email_body_text=email_body_text
    )
    if kv_payload is not None:
        return kv_payload

    sheet = _pick_best_sheet(doc)
    warnings = list(doc.warnings)
    if sheet is None:
        return ExtractedOrderPayload(
            detected_format=doc.detected_format,
            sheet_name="empty",
            header_hash="",
            raw_headers=[],
            column_map={},
            order_number=None,
            order_date=None,
            counterparty_inn=None,
            counterparty_name=None,
            origin_raw_address=None,
            raw_address=None,
            delivery_comment=None,
            warnings=warnings + ["В документе не найдено ни одного листа или таблицы"],
        )

    warnings.extend(sheet.warnings)
    col_map = infer_column_map(sheet.headers, saved_column_map, sample_rows=sheet.rows[:20])

    all_meta_lines = list(sheet.meta_lines)
    if email_subject:
        all_meta_lines.insert(0, email_subject)
    if email_body_text:
        all_meta_lines.extend(ln.strip() for ln in email_body_text.splitlines()[:25] if ln.strip())
    meta = extract_metadata_from_lines(all_meta_lines)

    # Secondary cost columns fallback (например, если "Стоимость доставки ... за 1 плт" пуста, берём "Сумма по тарифу")
    secondary_cost_cols = [
        i
        for i, h in enumerate(sheet.headers)
        if i != col_map.get("cost")
        and any(kw in h.lower() for kw in ("сумма", "тариф", "стоимост", "итого"))
    ]

    weight_col_idx = col_map.get("weight_kg")
    weight_in_tons = False
    if weight_col_idx is not None and weight_col_idx < len(sheet.headers):
        wh = sheet.headers[weight_col_idx].lower()
        if re.search(r"\bт\b|тонн", wh) and "кг" not in wh:
            weight_in_tons = True

    items: list[NormalizedItem] = []
    origin_addresses: list[str] = []
    dest_addresses: list[str] = []
    comments: list[str] = []

    for idx, row in enumerate(sheet.rows, start=1):
        row_dict = {
            (sheet.headers[i] if i < len(sheet.headers) else f"col_{i}"): val
            for i, val in enumerate(row)
        }

        def _get(role: str) -> str:
            c = col_map.get(role)
            if c is None or c >= len(row):
                return ""
            return row[c].strip()

        raw_inn_cell = _get("customer_inn")
        # Пропуск декоративных строк-разделителей ("ЗАЯВКА НА ТС | занесено")
        if raw_inn_cell and not re.search(r"\d", raw_inn_cell) and not _get("dest_address") and not _get("origin_address"):
            continue

        raw_doc_cell = _get("document_number")
        raw_orig_cell = _get("origin_address")
        raw_dest_cell = _get("dest_address")
        raw_cons_cell = _get("consignee")
        raw_name_cell = _get("name")
        raw_art_cell = _get("article")
        pallets_val = parse_decimal(_get("pallets"))
        raw_weight_str = _get("weight_kg")
        weight_val = parse_decimal(raw_weight_str)

        # Проверяем наличие реальных данных в строке ДО наследования шапочных значений!
        if not any(
            [
                raw_doc_cell,
                raw_orig_cell,
                raw_dest_cell,
                raw_cons_cell,
                raw_name_cell,
                raw_art_cell,
                pallets_val,
                weight_val,
            ]
        ):
            continue

        row_inn = normalize_inn(raw_inn_cell) or meta["counterparty_inn"]
        row_num = _get("row_num") or str(len(items) + 1)
        doc_num = raw_doc_cell or meta["order_number"] or (_get("row_num") or None)
        transport_type = _get("transport_type") or None
        origin_addr_candidate = raw_orig_cell or meta["origin_raw_address"]
        origin_addr = origin_addr_candidate if has_address_signals(origin_addr_candidate) else None
        if not origin_addr and has_address_signals(meta["origin_raw_address"]):
            origin_addr = meta["origin_raw_address"]

        dep_date = normalize_date_str(_get("departure_date")) or meta["order_date"]
        consignee = raw_cons_cell or meta["consignee"] or meta["counterparty_name"]

        # В адрес назначения подставляем ТОЛЬКО реальный адрес; организации/названия уходят в грузополучатель
        dest_addr = raw_dest_cell if has_address_signals(raw_dest_cell) else None
        if raw_dest_cell and not dest_addr and not consignee:
            consignee = raw_dest_cell
        if not dest_addr:
            for c_idx, cell_val in enumerate(row):
                if c_idx == col_map.get("origin_address"):
                    continue
                hdr_low = sheet.headers[c_idx].lower() if c_idx < len(sheet.headers) else ""
                if any(k in hdr_low for k in ("адрес", "назнач", "достав", "выгруз", "разгруз", "куда")):
                    if has_address_signals(cell_val):
                        dest_addr = cell_val.strip()
                        break
        if not dest_addr and has_address_signals(meta["raw_address"]):
            dest_addr = meta["raw_address"]

        if not consignee and dest_addr:
            extracted_cons, clean_dest = _split_consignee_from_address(dest_addr)
            if extracted_cons:
                consignee = extracted_cons
                dest_addr = clean_dest

        arr_date = normalize_date_str(_get("arrival_date"))
        if weight_val is not None and (weight_in_tons or re.search(r"\bт\b|тонн", raw_weight_str.lower())):
            weight_val = weight_val * Decimal("1000")

        volume_val = parse_decimal(_get("volume_m3"))
        temp_val = normalize_temperature_regime(_get("temperature_regime") or meta["temperature_regime"])

        cost_val = parse_decimal(_get("cost"))
        if cost_val is None:
            for sc_idx in secondary_cost_cols:
                if sc_idx < len(row):
                    cost_val = parse_decimal(row[sc_idx])
                    if cost_val is not None:
                        break

        comment_val = _get("comment") or None
        article_val = raw_art_cell or None
        name_val = raw_name_cell
        unit_val = _get("unit") or None
        qty_val = parse_decimal(_get("qty"))

        if not name_val:
            if doc_num:
                name_val = f"Накладная {doc_num}"
            elif consignee:
                name_val = consignee
            else:
                name_val = article_val or dest_addr or origin_addr or f"Рейс {idx}"

        if origin_addr:
            origin_addresses.append(origin_addr)
        if dest_addr:
            dest_addresses.append(dest_addr)
        if comment_val:
            comments.append(comment_val)

        items.append(
            NormalizedItem(
                line_no=len(items) + 1,
                customer_inn=row_inn,
                row_num_raw=row_num,
                document_number=doc_num,
                transport_type=transport_type,
                origin_raw_address=origin_addr,
                departure_date=dep_date,
                consignee=consignee,
                raw_address=dest_addr,
                arrival_date=arr_date,
                pallets=pallets_val,
                weight_kg=weight_val,
                volume_m3=volume_val,
                temperature_regime=temp_val,
                cost=cost_val,
                comment=comment_val,
                article=article_val,
                name=name_val,
                unit=unit_val,
                quantity=qty_val or pallets_val,
                price=cost_val,
                total=cost_val,
                raw_row=row_dict,
            )
        )

    origin_raw = meta["origin_raw_address"] or (origin_addresses[0] if origin_addresses else None)
    dest_raw = meta["raw_address"] or (dest_addresses[0] if dest_addresses else None)
    if not dest_raw and not origin_raw:
        warnings.append("Не удалось автоматически выделить адреса отправления/разгрузки")

    # Document-level INN fallback from first row if header lacked it
    doc_inn = meta["counterparty_inn"] or next((i.customer_inn for i in items if i.customer_inn), None)
    doc_number = meta["order_number"] or next((i.document_number for i in items if i.document_number), None)
    doc_date = meta["order_date"] or next((i.departure_date for i in items if i.departure_date), None)

    delivery_comment = "; ".join(dict.fromkeys(comments)) if comments else None

    preview_data = {
        "sheet_name": sheet.sheet_name,
        "source_kind": sheet.source_kind,
        "headers": sheet.headers,
        "rows": sheet.rows[:100],
        "meta_lines": sheet.meta_lines[:30],
        "raw_grid": sheet.raw_grid[:80],
    }

    return ExtractedOrderPayload(
        detected_format=doc.detected_format,
        sheet_name=sheet.sheet_name,
        header_hash=sheet.header_hash,
        raw_headers=sheet.headers,
        column_map=col_map,
        order_number=doc_number,
        order_date=doc_date,
        counterparty_inn=doc_inn,
        counterparty_name=meta["counterparty_name"],
        origin_raw_address=origin_raw,
        raw_address=dest_raw,
        delivery_comment=delivery_comment,
        items=items,
        preview_data=preview_data,
        warnings=warnings,
    )
