from __future__ import annotations

import re
import zipfile
from pathlib import Path

from lxml import etree

from app.services.parsers.grid_utils import build_parsed_sheet
from app.services.parsers.types import ParsedDocument, ParsedSheet
from app.services.storage_service import validate_zip_safety

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS}}}"


def clean_cell_str(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ").replace("\x00", "")).strip()


def _extract_paragraph_text(p_elem: etree._Element) -> str:
    parts: list[str] = []
    for node in p_elem.iter():
        tag = node.tag
        if tag == f"{_W}t" and node.text:
            parts.append(node.text)
        elif tag == f"{_W}tab":
            parts.append("\t")
        elif tag in (f"{_W}br", f"{_W}cr"):
            parts.append(" ")
    return clean_cell_str("".join(parts))


def _extract_table_grid(tbl_elem: etree._Element) -> list[list[str]]:
    grid: list[list[str]] = []
    for tr in tbl_elem.findall(f"{_W}tr"):
        row_cells: list[str] = []
        for tc in tr.findall(f"{_W}tc"):
            p_texts = [
                txt
                for p in tc.findall(f"{_W}p")
                if (txt := _extract_paragraph_text(p))
            ]
            cell_text = clean_cell_str(" ".join(p_texts))
            row_cells.append(cell_text)

            # Учитываем горизонтальное объединение ячеек (gridSpan), чтобы колонки не съезжали
            tc_pr = tc.find(f"{_W}tcPr")
            if tc_pr is not None:
                grid_span = tc_pr.find(f"{_W}gridSpan")
                if grid_span is not None:
                    val = grid_span.get(f"{_W}val") or grid_span.get("val")
                    if val and val.isdigit():
                        span = min(int(val), 20)
                        for _ in range(span - 1):
                            row_cells.append("")
        if any(row_cells):
            grid.append(row_cells)
    return grid


def parse_docx(file_path: Path) -> ParsedDocument:
    """Парсер документов Word (.docx): извлекает абзацы и таблицы из word/document.xml."""
    validate_zip_safety(file_path)

    xml_parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    para_lines: list[str] = []
    tables_grids: list[list[list[str]]] = []
    full_text_lines: list[str] = []
    warnings: list[str] = []

    with zipfile.ZipFile(file_path, "r") as zf:
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            return ParsedDocument(
                detected_format="docx",
                sheets=[],
                full_text="",
                warnings=["В файле .docx не найден word/document.xml"],
            )

        # Читаем верхние колонтитулы (там иногда указаны ИНН/название компании)
        for hdr_name in sorted(n for n in names if n.startswith("word/header") and n.endswith(".xml")):
            try:
                hdr_root = etree.fromstring(zf.read(hdr_name), parser=xml_parser)
                for p in hdr_root.iter(f"{_W}p"):
                    txt = _extract_paragraph_text(p)
                    if txt:
                        para_lines.append(txt)
                        full_text_lines.append(txt)
            except Exception:
                continue

        doc_xml = zf.read("word/document.xml")
        root = etree.fromstring(doc_xml, parser=xml_parser)
        body = root.find(f"{_W}body")
        if body is None:
            return ParsedDocument(
                detected_format="docx",
                sheets=[],
                full_text="",
                warnings=["В файле .docx отсутствует элемент w:body"],
            )

        for child in body:
            if child.tag == f"{_W}p":
                txt = _extract_paragraph_text(child)
                if txt:
                    para_lines.append(txt)
                    full_text_lines.append(txt)
            elif child.tag == f"{_W}tbl":
                grid = _extract_table_grid(child)
                if grid:
                    tables_grids.append(grid)
                    for row in grid:
                        line = " | ".join(c for c in row if c)
                        if line:
                            full_text_lines.append(line)

    sheets: list[ParsedSheet] = []
    for idx, grid in enumerate(tables_grids, start=1):
        sheet = build_parsed_sheet(
            sheet_name=f"DocxTable{idx}",
            raw_rows=grid,
            merged_ranges=[],
            source_kind="docx",
        )
        if idx == 1 and para_lines:
            # Передаём шапку документа (до таблицы) в meta_lines для извлечения ИНН/номера/даты
            sheet.meta_lines = para_lines + sheet.meta_lines
        sheets.append(sheet)

    if not sheets and para_lines:
        sheets.append(
            ParsedSheet(
                sheet_name="DocxText",
                raw_grid=[[ln] for ln in para_lines],
                meta_lines=para_lines,
                source_kind="docx",
                warnings=warnings,
            )
        )

    return ParsedDocument(
        detected_format="docx",
        sheets=sheets,
        full_text="\n".join(full_text_lines),
        warnings=warnings,
    )
