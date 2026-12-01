from __future__ import annotations

import io
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image

from app.services.parsers.grid_utils import build_parsed_sheet
from app.services.parsers.types import ParsedDocument, ParsedSheet

logger = logging.getLogger(__name__)


@lru_cache(maxsize=2)
def _get_rapidocr_standalone():
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    return RapidOCR(
        params={
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.lang_type": LangRec.ESLAV,
            "Rec.model_type": ModelType.MOBILE,
        }
    )


@lru_cache(maxsize=2)
def _get_img2table_ocr(engine_choice: str):
    if engine_choice == "tesseract":
        from img2table.ocr import TesseractOCR

        return TesseractOCR(n_threads=1, lang="rus")

    try:
        from img2table.ocr import RapidOCR as Img2TableRapidOCR
        from rapidocr import LangRec, ModelType, OCRVersion

        class SinglePassRapidOCR(Img2TableRapidOCR):
            """Кэширует распознанные строки текста, чтобы не гонять RapidOCR по странице дважды."""

            def __init__(self) -> None:
                super().__init__(
                    params={
                        "Rec.ocr_version": OCRVersion.PPOCRV5,
                        "Rec.lang_type": LangRec.ESLAV,
                        "Rec.model_type": ModelType.MOBILE,
                    }
                )
                self.last_lines: list[str] = []

            def of(self, document):
                ocr_data = super().of(document)
                self.last_lines = []
                if ocr_data and getattr(ocr_data, "df", None) is not None:
                    try:
                        # Group words into lines by y-coordinate if needed; fallback to raw values
                        self.last_lines = [
                            str(w).strip() for w in ocr_data.df["value"] if str(w).strip()
                        ]
                    except Exception:
                        pass
                if not self.last_lines and ocr_data and hasattr(ocr_data, "records"):
                    for rec in ocr_data.records.values():
                        self.last_lines.extend(
                            str(item["value"]).strip() for item in rec if str(item.get("value", "")).strip()
                        )
                return ocr_data

        return SinglePassRapidOCR()
    except Exception as exc:
        logger.warning("RapidOCR init failed (%s), falling back to Tesseract-rus", exc)
        from img2table.ocr import TesseractOCR

        return TesseractOCR(n_threads=1, lang="rus")


def _ocr_full_page_lines(pil_image: Image.Image, engine_choice: str) -> list[str]:
    """Извлекает строки текста со всей страницы скана (шапка над таблицей, ИНН, адрес)."""
    if engine_choice in ("auto", "rapidocr"):
        try:
            import numpy as np

            engine = _get_rapidocr_standalone()
            res = engine(np.array(pil_image.convert("RGB")))
            txts = getattr(res, "txts", None)
            if txts:
                return [str(t).strip() for t in txts if str(t).strip()]
            if isinstance(res, tuple) and res[0]:
                return [str(item[1]).strip() for item in res[0] if len(item) >= 2 and str(item[1]).strip()]
        except Exception as exc:
            logger.warning("Standalone RapidOCR failed (%s), trying pytesseract", exc)
            if engine_choice == "rapidocr":
                return []

    try:
        import pytesseract

        text = pytesseract.image_to_string(pil_image, lang="rus+eng")
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
    except Exception as exc:
        logger.warning("pytesseract full-page OCR failed: %s", exc)
        return []


def _extract_scan_page(
    pil_image: Image.Image, engine_choice: str
) -> tuple[list[list[list[str]]], list[str]]:
    """Одним проходом OCR находит таблицы на скане и сохраняет все текстовые строки страницы."""
    from img2table.document import Image as Img2TableImage

    buf = io.BytesIO()
    pil_image.save(buf, format="PNG")
    raw_png = buf.getvalue()

    attempts = [engine_choice] if engine_choice == "tesseract" else [engine_choice, "tesseract"]
    captured_lines: list[str] = []
    for eng in attempts:
        try:
            doc = Img2TableImage(src=io.BytesIO(raw_png))
            ocr = _get_img2table_ocr(eng)
            extracted = doc.extract_tables(
                ocr=ocr,
                implicit_rows=True,
                implicit_columns=False,
                borderless_tables=True,
                min_confidence=40,
            )
            if hasattr(ocr, "last_lines") and ocr.last_lines:
                captured_lines = list(ocr.last_lines)
            tables: list[list[list[str]]] = []
            for tbl in extracted:
                rows: list[list[str]] = []
                for _, row_cells in sorted(tbl.content.items()):
                    rows.append([(c.value or "").strip() for c in row_cells])
                if rows:
                    tables.append(rows)
            if tables or captured_lines:
                return tables, captured_lines
        except Exception as exc:
            logger.warning("img2table extraction failed with %s: %s", eng, exc)

    return [], _ocr_full_page_lines(pil_image, engine_choice)


def _render_pdf_page_image(pdf_path: Path, page_index: int, dpi: int = 200) -> Image.Image:
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        page = doc[page_index]
        scale = dpi / 72.0
        bitmap = page.render(scale=scale)
        return bitmap.to_pil()
    finally:
        doc.close()


def parse_pdf(
    file_path: Path,
    ocr_engine: str = "auto",
    ocr_dpi: int = 200,
    min_text_chars_per_page: int = 30,
) -> ParsedDocument:
    sheets: list[ParsedSheet] = []
    warnings: list[str] = []
    all_text_parts: list[str] = []

    with pdfplumber.open(str(file_path)) as pdf:
        for idx, page in enumerate(pdf.pages):
            page_num = idx + 1
            text = (page.extract_text() or "").strip()

            if len(text) >= min_text_chars_per_page:
                all_text_parts.append(text)
                page_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

                raw_tables = page.extract_tables() or []
                if not raw_tables:
                    raw_tables = (
                        page.extract_tables(
                            table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"}
                        )
                        or []
                    )

                if raw_tables:
                    for t_idx, raw_tbl in enumerate(raw_tables):
                        combined_rows: list[list[Any]] = [[ln] for ln in page_lines[:15]] + raw_tbl
                        parsed = build_parsed_sheet(
                            f"PDF_p{page_num}_t{t_idx + 1}",
                            combined_rows,
                            source_kind="pdf_text",
                        )
                        for ln in page_lines:
                            if ln not in parsed.meta_lines:
                                parsed.meta_lines.append(ln)
                        sheets.append(parsed)
                else:
                    sheets.append(
                        ParsedSheet(
                            sheet_name=f"PDF_p{page_num}_text",
                            raw_grid=[[ln] for ln in page_lines[:80]],
                            meta_lines=page_lines,
                            source_kind="pdf_text",
                            warnings=[f"На текстовой странице {page_num} не обнаружена таблица"],
                        )
                    )
            else:
                try:
                    pil_img = _render_pdf_page_image(file_path, idx, dpi=ocr_dpi)
                    ocr_tables, ocr_lines = _extract_scan_page(pil_img, ocr_engine)
                    if not ocr_lines:
                        ocr_lines = _ocr_full_page_lines(pil_img, ocr_engine)
                    if ocr_lines:
                        all_text_parts.append("\n".join(ocr_lines))

                    if ocr_tables:
                        for t_idx, raw_tbl in enumerate(ocr_tables):
                            combined_rows = [[ln] for ln in ocr_lines[:15]] + raw_tbl
                            parsed = build_parsed_sheet(
                                f"OCR_p{page_num}_t{t_idx + 1}",
                                combined_rows,
                                source_kind="pdf_ocr",
                            )
                            for ln in ocr_lines:
                                if ln not in parsed.meta_lines:
                                    parsed.meta_lines.append(ln)
                            sheets.append(parsed)
                    elif ocr_lines:
                        warnings.append(
                            f"Скан-страница {page_num}: сетка таблицы не распознана, извлечён текст OCR"
                        )
                        sheets.append(
                            ParsedSheet(
                                sheet_name=f"OCR_p{page_num}_text",
                                raw_grid=[[ln] for ln in ocr_lines[:80]],
                                meta_lines=ocr_lines,
                                source_kind="pdf_ocr",
                                warnings=[f"Скан-страница {page_num} разобрана как свободный текст"],
                            )
                        )
                    else:
                        warnings.append(f"Скан-страница {page_num}: не удалось извлечь текст OCR")
                except Exception as exc:
                    logger.exception("OCR failed on page %d of %s", page_num, file_path)
                    warnings.append(f"Ошибка OCR на странице {page_num}: {exc}")

    return ParsedDocument(
        detected_format="pdf",
        sheets=sheets,
        full_text="\n\n".join(all_text_parts),
        warnings=warnings,
    )
