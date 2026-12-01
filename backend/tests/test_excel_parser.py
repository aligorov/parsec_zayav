from __future__ import annotations

from pathlib import Path

import openpyxl
import xlwt

from app.services.parsers.detector import detect_file_format
from app.services.parsers.normalizer import (
    build_order_payload,
    parse_document_file,
    sanitize_spreadsheet_cell,
)


def _create_1c_tdsheet_biff8(path: Path) -> None:
    """Создаёт реальный BIFF8 .xls с листом TDSheet, колонками-распорками 1С и 2-строчной шапкой."""
    wb = xlwt.Workbook()
    # Первый пустой лист, чтобы проверить приоритет TDSheet
    wb.add_sheet("Лист1")
    ws = wb.add_sheet("TDSheet")

    ws.write_merge(0, 0, 1, 6, "Заявка покупателя № ЗП-1042 от 01.12.2026")
    ws.write_merge(1, 1, 1, 6, "Покупатель: ООО Альфа-Строй, ИНН 7701234567")
    ws.write_merge(2, 2, 1, 6, "Адрес доставки: 125009, г. Москва, ул. Тверская, д. 7, корп. 1")

    # Двухстрочная шапка + объединение колонок (как в 1С MXL -> XLS), колонка 0 и колонка 4 — пустые распорки
    ws.write_merge(4, 5, 1, 2, "Номенклатура")
    ws.write_merge(4, 5, 3, 3, "Ед. изм.")
    ws.write_merge(4, 4, 5, 6, "Количество")
    ws.write(5, 5, "План")
    ws.write(5, 6, "Факт")
    ws.write_merge(4, 5, 7, 7, "Цена")

    # Строка данных 1 (наименование объединено на колонки 1..2!)
    ws.write_merge(6, 6, 1, 2, "Кабель ВВГнг-LS 3х2,5")
    ws.write(6, 3, "м")
    ws.write(6, 5, 250)
    ws.write(6, 6, 200)
    ws.write(6, 7, 145.5)

    # Строка данных 2
    ws.write_merge(7, 7, 1, 2, "Автомат ВА47-29 16А")
    ws.write(7, 3, "шт")
    ws.write(7, 5, 10)
    ws.write(7, 6, 10)
    ws.write(7, 7, 320)

    # Подвал
    ws.write_merge(8, 8, 1, 5, "Итого:")
    ws.write(8, 7, 39575)

    wb.save(str(path))


def test_xls_biff8_tdsheet_two_row_header_and_spacers(tmp_path: Path):
    xls_path = tmp_path / "order_1c.xls"
    _create_1c_tdsheet_biff8(xls_path)

    assert detect_file_format(xls_path, "order_1c.xls") == "xls_biff"
    doc = parse_document_file(xls_path, "order_1c.xls")
    payload = build_order_payload(doc)

    assert payload.sheet_name == "TDSheet"
    assert payload.order_number == "ЗП-1042"
    assert payload.order_date == "01.12.2026"
    assert payload.counterparty_inn == "7701234567"
    assert "Тверская" in (payload.raw_address or "")
    assert any("Количество | План" in h for h in payload.raw_headers)
    assert len(payload.items) == 2
    assert payload.items[0].name == "Кабель ВВГнг-LS 3х2,5"
    assert float(payload.items[0].quantity or 0) == 250.0
    assert payload.items[1].name == "Автомат ВА47-29 16А"


def test_pseudo_xls_html_table_with_colspan(tmp_path: Path):
    html_xls = tmp_path / "portal_export.xls"
    html_xls.write_text(
        """<!DOCTYPE html>
<html><head><meta charset="utf-8"></head><body>
<p>Заявка № 77 от 30.11.2026</p>
<table>
  <tr><th rowspan="2">Наименование</th><th colspan="2">Доставка</th><th rowspan="2">Количество</th></tr>
  <tr><th>Город</th><th>Адрес объекта</th></tr>
  <tr><td>Труба ПНД 32</td><td>Москва</td><td>г. Москва, ш. Энтузиастов, д. 56</td><td>100</td></tr>
</table>
</body></html>""",
        encoding="utf-8",
    )

    assert detect_file_format(html_xls, "portal_export.xls") == "html_table"
    doc = parse_document_file(html_xls, "portal_export.xls")
    payload = build_order_payload(doc)

    assert len(payload.items) == 1
    assert payload.items[0].name == "Труба ПНД 32"
    assert "Энтузиастов" in (payload.items[0].raw_address or "")
    assert float(payload.items[0].quantity or 0) == 100.0


def test_xlsx_and_formula_injection_escape(tmp_path: Path):
    xlsx_path = tmp_path / "order.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Заказ"
    ws.append(["Заказ № 555 от 01.12.2026"])
    ws.append(["Адрес доставки: г. Казань, ул. Баумана, д. 10"])
    ws.append(["Артикул", "Товар", "Количество", "Ед."])
    ws.append(["ART-1", "=HYPERLINK(\"http://evil\",\"Кирпич\")", "15", "подд"])
    wb.save(str(xlsx_path))

    assert detect_file_format(xlsx_path, "order.xlsx") == "xlsx"
    doc = parse_document_file(xlsx_path, "order.xlsx")
    payload = build_order_payload(doc)
    assert payload.order_number == "555"
    assert len(payload.items) == 1
    assert sanitize_spreadsheet_cell(payload.items[0].name).startswith("'=")
    assert sanitize_spreadsheet_cell("-15.5") == "-15.5"
