from __future__ import annotations

import csv
import io
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import openpyxl
import pytest
from httpx import AsyncClient

from app.core.config import get_config
from app.services.parsers.normalizer import (
    CANONICAL_HEADERS_ROW1,
    CANONICAL_HEADERS_ROW2,
    build_order_payload,
    parse_decimal,
    parse_document_file,
)


def test_parse_exact_user_canonical_two_row_csv(tmp_path: Path):
    csv_path = tmp_path / "etalon.csv"
    csv_text = (
        "ИНН ЗАКАЗЧИКА,№,Номер документа (накладной),Вид перевозки,Адрес отправления,"
        "Дата отправления,Грузополучатель,Адрес разгрузки,Дата прибытия,,,,"
        "Температурный режим перевозки,Стоимость ,комментарий\n"
        ",,,,,,,,,\"Паллет, шт.\",\"Вес, кг\",\"Объем, м3\",,,\n"
        "7701234567,1,ТТН-4501,Рефрижератор,\"г. Москва, ул. Тверская, д. 7\",01.12.2026,"
        "\"ООО Магнит\",\"г. Казань, ул. Баумана, д. 10\",03.12.2026,12,8400,18.5,\"+2..+6\",95000,Рампа 4\n"
    )
    csv_path.write_text(csv_text, encoding="utf-8")

    doc = parse_document_file(csv_path, "etalon.csv")
    payload = build_order_payload(doc)

    assert len(payload.items) == 1
    row = payload.items[0]
    assert row.customer_inn == "7701234567"
    assert row.row_num_raw == "1"
    assert row.document_number == "ТТН-4501"
    assert row.transport_type == "Рефрижератор"
    assert row.origin_raw_address == "г. Москва, ул. Тверская, д. 7"
    assert row.departure_date == "01.12.2026"
    assert row.consignee == "ООО Магнит"
    assert row.raw_address == "г. Казань, ул. Баумана, д. 10"
    assert row.arrival_date == "03.12.2026"
    assert row.pallets == Decimal("12")
    assert row.weight_kg == Decimal("8400")
    assert row.volume_m3 == Decimal("18.5")
    assert row.temperature_regime == "+2 +4"
    assert row.cost == Decimal("95000")
    assert row.comment == "Рампа 4"


def test_heterogeneous_client_excel_normalized_to_canonical_fields(tmp_path: Path):
    xlsx_path = tmp_path / "client_custom.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Заявка на перевозку от 2026-12-01 ИНН 7707654321"])
    ws.append(["Откуда: г. Подольск, ул. Кирова, д. 15"])
    ws.append(["Температурный режим: -18 C"])
    ws.append(["ТТН", "Тип ТС", "Получатель", "Куда", "Выгрузка", "Паллеты", "Масса, т", "Объём", "Фрахт", "Примечание"])
    ws.append(["901/А", "Реф 20т", "АО Тандер", "г. Воронеж, ул. Плехановская, д. 9", "2026-12-03", "22", "14.5", "45.2", "125000", "Звонить за час"])
    wb.save(str(xlsx_path))

    doc = parse_document_file(xlsx_path, "client_custom.xlsx")
    payload = build_order_payload(doc)
    assert len(payload.items) == 1
    it = payload.items[0]
    assert it.customer_inn == "7707654321"
    assert it.document_number == "901/А"
    assert it.transport_type == "Реф 20т"
    assert it.origin_raw_address == "г. Подольск, ул. Кирова, д. 15"
    assert it.departure_date == "01.12.2026"
    assert it.consignee == "АО Тандер"
    assert it.raw_address == "г. Воронеж, ул. Плехановская, д. 9"
    assert it.arrival_date == "03.12.2026"
    assert it.pallets == Decimal("22")
    assert it.weight_kg == Decimal("14500.0")  # тонны переведены в кг!
    assert it.volume_m3 == Decimal("45.2")
    assert it.temperature_regime == "-18"
    assert it.cost == Decimal("125000")
    assert it.comment == "Звонить за час"


async def test_canonical_export_xlsx_and_csv_roundtrip(
    api_client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )
    cfg = get_config()
    login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Загружаем разнородную заявку
    xlsx_path = tmp_path / "src.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Заказчик ИНН 7711223344"])
    ws.append(["ТТН", "Откуда", "Куда", "Паллеты", "Вес, кг", "Объем, м3", "Ставка"])
    ws.append(["DOC-77", "Москва, ул. Ленина, д. 1", "Самара, ул. Победы, д. 5", "10", "5200", "14.2", "68000"])
    wb.save(str(xlsx_path))

    with xlsx_path.open("rb") as f:
        up = await api_client.post(
            "/api/v1/orders/upload?process_now=true",
            files={"file": ("src.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=hdrs,
        )
    assert up.status_code == 201
    order_id = up.json()["order_id"]

    # Оператор уточняет оба адреса и утверждает заявку
    detail = (await api_client.get(f"/api/v1/orders/{order_id}", headers=hdrs)).json()
    item_id = detail["items"][0]["id"]
    rev = await api_client.patch(
        f"/api/v1/orders/{order_id}/review",
        headers=hdrs,
        json={
            "counterparty_inn": "7711223344",
            "order_number": "DOC-77",
            "origin_normalized_address": "101000, г Москва, ул Ленина, д 1",
            "origin_fias_id": "11111111-0000-0000-0000-000000000001",
            "normalized_address": "443000, Самарская обл, г Самара, ул Победы, д 5",
            "fias_id": "22222222-0000-0000-0000-000000000002",
            "approve_for_1c": True,
            "items": [
                {
                    "id": item_id,
                    "customer_inn": "7711223344",
                    "row_num_raw": "1",
                    "document_number": "DOC-77",
                    "transport_type": "Авто",
                    "origin_raw_address": "Москва, ул. Ленина, д. 1",
                    "origin_normalized_address": "101000, г Москва, ул Ленина, д 1",
                    "origin_fias_id": "11111111-0000-0000-0000-000000000001",
                    "departure_date": "01.12.2026",
                    "consignee": "ООО СамараЛогистик",
                    "raw_address": "Самара, ул. Победы, д. 5",
                    "normalized_address": "443000, Самарская обл, г Самара, ул Победы, д 5",
                    "fias_id": "22222222-0000-0000-0000-000000000002",
                    "arrival_date": "03.12.2026",
                    "pallets": 10,
                    "weight_kg": 5200,
                    "volume_m3": 14.2,
                    "temperature_regime": "+4",
                    "cost": 68000,
                    "comment": "Ок",
                }
            ],
        },
    )
    assert rev.status_code == 200

    # Выгружаем эталонный .xlsx и проверяем 2-строчную шапку + нормализованные адреса
    xlsx_resp = await api_client.get(f"/api/v1/orders/{order_id}/export.xlsx", headers=hdrs)
    assert xlsx_resp.status_code == 200
    exp_wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    exp_ws = exp_wb.active
    assert [exp_ws.cell(1, c).value or "" for c in range(1, 16)] == CANONICAL_HEADERS_ROW1
    assert [exp_ws.cell(2, c).value or "" for c in range(1, 16)] == CANONICAL_HEADERS_ROW2
    assert exp_ws.cell(3, 1).value == "7711223344"
    assert exp_ws.cell(3, 5).value == "101000, г Москва, ул Ленина, д 1"
    assert exp_ws.cell(3, 8).value == "443000, Самарская обл, г Самара, ул Победы, д 5"
    assert exp_ws.cell(3, 10).value == 10
    assert exp_ws.cell(3, 11).value == 5200

    # Выгружаем эталонный .csv и проверяем точное соответствие шаблону + повторный парсинг
    csv_resp = await api_client.get(f"/api/v1/orders/{order_id}/export.csv", headers=hdrs)
    assert csv_resp.status_code == 200
    csv_text = csv_resp.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert rows[0] == CANONICAL_HEADERS_ROW1
    assert rows[1] == CANONICAL_HEADERS_ROW2
    assert rows[2][4] == "101000, г Москва, ул Ленина, д 1"
    assert rows[2][7] == "443000, Самарская обл, г Самара, ул Победы, д 5"


def test_real_grando_two_row_and_ostankino_banner_and_kv_pdf(tmp_path: Path):
    from app.services.address.preprocessor import preprocess_address
    from app.services.parsers.types import ParsedDocument, ParsedSheet

    # 1. ГРАНДО 2-row header ("Кол-во к перевозке" + "Паллет, шт.") + "Сумма по тарифу" + "Коментарий" + нет "ЧИКА"
    xlsx_g = tmp_path / "grando.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([
        "ИНН ЗАКАЗЧИКА", "Порядковый номер заявки", "Номер документа (накладной)",
        "Вид перевозки", "Адрес отправления", "Дата отправления", "Грузополучатель",
        "Адрес назначения", "Дата прибытия", "Кол-во к перевозке", "", "",
        "Температурный режим перевозки", "Стоимость доставки Мск-Спб/за 1 плт",
        "Сумма по тарифу, руб. с НДС", "Коментарий"
    ])
    ws.append(["", "", "", "", "", "", "", "", "", "Паллет, шт.", "Вес, кг", "Объем, м3", "", "", "", ""])
    ws.append([
        "7718980630", "88", "", "дверь-дверь",
        "Рябиновая, 47, стр. 2 КОНТАКТЫ НА РЯБИНОВОЙ: Иван 89990001122 ЗАГРУЗКА в 08.00",
        "04.12.2026", "ПЕРЕКРЕСТОК РЦ",
        "141533, Российская Федерация, Московская обл., д. Литвиново", "04.12.2026",
        "15", "2000", "", "-18", "", "16000", "Окно - 12.00"
    ])
    ws.append(["", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""])
    wb.save(str(xlsx_g))

    p_g = build_order_payload(parse_document_file(xlsx_g, "grando.xlsx"))
    assert len(p_g.items) == 1
    assert p_g.order_number == "88"
    assert p_g.items[0].cost == Decimal("16000")
    assert p_g.items[0].comment == "Окно - 12.00"
    assert p_g.items[0].pallets == Decimal("15")

    # 2. Останкино banner row ("ЗАЯВКА НА ТС | занесено") + consignee inside address + "дом № 6"
    xlsx_o = tmp_path / "ostankino.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["ИНН ЗАКАЗЧИКА", "Порядковый номер заявки", "Номер документа (накладной)", "Адрес отправления", "Адрес назначения", "Вес. Кг", "Температурный режим перевозки"])
    ws2.append(["ЗАЯВКА НА ТС ", "занесено", "", "", "", "", ""])
    ws2.append(["7701808423", "10328", "8006003669", "д. Федоровское, ул. Почтовая, д. 18", "Торгсервис 35 ООО Светофор 162250, Вологодская обл, Харовск г, Кубенская ул, дом № 6", "72.96", "0 .. +4°C"])
    wb2.save(str(xlsx_o))

    p_o = build_order_payload(parse_document_file(xlsx_o, "ostankino.xlsx"))
    assert len(p_o.items) == 1
    assert p_o.items[0].consignee == "Торгсервис 35 ООО Светофор"
    assert p_o.items[0].raw_address == "162250, Вологодская обл, Харовск г, Кубенская ул, дом № 6"
    pre_o = preprocess_address(p_o.items[0].raw_address)
    assert pre_o.house_num == "6"

    # 3. Unclosed parenthesis & contacts stripping
    pre_unclosed = preprocess_address("Ленинградская обл., г.п. Федоровское, ул. Почтовая, д.18 А (УК ГРАНДО, склад Яндекс Лавка")
    assert pre_unclosed.house_num == "18А" or pre_unclosed.house_num == "18"
    assert "Яндекс" not in pre_unclosed.cleaned_full

    # 4. Договор-заявка key-value PDF form
    kv_doc = ParsedDocument(
        detected_format="pdf",
        sheets=[
            ParsedSheet(
                sheet_name="OCR_p1_t1",
                raw_grid=[
                    ["Место погрузки:", "Московская область, д. Аббакумово, ул. Складская, стр. 19", "Место выгрузки:", "ЛО, ПГТ Федоровское, Почтовая Улица, 18 А"],
                    ["Дата погрузки", "03.12.2026 с 9:00 до 16:00", "Дата выгрузки", "04.12.2026"],
                ],
                meta_lines=[
                    "ЗАЯВКА НА ТРАНСПОРТНЫЕ УСЛУГИ № ГЛ-01/12/2026",
                    "ЗАКАЗЧИК: ООО Продукт Профи",
                ],
                source_kind="pdf_ocr",
            ),
            ParsedSheet(
                sheet_name="OCR_p1_t2",
                raw_grid=[
                    ["Наименование:", "Полуфабрикаты"],
                    ["Bec kr", "До 20 кг"],
                    ["Режим tC", "-20C"],
                ],
                source_kind="pdf_ocr",
            ),
        ],
    )
    p_kv = build_order_payload(kv_doc)
    assert len(p_kv.items) == 1
    assert p_kv.order_number == "ГЛ-01/12/2026"
    assert p_kv.items[0].origin_raw_address == "Московская область, д. Аббакумово, ул. Складская, стр. 19"
    assert p_kv.items[0].raw_address == "ЛО, ПГТ Федоровское, Почтовая Улица, 18 А"
    assert p_kv.items[0].departure_date == "03.12.2026"
    assert p_kv.items[0].arrival_date == "04.12.2026"
    assert p_kv.items[0].weight_kg == Decimal("20")
    assert p_kv.items[0].temperature_regime == "-18"


def test_duplicate_dest_headers_disambiguated_by_sample_rows(tmp_path: Path):
    """Две колонки 'Адрес назначения' (Грузополучатель + реальный адрес) должны разделяться автоматически."""
    xlsx = tmp_path / "grando_dup_headers.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([
        "ИНН ЗАКАЗЧИКА", "Порядковый номер заявки", "Номер документа (накладной)",
        "Вид перевозки", "Адрес отправления", "Дата отправления",
        "Адрес назначения", "Адрес назначения",
        "Дата прибытия", "Паллет, шт.", "Вес, кг", "Сумма по тарифу, руб. с НДС",
    ])
    ws.append([
        "7840498070", "1", "10591", "Склад -Дверь",
        "г.п. Федоровское, ул. Почтовая д. 18 А", "12.10.2026",
        "ЛФБ ТД ООО", "119361, Москва г, ул Никулинская, д. 35, стр. 1",
        "13.10.2026", "27", "3319.96", "80000",
    ])
    ws.append([
        "7840498070", "2", "10699", "Склад -Дверь",
        "г.п. Федоровское, ул. Почтовая д. 18 А", "19.10.2026",
        "ТД Перекресток", "141533, МО., г.Солнечногорск, д. Литвиново",
        "20.10.2026", "6", "850", "85000",
    ])
    ws.append([
        "7840498070", "3", "10700", "Склад -Дверь",
        "г.п. Федоровское, ул. Почтовая д. 18 А", "20.10.2026",
        "Технология питания", "143180, Московская обл. г. Звенигород, Проектируемый проезд дом 10 вл.15",
        "21.10.2026", "25", "3388", "85000",
    ])
    ws.append([
        "7840498070", "4", "10701", "Склад -Дверь",
        "г.п. Федоровское, ул. Почтовая д. 18 А", "20.10.2026",
        "ИВЛ", "142450, МО, Ногинский р-н, с/п Буньковское, пос. Затишье, тер. \"Технопарк Успенский\", дом. 6, строение 8",
        "21.10.2026", "10", "1200", "85000",
    ])
    wb.save(str(xlsx))

    payload = build_order_payload(parse_document_file(xlsx, "grando_dup.xlsx"))
    assert len(payload.items) == 4
    assert payload.items[0].consignee == "ЛФБ ТД ООО"
    assert payload.items[0].raw_address == "119361, Москва г, ул Никулинская, д. 35, стр. 1"
    assert payload.items[1].consignee == "ТД Перекресток"
    assert payload.items[1].raw_address == "141533, МО., г.Солнечногорск, д. Литвиново"
    assert payload.items[2].consignee == "Технология питания"
    assert payload.items[2].raw_address == "143180, Московская обл. г. Звенигород, Проектируемый проезд дом 10 вл.15"
    assert payload.items[3].consignee == "ИВЛ"
    assert payload.items[3].raw_address == "142450, МО, Ногинский р-н, с/п Буньковское, пос. Затишье, тер. \"Технопарк Успенский\", дом. 6, строение 8"

    # Даже если в таблице только одна колонка 'Адрес назначения', но в ячейке указана организация без адреса ("Макрон", "Технология питания"), она не попадает в raw_address
    xlsx_single = tmp_path / "single_org_col.xlsx"
    wb_s = openpyxl.Workbook()
    ws_s = wb_s.active
    ws_s.append(["ИНН ЗАКАЗЧИКА", "Адрес отправления", "Адрес назначения"])
    ws_s.append(["7840498070", "Технология питания", "Макрон"])
    wb_s.save(str(xlsx_single))
    p_s = build_order_payload(parse_document_file(xlsx_single, "single_org.xlsx"))
    assert p_s.items[0].origin_raw_address is None
    assert p_s.items[0].raw_address is None
    assert p_s.items[0].consignee == "Макрон"


def test_temperature_regime_normalization_boundaries_and_export():
    from app.services.parsers.normalizer import sanitize_spreadsheet_cell
    from app.services.parsers.temperature import normalize_temperature_regime

    for raw in ("-6 +6", "-6..+6", "-6", "-2..+4", "0..+4", "+2 +6 С", "+2..+6", "+4", "0", "+2-6", "охлажденная"):
        assert normalize_temperature_regime(raw) == "+2 +4", f"failed for {raw!r}"

    for raw in ('"-18 С градуса', "-18", "-18 C", "-20..-18", "-18-20", "-7", "-6.1", "-10..0", "ниже -6", "заморозка"):
        assert normalize_temperature_regime(raw) == "-18", f"failed for {raw!r}"

    assert normalize_temperature_regime("+15..+25") == "+15..+25"
    assert normalize_temperature_regime("-") is None
    assert normalize_temperature_regime(None) is None

    assert sanitize_spreadsheet_cell("+2 +4") == "+2 +4"
    assert sanitize_spreadsheet_cell("-18") == "-18"


def test_scn_pdf_belmilk_recovery_and_excel_alt_loading_headers(tmp_path: Path):
    from app.services.address.enricher import enrich_address_text
    from app.services.parsers.types import ParsedDocument, ParsedSheet

    # 1. Имитация точной структуры SCN_заявка 2.pdf:
    # обрезанные края в таблице, склейка "Архангельскул.Павла", реквизиты внизу и окно выгрузки
    scn_doc = ParsedDocument(
        detected_format="pdf",
        sheets=[
            ParsedSheet(
                sheet_name="PDF_p1_t1",
                headers=["Поле", "Значение"],
                rows=[
                    ["Место погрузки:", "ул.Складская стр. 20"],
                    ["Место выгрузки:", "Усова д.45"],
                    ["Конт. тел.:", "Старший смены +7 999 004-93-45"],
                    ["Конт. тел.:", "Кладовщик 8(921)241-27-11"],
                    ["Дата погрузки", "03.12.2026 с 06:00 до 10:00"],
                    ["Дата выгрузки", "08.12.2026 окно в 09:00 до 16:00"],
                    ["Наименование:", "Продукты питания"],
                    ["Тара", "90 кор."],
                    ["Вес кг", "500 кг"],
                    ["Количество паллет", "1 пал"],
                    ["Режим t С", "-16"],
                    ["ИНН: 5032289031", "КПП: 471601001"],
                ],
                raw_grid=[
                    ["ДОГОВОР ЗАЯВКА НА ТРАНСПОРТНО-ЭКСПЕДИЦИОННЫЕ УСЛУГИ № 03/12/2026", "", "", ""],
                    ["ЗАКАЗЧИК: OOO «БЕЛМИЛК» ИСПОЛНИТЕЛЬ: ООО «Грандо Логистик»", "", "", ""],
                    [". г.Мытищи,д.Аббакумово, ул.Складская Место", "", "", ""],
                    ["Место погрузки: стр.20 выгрузки: Архангельскул.Павла Усова д.45", "", "", ""],
                    ["Погрузка силами:", "5", "Выгрузка силами:", ""],
                    ["Реквизиты сторон: ООО «Грандо Логистик»", "", "", ""],
                    ["Почтовый адрес: 187021, Ленинградская обл, Тосненский р-н", "", "", ""],
                    ["Адрес: 187021, Ленинградская обл, Тосненский р-н", "", "", ""],
                ],
                meta_lines=[
                    "ДОГОВОР ЗАЯВКА НА ТРАНСПОРТНО-ЭКСПЕДИЦИОННЫЕ УСЛУГИ № 03/12/2026",
                    "ЗАКАЗЧИК: OOO «БЕЛМИЛК» ИСПОЛНИТЕЛЬ: ООО «Грандо Логистик»",
                    ". г.Мытищи,д.Аббакумово, ул.Складская Место",
                    "Место погрузки: стр.20 выгрузки: Архангельскул.Павла Усова д.45",
                    "Наименование: Продукты питания",
                    "Режим t С -16",
                    "ИНН: 5032289031",
                    "Реквизиты сторон:",
                    "Адрес: 187021, Ленинградская обл,",
                ],
                source_kind="pdf_text",
            )
        ],
    )
    scn_payload = build_order_payload(scn_doc)
    assert scn_payload.order_number == "03/12/2026"
    assert scn_payload.counterparty_inn == "5032289031"
    assert scn_payload.counterparty_name == "ООО «БЕЛМИЛК»"
    assert len(scn_payload.items) == 1
    it = scn_payload.items[0]
    assert "Мытищи" in (it.origin_raw_address or "")
    assert "Складская" in (it.origin_raw_address or "")
    assert "20" in (it.origin_raw_address or "")
    assert "Архангельск" in (it.raw_address or "")
    assert "Усова" in (it.raw_address or "")
    assert "187021" not in (it.raw_address or "")
    assert it.departure_date == "03.12.2026"
    assert it.arrival_date == "08.12.2026"
    assert it.comment and "Погрузка: 03.12.2026 с 06:00 до 10:00" in it.comment
    assert it.comment and "Выгрузка: 08.12.2026 окно в 09:00 до 16:00" in it.comment
    assert it.temperature_regime == "-18"

    enr_arkh = enrich_address_text(it.raw_address)
    assert "Архангельская область" in enr_arkh.enriched_text
    assert "ул. Павла Усова" in enr_arkh.enriched_text

    # 2. Однострочный и многострочный Excel-шаблон с формулировками 'Место погрузки'/'Место выгрузки'/'Дата и время...' и 'силами'
    xlsx_alt = tmp_path / "alt_excel_headers.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([
        "ИНН клиента",
        "Место погрузки",
        "Дата и время погрузки",
        "Погрузка силами",
        "Место выгрузки",
        "Дата и время выгрузки",
        "Выгрузка силами",
        "Вес, кг",
        "Паллеты",
        "Темп. режим",
    ])
    ws.append([
        "5032289031",
        "г. Мытищи, д. Аббакумово, ул. Складская, стр. 20",
        "03.12.2026 с 06:00 до 10:00",
        "Водитель",
        "г. Архангельск, ул. Павла Усова, д. 45",
        "08.12.2026 окно в 09:00 до 16:00",
        "Грузчики клиента",
        "500",
        "1",
        "-16",
    ])
    wb.save(str(xlsx_alt))

    alt_payload = build_order_payload(parse_document_file(xlsx_alt, "alt_excel_headers.xlsx"))
    assert len(alt_payload.items) == 1
    row_alt = alt_payload.items[0]
    assert row_alt.origin_raw_address == "г. Мытищи, д. Аббакумово, ул. Складская, стр. 20"
    assert row_alt.raw_address == "г. Архангельск, ул. Павла Усова, д. 45"
    assert row_alt.departure_date == "03.12.2026"
    assert row_alt.arrival_date == "08.12.2026"
    assert row_alt.temperature_regime == "-18"
    assert row_alt.comment and "Погрузка: 03.12.2026 с 06:00 до 10:00" in row_alt.comment
    assert row_alt.comment and "Выгрузка: 08.12.2026 окно в 09:00 до 16:00" in row_alt.comment

    # 3. Короткие альтернативные заголовки Excel: "Погрузка" / "Выгрузка" как адреса + "Дата погрузки" / "Дата выгрузки"
    xlsx_short = tmp_path / "short_excel_headers.xlsx"
    wb_s = openpyxl.Workbook()
    ws_s = wb_s.active
    ws_s.append(["ИНН", "Погрузка", "Дата погрузки", "Выгрузка", "Дата выгрузки", "Температура"])
    ws_s.append([
        "5032289031",
        "г. Мытищи, д. Аббакумово, ул. Складская, стр. 20",
        "03.12.2026",
        "г. Архангельск, ул. Павла Усова, д. 45",
        "08.12.2026",
        "+2 +6",
    ])
    wb_s.save(str(xlsx_short))
    p_short = build_order_payload(parse_document_file(xlsx_short, "short_excel_headers.xlsx"))
    assert len(p_short.items) == 1
    assert p_short.items[0].origin_raw_address == "г. Мытищи, д. Аббакумово, ул. Складская, стр. 20"
    assert p_short.items[0].raw_address == "г. Архангельск, ул. Павла Усова, д. 45"
    assert p_short.items[0].departure_date == "03.12.2026"
    assert p_short.items[0].arrival_date == "08.12.2026"
    assert p_short.items[0].temperature_regime == "+2 +4"


def test_parse_decimal_never_glues_separate_numbers_or_dates():
    assert parse_decimal("6 253 000") == Decimal("6253000")
    assert parse_decimal("1 250,50 руб.") == Decimal("1250.50")
    assert parse_decimal("740 / 6 253 000") == Decimal("740")
    assert parse_decimal("20.5 кг (3 пал)") == Decimal("20.5")
    assert parse_decimal("−18") == Decimal("-18")
    assert parse_decimal("07.05.2026") is None


async def test_order_service_clamps_overflow_numerics_long_strings_and_retries_quarantine(
    api_client: AsyncClient,
    db_session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from sqlalchemy import select

    from app.models.job import ProcessingJob
    from app.models.mail import Attachment
    from app.models.order import OrderItem
    from app.services.order_service import process_attachment_to_order

    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )

    xlsx_path = tmp_path / "overflow_and_long_strings.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Номер документа", "Вид перевозки", "Артикул", "Адрес разгрузки", "Паллет", "Количество", "Стоимость"])
    long_article = "Перейдите по ссылке или укажите код на странице настроек. " * 5
    long_doc_num = "DOC-" + ("9" * 200)
    ws.append([
        long_doc_num,
        "Рефрижератор " * 20,
        long_article,
        "г. Москва, ул. Тверская, д. 7",
        "9999999999999",
        "1234567890123",
        "6253000",
    ])
    wb.save(str(xlsx_path))

    att = Attachment(
        filename="overflow_and_long_strings.xlsx",
        detected_format="xlsx",
        sha256="0" * 64,
        file_size=xlsx_path.stat().st_size,
        storage_path=str(xlsx_path),
        source_type="manual",
    )
    db_session.add(att)
    await db_session.flush()
    job = ProcessingJob(
        attachment_id=att.id,
        status="quarantine",
        attempts=3,
        last_error="numeric field overflow",
    )
    db_session.add(job)
    await db_session.commit()

    order = await process_attachment_to_order(db_session, att.id)
    loaded_items = (
        await db_session.execute(
            select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.line_no)
        )
    ).scalars().all()
    assert len(loaded_items) == 1
    it = loaded_items[0]
    assert len(order.order_number or "") <= 128
    assert len(it.document_number or "") <= 128
    assert len(it.transport_type or "") <= 128
    assert len(it.article or "") <= 128
    assert it.pallets is None
    assert it.quantity is None
    assert it.cost == Decimal("6253000.00")
    assert any("превысило предел БД" in w for w in order.parse_warnings)

    cfg = get_config()
    login_resp = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    retry_resp = await api_client.post("/api/v1/orders/quarantine/retry", headers=headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["retried_jobs"] == 1
    await db_session.refresh(job)
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.last_error is None
