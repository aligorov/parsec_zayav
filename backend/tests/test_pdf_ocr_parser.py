from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet

from app.services.parsers.normalizer import build_order_payload, parse_document_file


def _find_cyrillic_font() -> str | None:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for p in candidates:
        if Path(p).is_file():
            return p
    return None


def test_text_pdf_extraction(tmp_path: Path):
    font_path = _find_cyrillic_font()
    if not font_path:
        pytest.skip("Cyrillic TTF font not found on host")

    pdfmetrics.registerFont(TTFont("CyrFont", font_path))
    styles = getSampleStyleSheet()
    style = styles["Normal"]
    style.fontName = "CyrFont"

    pdf_path = tmp_path / "text_order.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
    elements = [
        Paragraph("Заказ № PDF-99 от 01.12.2026 ИНН 7701112233", style),
        Paragraph("Адрес доставки: г. Санкт-Петербург, Невский проспект, д. 28", style),
    ]
    tbl_data = [
        ["Артикул", "Наименование", "Количество", "Ед."],
        ["A-100", "Светильник LED 36W", "25", "шт"],
        ["A-200", "Драйвер 24V", "12", "шт"],
    ]
    tbl = Table(tbl_data)
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "CyrFont"),
                ("GRID", (0, 0), (-1, -1), 1, colors.black),
            ]
        )
    )
    elements.append(tbl)
    doc.build(elements)

    parsed = parse_document_file(pdf_path, "text_order.pdf")
    payload = build_order_payload(parsed)
    assert payload.order_number == "PDF-99"
    assert payload.counterparty_inn == "7701112233"
    assert "Невский" in (payload.raw_address or "")
    assert len(payload.items) == 2
    assert payload.items[0].name == "Светильник LED 36W"


def test_scanned_pdf_ocr_table_extraction(tmp_path: Path):
    try:
        import img2table  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError:
        pytest.skip("OCR worker packages (img2table/pytesseract) only installed in worker container")

    font_path = _find_cyrillic_font()
    if not font_path:
        pytest.skip("Cyrillic TTF font not found")

    # Создаём растровую картинку таблицы и упаковываем в PDF без текстового слоя (чистый скан)
    img = Image.new("RGB", (1400, 900), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(font_path, 26)
    draw.text((80, 50), "Заявка № 881 от 01.12.2026", fill="black", font=font)
    draw.text((80, 95), "Адрес: г. Москва, ул. Покровка, д. 14", fill="black", font=font)

    # Таблица с чёткими границами
    x0, y0, col_w, row_h = 80, 170, 380, 70
    rows = [
        ["Наименование", "Количество", "Ед."],
        ["Провод ПВС 2х1,5", "150", "м"],
        ["Розетка двойная", "40", "шт"],
    ]
    for r_i, row in enumerate(rows):
        for c_i, val in enumerate(row):
            x = x0 + c_i * col_w
            y = y0 + r_i * row_h
            draw.rectangle([x, y, x + col_w, y + row_h], outline="black", width=3)
            draw.text((x + 15, y + 18), val, fill="black", font=font)

    scan_pdf = tmp_path / "scan_order.pdf"
    img.save(str(scan_pdf), "PDF", resolution=150.0)

    parsed = parse_document_file(scan_pdf, "scan_order.pdf", ocr_engine="auto", ocr_dpi=150)
    payload = build_order_payload(parsed)
    assert len(payload.items) >= 2
    joined_names = " ".join(i.name for i in payload.items)
    assert "ПВС" in joined_names or "Розетка" in joined_names


def test_pdf_dogovor_zayavka_two_line_cells_preserved(tmp_path: Path):
    font_path = _find_cyrillic_font()
    if not font_path:
        pytest.skip("Cyrillic TTF font not found on host")

    pdfmetrics.registerFont(TTFont("CyrFont", font_path))
    styles = getSampleStyleSheet()
    style = styles["Normal"]
    style.fontName = "CyrFont"
    style.fontSize = 9
    style.leading = 10

    pdf_path = tmp_path / "dogovor_zayavka_belmilk.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
    elements = [
        Paragraph("ДОГОВОР ЗАЯВКА НА ТРАНСПОРТНО-ЭКСПЕДИЦИОННЫЕ УСЛУГИ № 03/12/2026", style),
        Paragraph("ЗАКАЗЧИК: ООО «БЕЛМИЛК» ИСПОЛНИТЕЛЬ: ООО «Грандо Логистик» ИНН 5032289031", style),
    ]
    tbl_data = [
        [
            Paragraph("Место погрузки:", style),
            Paragraph("г.Мытищи,д.Аббакумово,<br/>ул.Складская стр. 20", style),
            Paragraph("Место выгрузки:", style),
            Paragraph("Архангельск,ул.Павла<br/>Усова д.45", style),
        ],
        [
            Paragraph("Погрузка силами:", style),
            Paragraph("", style),
            Paragraph("Выгрузка силами:", style),
            Paragraph("", style),
        ],
        [
            Paragraph("Дата погрузки", style),
            Paragraph("03.12.2026 с 06:00 до 10:00", style),
            Paragraph("Дата выгрузки", style),
            Paragraph("08.12.2026 окно в 09:00 до 16:00", style),
        ],
    ]
    tbl1 = Table(tbl_data, colWidths=[95, 160, 95, 160])
    tbl1.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "CyrFont"),
                ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    tbl2 = Table(
        [
            ["Наименование:", "Продукты питания"],
            ["Вес кг", "500 кг"],
            ["Количество паллет", "1 пал"],
            ["Режим t C", "-16"],
        ],
        colWidths=[150, 360],
    )
    tbl2.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "CyrFont"),
                ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
            ]
        )
    )
    elements.extend([tbl1, tbl2])
    doc.build(elements)

    payload = build_order_payload(parse_document_file(pdf_path, "dogovor.pdf"))
    assert payload.order_number == "03/12/2026"
    assert payload.counterparty_name == "ООО «БЕЛМИЛК»"
    assert len(payload.items) == 1
    it = payload.items[0]
    assert "Мытищи" in (it.origin_raw_address or "")
    assert "Складская" in (it.origin_raw_address or "")
    assert "Архангельск" in (it.raw_address or "")
    assert "Усова" in (it.raw_address or "")
    assert it.departure_date == "03.12.2026"
    assert it.arrival_date == "08.12.2026"
    assert it.temperature_regime == "-18"
    assert it.comment and "Погрузка: 03.12.2026 с 06:00 до 10:00" in it.comment
    assert it.comment and "Выгрузка: 08.12.2026 окно в 09:00 до 16:00" in it.comment
