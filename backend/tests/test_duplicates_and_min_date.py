from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import AsyncMock

import openpyxl
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.models.mail import Attachment
from app.models.order import OrderItem
from app.services.dedup_service import backfill_duplicates_sync, compute_duplicate_key
from app.services.order_service import process_attachment_to_order


def test_compute_duplicate_key_normalizes_all_four_components():
    k1 = compute_duplicate_key(
        inn="7840498070",
        document_number="№ 10591",
        departure_date="01.12.26",
        consignee='ООО «ЛФБ ТД»',
    )
    k2 = compute_duplicate_key(
        inn=" 7840 4980 70 ",
        document_number="10591",
        departure_date="2026-12-01",
        consignee="ооо лфб тд",
    )
    assert k1 is not None
    assert k1 == k2

    # Если отсутствует хотя бы одно из 4 полей — дубль не формируется
    assert compute_duplicate_key(inn=None, document_number="1", departure_date="01.12.2026", consignee="ООО") is None
    assert compute_duplicate_key(inn="7701234567", document_number="", departure_date="01.12.2026", consignee="ООО") is None
    assert compute_duplicate_key(inn="7701234567", document_number="1", departure_date="", consignee="ООО") is None
    assert compute_duplicate_key(inn="7701234567", document_number="1", departure_date="01.12.2026", consignee="") is None


async def _add_xlsx_attachment(db_session: AsyncSession, path: Path, rows: list[list[object]]) -> Attachment:
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    wb.save(str(path))
    raw = path.read_bytes()
    att = Attachment(
        filename=path.name,
        detected_format="xlsx",
        sha256=hashlib.sha256(raw).hexdigest(),
        file_size=len(raw),
        storage_path=str(path),
        source_type="manual",
    )
    db_session.add(att)
    await db_session.flush()
    return att


async def test_duplicates_flagged_excluded_from_1c_and_toggleable(
    api_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )

    headers = ["ИНН заказчика", "Номер документа", "Дата отправления", "Грузополучатель", "Адрес разгрузки"]
    att1 = await _add_xlsx_attachment(
        db_session,
        tmp_path / "orig.xlsx",
        [headers, ["7718980630", "ТТН-101", "02.12.2026", 'ООО «Перекресток»', "г. Москва, ул. Тверская, д. 7"]],
    )
    order1 = await process_attachment_to_order(db_session, att1.id)
    assert order1.is_duplicate is False
    assert order1.duplicate_of_order_id is None

    att2 = await _add_xlsx_attachment(
        db_session,
        tmp_path / "dup.xlsx",
        [headers, ["7718980630", "№ ТТН-101", "02.12.26", "ООО Перекресток", "г. Москва, ул. Тверская, д. 7"]],
    )
    order2 = await process_attachment_to_order(db_session, att2.id)
    assert order2.is_duplicate is True
    assert order2.duplicate_of_order_id == order1.id
    assert any("Дубль заявки" in w for w in order2.parse_warnings)

    # Частичный дубль: 1 строка дубликат (doc ТТН-101), 1 новая (ТТН-102)
    att3 = await _add_xlsx_attachment(
        db_session,
        tmp_path / "partial.xlsx",
        [
            headers,
            ["7718980630", "ТТН-101", "02.12.2026", "ООО Перекресток", "г. Москва, ул. Тверская, д. 7"],
            ["7718980630", "ТТН-102", "03.12.2026", "ООО Магнит", "г. Казань, ул. Баумана, д. 10"],
        ],
    )
    order3 = await process_attachment_to_order(db_session, att3.id)
    assert order3.is_duplicate is False
    o3_items = (
        await db_session.execute(
            select(OrderItem).where(OrderItem.order_id == order3.id).order_by(OrderItem.line_no)
        )
    ).scalars().all()
    assert [it.is_duplicate for it in o3_items] == [True, False]

    cfg = get_config()
    login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    ui_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    onec_headers = {"X-API-Key": cfg.secrets.onec_api_key}

    # 1C не получает дубль order2 и не получает дублирующую строку внутри order3
    pull_1c = await api_client.get(
        "/api/v1/1c/orders?after_seq=0&include_needs_review=true",
        headers=onec_headers,
    )
    assert pull_1c.status_code == 200
    pulled = pull_1c.json()["items"]
    pulled_ids = {o["order_guid"] for o in pulled}
    assert str(order1.id) in pulled_ids
    assert str(order2.id) not in pulled_ids
    assert str(order3.id) in pulled_ids
    o3_dto = next(o for o in pulled if o["order_guid"] == str(order3.id))
    assert [it["document_number"] for it in o3_dto["items"]] == ["ТТН-102"]

    # UI stats + фильтр дублей
    stats = (await api_client.get("/api/v1/orders/stats", headers=ui_headers)).json()
    assert stats["duplicates_count"] == 1
    dup_list = (await api_client.get("/api/v1/orders?is_duplicate=true", headers=ui_headers)).json()
    assert [o["id"] for o in dup_list] == [str(order2.id)]

    # Ручное снятие флага дубля возвращает заявку в выдачу 1С
    toggle = await api_client.post(
        f"/api/v1/orders/{order2.id}/duplicate?is_duplicate=false",
        headers=ui_headers,
    )
    assert toggle.status_code == 200
    assert toggle.json()["is_duplicate"] is False
    pull_after = (
        await api_client.get("/api/v1/1c/orders?after_seq=0&include_needs_review=true", headers=onec_headers)
    ).json()["items"]
    assert any(o["order_guid"] == str(order2.id) for o in pull_after)


async def test_min_order_date_filters_after_parsing_and_backfill_marks_existing(
    api_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )

    headers = ["ИНН заказчика", "Номер документа", "Дата отправления", "Грузополучатель", "Адрес разгрузки"]

    # Старый файл (все строки < 01.12.2026) -> отклоняется после парсинга и не идёт в 1С
    att_old = await _add_xlsx_attachment(
        db_session,
        tmp_path / "may_order.xlsx",
        [headers, ["7802300756", "1372", "07.05.2026", "ООО Белдрев", "г. Москва, ул. Тверская, д. 7"]],
    )
    old_order = await process_attachment_to_order(db_session, att_old.id)
    assert old_order.status == "rejected"
    assert any("раньше 01.12.2026" in w for w in old_order.parse_warnings)

    # Смешанный файл (строки до 01.12.2026 и с 01.12.2026+) -> остаются только >= 01.12.2026
    att_mix = await _add_xlsx_attachment(
        db_session,
        tmp_path / "mixed_dates.xlsx",
        [
            headers,
            ["7840498070", "10591", "24.11.2026", "ЛФБ ТД ООО", "г. Москва, ул. Никулинская, д. 35"],
            ["7840498070", "10591", "01.12.2026", "ЛФБ ТД ООО", "г. Москва, ул. Никулинская, д. 35"],
            ["7840498070", "10592", "08.12.2026", "ТД Перекресток", "г. Москва, ул. Тверская, д. 7"],
        ],
    )
    mix_order = await process_attachment_to_order(db_session, att_mix.id)
    assert mix_order.status != "rejected"
    mix_items = (
        await db_session.execute(select(OrderItem).where(OrderItem.order_id == mix_order.id).order_by(OrderItem.line_no))
    ).scalars().all()
    assert [it.departure_date for it in mix_items] == ["01.12.2026", "08.12.2026"]
    assert any("Пропущено строк с датой отправления ранее 01.12.2026: 1" in w for w in mix_order.parse_warnings)

    # Проверка backfill_duplicates_sync на существующей базе
    att_dup = await _add_xlsx_attachment(
        db_session,
        tmp_path / "backfill_dup.xlsx",
        [headers, ["7840498070", "10592", "08.12.2026", "ТД Перекресток", "г. Москва, ул. Тверская, д. 7"]],
    )
    dup_order = await process_attachment_to_order(db_session, att_dup.id)
    assert dup_order.is_duplicate is True
    # Сбросим флаги вручную, чтобы проверить backfill_duplicates_sync с нуля
    dup_order.is_duplicate = False
    dup_order.duplicate_of_order_id = None
    dup_order.duplicate_key = None
    await db_session.commit()

    def _run_backfill(sync_conn):
        return backfill_duplicates_sync(sync_conn)

    marked = await db_session.run_sync(_run_backfill)
    await db_session.commit()
    await db_session.refresh(dup_order)
    assert marked >= 1
    assert dup_order.is_duplicate is True

    # При пустом min_order_date старая дата проходит
    cfg = get_config()
    login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    ui_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    save_ocr = await api_client.put(
        "/api/v1/settings/ocr",
        headers=ui_headers,
        json={"engine": "auto", "dpi": 200, "min_text_chars_per_page": 30, "min_order_date": ""},
    )
    assert save_ocr.status_code == 200
    att_old_ok = await _add_xlsx_attachment(
        db_session,
        tmp_path / "may_order_allowed.xlsx",
        [headers, ["7802300756", "1372-B", "07.05.2026", "ООО Белдрев", "г. Москва, ул. Тверская, д. 7"]],
    )
    old_ok_order = await process_attachment_to_order(db_session, att_old_ok.id)
    assert old_ok_order.status != "rejected"
