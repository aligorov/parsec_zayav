from __future__ import annotations

import email
import io
import zipfile
from email.message import EmailMessage as StdEmailMessage
from pathlib import Path

import pytest

from app.models.mail import Attachment, EmailMessage
from app.models.order import Order
from app.services.address.enricher import enrich_address_text
from app.services.address.preprocessor import preprocess_address
from app.services.order_service import process_attachment_to_order
from app.services.parsers.detector import detect_file_format
from app.services.parsers.docx_parser import parse_docx
from app.services.parsers.email_body_parser import (
    is_likely_order_email_body,
    parse_email_body,
    strip_quoted_email_reply,
)
from app.services.parsers.grid_utils import build_parsed_sheet
from app.services.parsers.normalizer import (
    build_order_payload,
    detect_non_order_document,
    extract_metadata_from_lines,
)
from app.services.parsers.types import ParsedDocument, ParsedSheet
from app.workers.imap_ingestor import _extract_email_parts


def _make_sample_docx(tmp_path: Path, filename: str = "dogovor_zayavka.docx") -> Path:
    doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>ДОГОВОР-ЗАЯВКА № 58-2026 от 05.12.2026</w:t></w:r></w:p>
    <w:p><w:r><w:t>Заказчик: ООО «ПОМОРТОРГ», ИНН 2901234567</w:t></w:r></w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Адрес погрузки</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>г. Санкт-Петербург, п. Шушары, Московское ш., д. 177</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Дата погрузки</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>06.12.2026 09:00</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Адрес разгрузки</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>г. Архангельск, ул. Павла Усова, д. 45</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Дата и время разгрузки</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>08.12.2026</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Температурный режим</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>-18</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>"""
    content_types = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="xml" ContentType="application/xml"/>
</Types>"""
    path = tmp_path / filename
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("word/document.xml", doc_xml)
    return path


def test_kv_pdf_split_cells_do_not_become_pseudo_table():
    """Пункт 1: KV-форма PDF с разбитыми pdfplumber ячейками даёт 1 чистую строку, а не 20 пустых."""
    grid = [
        ["Договор - Заявка № 58", "", "от 05.12.2026"],
        ["Заказчик", "ООО «Тест Логистик»", "ИНН 7801234567"],
        ["Адрес погрузки", "г. Санкт-Петербург, ул. Софийская,", "д. 91"],
        ["Дата погрузки", "06.12.2026", "09:00"],
        ["Адрес разгрузки", "г. Москва, ул. Никулинская,", "д. 35 стр. 1"],
        ["Дата и время разгрузки", "07.12.2026", "14:00"],
        ["Температурный режим", "-18", ""],
    ]
    sheet = build_parsed_sheet("Page1", grid, [], source_kind="pdf_text")
    doc = ParsedDocument(detected_format="pdf", sheets=[sheet], full_text="\n".join(" ".join(r) for r in grid))
    payload = build_order_payload(doc, filename="Заявка в ТК№58.pdf")

    assert len(payload.items) == 1
    item = payload.items[0]
    assert item.origin_raw_address and "Софийская" in item.origin_raw_address
    assert item.raw_address and "Никулинская" in item.raw_address
    assert item.departure_date and item.departure_date.startswith("06.12.2026")
    assert item.arrival_date and item.arrival_date.startswith("07.12.2026")
    assert item.temperature_regime == "-18"


def test_three_level_header_merge():
    """Пункт 1/5: Поддержка 3-уровневых шапок 1С."""
    grid = [
        ["Ведомость отгрузок на 05.12.2026", "", "", ""],
        ["№", "Грузополучатель", "Адрес разгрузки", "Параметры груза"],
        ["", "", "", "Вес"],
        ["", "", "", "кг"],
        ["1", "ООО Лента", "г. Москва, ул. Ленина, д. 1", "1500"],
    ]
    sheet = build_parsed_sheet("TDSheet", grid, [], source_kind="excel")
    assert sheet.header_depth == 3
    assert any("кг" in h.lower() for h in sheet.headers)
    assert len(sheet.rows) == 1


def test_regional_context_city_not_overwritten_and_warehouse_tail_stripped():
    """Пункт 2: Файл '...СПБ.xlsx' не портит адрес в Тосненском р-не, а 'блок 1, эт1, чз.1, пом43' уходит в комментарий."""
    raw = "187015, Тосненский р-н, г.п.Красноборское, Тельмана зона,зд.1,блок 1,эт1, чз.1,пом43"
    pre = preprocess_address(raw)
    assert "блок 1" not in pre.cleaned_full.lower()
    assert "пом43" not in pre.cleaned_full.lower()
    assert pre.extracted_comment and "блок 1" in pre.extracted_comment.lower()

    enr = enrich_address_text(raw, context_hints={"filename": "Заявка на Лента СПБ..xlsx"})
    assert "Санкт-Петербург" not in enr.enriched_text
    assert "187015" in enr.enriched_text

    # Улица Докукина не должна затрагиваться правилом для "док N"
    pre_street = preprocess_address("г. Москва, ул. Докукина, д. 10")
    assert "Докукина" in pre_street.cleaned_full


def test_industrial_two_numbers_normalized_to_korpus_not_kv():
    """Пункт 3: 'Московское ш., 181, 4' -> 'д. 181, корп. 4', а жилая квартира не ломается."""
    pre = preprocess_address("г. Санкт-Петербург, Московское ш., 181, 4")
    assert "д. 181, корп. 4" in pre.cleaned_full
    assert "кв." not in pre.cleaned_full

    pre_flat = preprocess_address("г. Москва, ул. Ленина, д. 10, кв. 4")
    assert "кв. 4" in pre_flat.cleaned_full


def test_docx_detection_and_parsing(tmp_path: Path):
    """Пункт 4: Распознавание и разбор .docx (Word Договор-заявка)."""
    docx_path = _make_sample_docx(tmp_path)
    assert detect_file_format(docx_path, docx_path.name) == "docx"

    doc = parse_docx(docx_path)
    assert doc.detected_format == "docx"
    payload = build_order_payload(doc, filename=docx_path.name)
    assert payload.counterparty_inn == "2901234567"
    assert len(payload.items) == 1
    assert "Шушары" in (payload.items[0].origin_raw_address or "")
    assert "Архангельск" in (payload.items[0].raw_address or "")
    assert payload.items[0].temperature_regime == "-18"


def test_zip_attachment_unpacking_and_email_noise_filter(tmp_path: Path):
    """Пункт 4: Распаковка .zip из письма + фильтрация шума в теле письма + парсинг свободного текста."""
    docx_path = _make_sample_docx(tmp_path, "Заявка_58.docx")
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("Заявка_58.docx", docx_path.read_bytes())
        zf.writestr("__MACOSX/._Заявка_58.docx", b"junk")
        zf.writestr("readme.exe", b"ignore_me")

    msg = StdEmailMessage()
    msg["From"] = "client@example.com"
    msg["Subject"] = "Заявки в архиве"
    msg.set_content("Во вложении архив")
    msg.add_attachment(zip_buf.getvalue(), maintype="application", subtype="zip", filename="orders.zip")

    parsed_msg = email.message_from_bytes(msg.as_bytes())
    _, _, files = _extract_email_parts(parsed_msg)
    assert len(files) == 1
    assert files[0][0] == "Заявка_58.docx"

    # Фильтр шумовых писем
    assert is_likely_order_email_body("Изменён пароль в аккаунте", "Если это не вы, измените пароль", None) is False
    assert is_likely_order_email_body("Re: Заявка от Сандаков ИП", "Заявка принята в работу.\nС уважением, отдел логистики", None) is False
    assert is_likely_order_email_body("Re: Доверенности", "Готово", None) is False

    # Свободный текст реальной заявки (как seq=714)
    free_body = "Добрый день!\nНеобходимо заказать *ТС 20т (мороз) на 07.12 на 07:00* для клиента Уральские пельмени\nС уважением, Иван"
    assert is_likely_order_email_body("Заказ ТС", free_body, None) is True
    assert "С уважением" not in strip_quoted_email_reply(free_body)

    email_doc = parse_email_body(None, free_body)
    payload = build_order_payload(email_doc, email_subject="Заказ ТС", email_body_text=free_body)
    assert len(payload.items) == 1
    it = payload.items[0]
    assert it.temperature_regime == "-18"
    assert it.departure_date and it.departure_date.startswith("07.12.")
    assert it.consignee and "Уральские пельмени" in it.consignee


def test_birthdate_ignored_and_non_order_docs_detected():
    """Пункт 5: Защита от дат рождения/исторических дат и распознавание УПД/Ведомости/КС-2."""
    meta = extract_metadata_from_lines([
        "Водитель: Иванов И.И., дата рождения: 24.04.1987",
        "Паспорт выдан 16.11.1999",
        "Заявка № 105 от 05.12.2026",
    ])
    assert meta["order_date"] == "05.12.2026"

    assert detect_non_order_document(["Универсальный передаточный документ № 14 от 05.12.2026"]) is not None
    assert detect_non_order_document(["Ведомость по заказам покупателей за 05.12.2026"]) is not None
    assert detect_non_order_document(["Унифицированная форма № КС-2", "Акт о приемке выполненных работ"]) is not None
    # Реальная договор-заявка не должна отсекаться
    assert detect_non_order_document(["Договор-заявка № 10", "Адрес погрузки: Москва"]) is None


def test_rc_aliases_expand_shorthand_names():
    """Пункт 6: Словарь алиасов РЦ раскрывает краткие названия без полного адреса."""
    enr = enrich_address_text("РЦ Перекрёсток Литвиново")
    assert "Литвиново" in enr.enriched_text
    assert "141142" in enr.enriched_text
    assert any("алиас РЦ" in n for n in enr.notes)


@pytest.mark.asyncio
async def test_auto_send_to_1c_blocks_empty_address_and_sender_defaults_autofill(db_session, tmp_path):
    """Пункт 5 и 6 (интеграционный): auto_send_to_1c не пускает 0-адресные заявки + автоподстановка ИНН и погрузки по отправителю."""
    from app.services.settings_service import update_setting_group

    await update_setting_group(db_session, "address", {"auto_send_to_1c": True})
    await update_setting_group(db_session, "ocr", {"min_order_date": "01.12.2026"})

    # 1. Создаём подтверждённую (ready_for_1c) заявку от корпоративного отправителя
    prev_att_path = tmp_path / "prev.csv"
    prev_att_path.write_text("x", encoding="utf-8")
    prev_att = Attachment(
        filename="prev.csv",
        detected_format="csv",
        sha256="a" * 64,
        file_size=1,
        storage_path=str(prev_att_path),
        source_type="imap",
    )
    db_session.add(prev_att)
    await db_session.flush()

    prev_order = Order(
        attachment_id=prev_att.id,
        sync_seq=100,
        status="ready_for_1c",
        sender_email="logist@pomortorg.ru",
        counterparty_inn="2901234567",
        origin_raw_address="г. Санкт-Петербург, п. Шушары, Московское ш., д. 177",
        is_duplicate=False,
    )
    db_session.add(prev_order)
    await db_session.commit()

    # 2. Новая заявка от того же отправителя без ИНН и без адреса погрузки -> должна автоподставить оба!
    csv_path = tmp_path / "new_order.csv"
    csv_path.write_text(
        "Номер документа;Дата отправления;Грузополучатель;Адрес разгрузки\n"
        "DOC-77;06.12.2026;ООО Покупатель;г. Москва, ул. Ленина, д. 10\n",
        encoding="utf-8",
    )
    email_row = EmailMessage(
        imap_folder="INBOX",
        uidvalidity=1,
        imap_uid=777,
        sender_email="logist@pomortorg.ru",
        subject="Заявка 77",
    )
    db_session.add(email_row)
    await db_session.flush()
    att = Attachment(
        email_id=email_row.id,
        filename="new_order.csv",
        detected_format="csv",
        sha256="b" * 64,
        file_size=csv_path.stat().st_size,
        storage_path=str(csv_path),
        source_type="imap",
    )
    db_session.add(att)
    await db_session.commit()

    order = await process_attachment_to_order(db_session, att.id)
    assert order.counterparty_inn == "2901234567"
    assert order.origin_raw_address and "Шушары" in order.origin_raw_address
    assert order.status == "ready_for_1c"
    assert any("профилю отправителя" in w for w in (order.parse_warnings or []))

    # 3. Заявка БЕЗ единого адреса при auto_send_to_1c=True НЕ должна попадать в ready_for_1c!
    no_addr_csv = tmp_path / "no_addr.csv"
    no_addr_csv.write_text(
        "Номер документа;Дата отправления;Грузополучатель;Вес, кг\n"
        "DOC-88;06.12.2026;ООО БезАдреса;500\n",
        encoding="utf-8",
    )
    att2 = Attachment(
        filename="no_addr.csv",
        detected_format="csv",
        sha256="c" * 64,
        file_size=no_addr_csv.stat().st_size,
        storage_path=str(no_addr_csv),
        source_type="manual",
    )
    db_session.add(att2)
    await db_session.commit()

    order2 = await process_attachment_to_order(db_session, att2.id)
    assert order2.status == "needs_review"
    assert any("Автовыгрузка в 1С заблокирована" in w for w in (order2.parse_warnings or []))

    # 4. УПД PDF/CSV автоматически отклоняется (rejected)
    upd_csv = tmp_path / "upd.csv"
    upd_csv.write_text(
        "Универсальный передаточный документ № 99 от 06.12.2026;;;\n"
        "Товар;Кол-во;Цена;Сумма\n"
        "Сыр;10;500;5000\n",
        encoding="utf-8",
    )
    att3 = Attachment(
        filename="upd.csv",
        detected_format="csv",
        sha256="d" * 64,
        file_size=upd_csv.stat().st_size,
        storage_path=str(upd_csv),
        source_type="manual",
    )
    db_session.add(att3)
    await db_session.commit()

    order3 = await process_attachment_to_order(db_session, att3.id)
    assert order3.status == "rejected"
    assert any("не является заявкой" in w.lower() for w in (order3.parse_warnings or []))


@pytest.mark.asyncio
async def test_rc_aliases_api_crud_and_live_resolution(api_client):
    """Словарь РЦ доступен через API (GET/PUT/POST reset) и сразу применяется адресным движком."""
    from app.core.config import get_config

    cfg = get_config()
    login_resp = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert login_resp.status_code == 200
    ui_headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    r_get = await api_client.get("/api/v1/addresses/rc-aliases", headers=ui_headers)
    assert r_get.status_code == 200
    items = r_get.json()["items"]
    assert len(items) >= 7

    # Добавляем пользовательский алиас РЦ
    custom_items = items + [
        {
            "id": "",
            "label": "РЦ Пятёрочка Пушкино",
            "keywords": "пятерочка пушкино, рц пушкино",
            "canonical_address": "141200, Московская область, г. Пушкино, Ярославское ш., д. 200",
            "enabled": True,
        }
    ]
    r_put = await api_client.put(
        "/api/v1/addresses/rc-aliases",
        json={"items": custom_items},
        headers=ui_headers,
    )
    assert r_put.status_code == 200
    saved = r_put.json()["items"]
    assert any(it["label"] == "РЦ Пятёрочка Пушкино" and it["id"] for it in saved)

    # Проверяем, что адресный движок сразу раскрывает новый алиас
    r_test = await api_client.post(
        "/api/v1/addresses/test",
        json={"raw_address": "РЦ Пушкино"},
        headers=ui_headers,
    )
    assert r_test.status_code == 200
    body = r_test.json()
    assert "Ярославское" in body["normalized_address"] or "Ярославское" in body["cleaned_address"]

    # Сброс к стандартному словарю
    r_reset = await api_client.post("/api/v1/addresses/rc-aliases/reset", headers=ui_headers)
    assert r_reset.status_code == 200
    reset_items = r_reset.json()["items"]
    assert not any(it["label"] == "РЦ Пятёрочка Пушкино" for it in reset_items)

