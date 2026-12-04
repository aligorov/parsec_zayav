from __future__ import annotations

import zipfile
from pathlib import Path


def detect_file_format(file_path: Path, filename: str = "") -> str:
    """Определяет реальный формат файла по magic bytes, а не по расширению."""
    with file_path.open("rb") as f:
        head = f.read(4096)

    if not head:
        return "empty"

    # PDF
    if head.lstrip().startswith(b"%PDF-"):
        return "pdf"

    # Legacy Excel BIFF8 (.xls, включая TDSheet из 1С)
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "xls_biff"

    # ZIP / OOXML (.docx, .xlsx)
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                names = set(zf.namelist())
                if any(n.startswith("word/") for n in names) or "word/document.xml" in names:
                    return "docx"
                if any(n.startswith("xl/") for n in names) or "[Content_Types].xml" in names:
                    return "xlsx"
        except zipfile.BadZipFile:
            pass

    # HTML / XML pseudo-xls (часто приходят как .xls из веб-порталов и старых выгрузок)
    lowered = head.decode("utf-8", errors="ignore").lstrip("\ufeff\r\n\t ").lower()
    if not lowered or "\x00" in lowered[:200]:
        lowered_cp = head.decode("cp1251", errors="ignore").lstrip("\r\n\t ").lower()
        lowered = lowered_cp if len(lowered_cp) > len(lowered) else lowered

    if "<html" in lowered or "<!doctype html" in lowered or "<table" in lowered:
        return "html_table"
    if lowered.startswith("<?xml") or "schemas-microsoft-com:office:spreadsheet" in lowered:
        return "xml_ssml"

    ext = (Path(filename or file_path.name).suffix or "").lower()
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext == ".xlsx":
        return "xlsx"
    if ext == ".xls":
        return "xls_biff"
    if ext in (".html", ".htm"):
        return "html_table"
    if ext in (".csv", ".tsv"):
        return "csv"
    if any(sep in lowered[:500] for sep in (",", ";", "\t")) and "\n" in lowered:
        return "csv"
    return "unknown"
