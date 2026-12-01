from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

import defusedxml
import openpyxl
import xlrd
from bs4 import BeautifulSoup
from lxml import etree

from app.services.parsers.grid_utils import build_parsed_sheet
from app.services.parsers.types import ParsedDocument, ParsedSheet
from app.services.storage_service import validate_zip_safety

# Защита от XML-бомб (Billion Laughs / XXE) при парсинге XML внутри .xlsx и SpreadsheetML
defusedxml.defuse_stdlib()


def _format_cell_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%d.%m.%Y %H:%M") if (val.hour or val.minute) else val.strftime("%d.%m.%Y")
    if isinstance(val, date):
        return val.strftime("%d.%m.%Y")
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val)


def _prioritize_sheets(names: list[str]) -> list[str]:
    """Лист TDSheet (выгрузки 1С) ставим первым, если он есть."""
    if "TDSheet" in names:
        return ["TDSheet"] + [n for n in names if n != "TDSheet"]
    return names


def parse_xls_biff(file_path: Path) -> ParsedDocument:
    wb = xlrd.open_workbook(str(file_path), formatting_info=True, on_demand=False)
    sheets: list[ParsedSheet] = []
    ordered_names = _prioritize_sheets(wb.sheet_names())

    for name in ordered_names:
        sh = wb.sheet_by_name(name)
        raw_rows: list[list[Any]] = []
        for r in range(sh.nrows):
            row_vals: list[Any] = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    dt = xlrd.xldate_as_datetime(cell.value, wb.datemode)
                    row_vals.append(_format_cell_value(dt))
                elif cell.ctype == xlrd.XL_CELL_NUMBER:
                    row_vals.append(_format_cell_value(cell.value))
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    row_vals.append("Да" if cell.value else "Нет")
                else:
                    row_vals.append(cell.value)
            raw_rows.append(row_vals)
        merged = [(rlo, rhi, clo, chi) for (rlo, rhi, clo, chi) in sh.merged_cells]
        parsed = build_parsed_sheet(name, raw_rows, merged_ranges=merged, source_kind="xls_biff")
        if parsed.rows or parsed.meta_lines:
            sheets.append(parsed)

    return ParsedDocument(detected_format="xls_biff", sheets=sheets)


def parse_xlsx(file_path: Path) -> ParsedDocument:
    validate_zip_safety(file_path)
    wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=False)
    wb_raw = (
        openpyxl.load_workbook(str(file_path), data_only=False, read_only=False)
        if file_path.stat().st_size < 10 * 1024 * 1024
        else None
    )
    try:
        sheets: list[ParsedSheet] = []
        ordered_names = _prioritize_sheets(list(wb.sheetnames))
        for name in ordered_names:
            ws = wb[name]
            ws_raw = wb_raw[name] if wb_raw and name in wb_raw.sheetnames else None
            raw_rows: list[list[Any]] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                formatted_row: list[Any] = []
                for c_idx, v in enumerate(row, start=1):
                    if v is None and ws_raw is not None:
                        raw_v = ws_raw.cell(r_idx, c_idx).value
                        formatted_row.append(_format_cell_value(raw_v))
                    else:
                        formatted_row.append(_format_cell_value(v))
                raw_rows.append(formatted_row)
            merged: list[tuple[int, int, int, int]] = [
                (rng.min_row - 1, rng.max_row, rng.min_col - 1, rng.max_col)
                for rng in ws.merged_cells.ranges
            ]
            parsed = build_parsed_sheet(name, raw_rows, merged_ranges=merged, source_kind="xlsx")
            if parsed.rows or parsed.meta_lines:
                sheets.append(parsed)
    finally:
        wb.close()
        if wb_raw is not None:
            wb_raw.close()

    return ParsedDocument(detected_format="xlsx", sheets=sheets)


def parse_html_table(file_path: Path, source_kind: str = "html_table") -> ParsedDocument:
    raw_bytes = file_path.read_bytes()
    for enc in ("utf-8", "cp1251", "latin-1"):
        try:
            html_text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        html_text = raw_bytes.decode("utf-8", errors="replace")

    return parse_html_string(html_text, source_kind=source_kind)


def parse_html_string(html_text: str, source_kind: str = "html_table") -> ParsedDocument:
    soup = BeautifulSoup(html_text, "lxml")
    tables = soup.find_all("table")
    sheets: list[ParsedSheet] = []

    for t_idx, table in enumerate(tables):
        occupied: dict[tuple[int, int], str] = {}
        max_col = 0
        rows_tr = table.find_all("tr")
        for r_idx, tr in enumerate(rows_tr):
            c_idx = 0
            for cell in tr.find_all(["th", "td"]):
                while (r_idx, c_idx) in occupied:
                    c_idx += 1
                colspan = max(1, int(cell.get("colspan") or 1))
                rowspan = max(1, int(cell.get("rowspan") or 1))
                text_val = cell.get_text(" ", strip=True)
                for dr in range(rowspan):
                    for dc in range(colspan):
                        occupied[(r_idx + dr, c_idx + dc)] = text_val
                c_idx += colspan
                max_col = max(max_col, c_idx)

        if not rows_tr or max_col == 0:
            continue
        raw_rows: list[list[str]] = [
            [occupied.get((r, c), "") for c in range(max_col)] for r in range(len(rows_tr))
        ]
        parsed = build_parsed_sheet(
            f"Table_{t_idx + 1}",
            raw_rows,  # type: ignore[arg-type]
            merged_ranges=[],
            source_kind=source_kind,
        )
        if parsed.rows or parsed.meta_lines:
            sheets.append(parsed)

    full_text = soup.get_text("\n", strip=True)
    return ParsedDocument(detected_format=source_kind, sheets=sheets, full_text=full_text)


def parse_xml_spreadsheetml(file_path: Path) -> ParsedDocument:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    tree = etree.parse(str(file_path), parser=parser)
    root = tree.getroot()
    ns = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
    worksheets = root.findall(".//ss:Worksheet", namespaces=ns) or root.findall(".//Worksheet")
    sheets: list[ParsedSheet] = []

    for idx, ws in enumerate(worksheets):
        name = ws.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}Name") or f"Sheet_{idx + 1}"
        table_el = ws.find(".//ss:Table", namespaces=ns) or ws.find(".//Table")
        if table_el is None:
            continue

        occupied: dict[tuple[int, int], str] = {}
        merged: list[tuple[int, int, int, int]] = []
        rows_el = table_el.findall("./ss:Row", namespaces=ns) or table_el.findall("./Row")
        max_col = 0
        max_row = len(rows_el)

        r_idx = 0
        for row_el in rows_el:
            idx_attr = row_el.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}Index")
            if idx_attr and idx_attr.isdigit():
                r_idx = int(idx_attr) - 1
            c_idx = 0
            cells = row_el.findall("./ss:Cell", namespaces=ns) or row_el.findall("./Cell")
            for cell_el in cells:
                c_attr = cell_el.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}Index")
                if c_attr and c_attr.isdigit():
                    c_idx = int(c_attr) - 1
                while (r_idx, c_idx) in occupied:
                    c_idx += 1
                across = int(
                    cell_el.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}MergeAcross") or 0
                )
                down = int(
                    cell_el.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}MergeDown") or 0
                )
                data_el = cell_el.find("./ss:Data", namespaces=ns) or cell_el.find("./Data")
                val = "".join(data_el.itertext()).strip() if data_el is not None else ""
                if across > 0 or down > 0:
                    merged.append((r_idx, r_idx + down + 1, c_idx, c_idx + across + 1))
                for dr in range(down + 1):
                    for dc in range(across + 1):
                        occupied[(r_idx + dr, c_idx + dc)] = val
                c_idx += across + 1
                max_col = max(max_col, c_idx)
            max_row = max(max_row, r_idx + 1)
            r_idx += 1

        raw_rows = [[occupied.get((r, c), "") for c in range(max_col)] for r in range(max_row)]
        parsed = build_parsed_sheet(name, raw_rows, merged_ranges=merged, source_kind="xml_ssml")  # type: ignore[arg-type]
        if parsed.rows or parsed.meta_lines:
            sheets.append(parsed)

    return ParsedDocument(detected_format="xml_ssml", sheets=sheets)


def parse_csv_file(file_path: Path) -> ParsedDocument:
    import csv

    raw_bytes = file_path.read_bytes()
    text_data = ""
    for enc in ("utf-8-sig", "utf-8", "cp1251", "latin-1"):
        try:
            text_data = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text_data:
        text_data = raw_bytes.decode("utf-8", errors="replace")

    sample = text_data[:4096]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    if sample.count("\t") > max(sample.count(";"), sample.count(",")):
        delimiter = "\t"

    reader = csv.reader(text_data.splitlines(), delimiter=delimiter)
    raw_rows: list[list[Any]] = [list(r) for r in reader]
    parsed = build_parsed_sheet("CSV", raw_rows, source_kind="csv")
    return ParsedDocument(detected_format="csv", sheets=[parsed] if (parsed.rows or parsed.meta_lines) else [])
