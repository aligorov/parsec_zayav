from __future__ import annotations

from app.services.parsers.excel_parser import parse_html_string
from app.services.parsers.types import ParsedDocument, ParsedSheet


def parse_email_body(body_html: str | None, body_text: str | None) -> ParsedDocument:
    if body_html and "<table" in body_html.lower():
        doc = parse_html_string(body_html, source_kind="email_html")
        if doc.sheets:
            return doc

    text = (body_text or "").strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    sheet = ParsedSheet(
        sheet_name="EmailBody",
        raw_grid=[[ln] for ln in lines[:80]],
        meta_lines=lines,
        source_kind="email_text",
        warnings=["Вложение отсутствует, использован текст письма"],
    )
    return ParsedDocument(detected_format="email_body", sheets=[sheet], full_text=text)
