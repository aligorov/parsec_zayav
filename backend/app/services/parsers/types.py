from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParsedSheet:
    sheet_name: str
    raw_grid: list[list[str]]
    merged_ranges: list[tuple[int, int, int, int]] = field(default_factory=list)  # (r0, r1_excl, c0, c1_excl)
    header_row_idx: int | None = None
    header_depth: int = 1
    headers: list[str] = field(default_factory=list)
    header_hash: str = ""
    rows: list[list[str]] = field(default_factory=list)
    meta_lines: list[str] = field(default_factory=list)
    source_kind: str = "excel"  # excel | pdf_text | pdf_ocr | email_html
    warnings: list[str] = field(default_factory=list)
    extra_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedDocument:
    detected_format: str
    sheets: list[ParsedSheet] = field(default_factory=list)
    full_text: str = ""
    warnings: list[str] = field(default_factory=list)
