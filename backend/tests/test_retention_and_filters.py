from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import openpyxl
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.models.address import AddressCache
from app.models.mail import Attachment
from app.models.order import Order, OrderItem
from app.services.retention_service import cleanup_expired_orders


async def _login_headers(api_client: AsyncClient) -> dict[str, str]:
    cfg = get_config()
    resp = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_retention_policy_deletes_expired_on_arrival_and_manual_trigger(
    api_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )
    cfg = get_config()
    ui_headers = await _login_headers(api_client)

    # Проверяем настройку по умолчанию = 14 дней
    st_resp = await api_client.get("/api/v1/settings", headers=ui_headers)
    assert st_resp.status_code == 200
    assert st_resp.json()["retention"]["enabled"] is True
    assert st_resp.json()["retention"]["retention_days"] == 14

    # Создаём файл внутри storage_dir для устаревшей заявки (16 дней назад)
    storage_root = Path(cfg.app.storage_dir)
    old_file = storage_root / "old_expired.xlsx"
    old_file.write_bytes(b"old-content")

    old_att = Attachment(
        filename="old_expired.xlsx",
        detected_format="xlsx",
        sha256="a" * 64,
        file_size=11,
        storage_path=str(old_file),
        source_type="manual_upload",
    )
    db_session.add(old_att)
    await db_session.flush()

    old_time = datetime.now(UTC) - timedelta(days=16)
    old_order = Order(
        sync_seq=1,
        attachment_id=old_att.id,
        status="synced_to_1c",
        order_number="OLD-16D",
        counterparty_inn="7700000001",
        created_at=old_time,
        updated_at=old_time,
    )
    db_session.add(old_order)

    # Свежая заявка (2 дня назад) должна остаться
    fresh_file = storage_root / "fresh_2d.xlsx"
    fresh_file.write_bytes(b"fresh-content")
    fresh_att = Attachment(
        filename="fresh_2d.xlsx",
        detected_format="xlsx",
        sha256="b" * 64,
        file_size=13,
        storage_path=str(fresh_file),
        source_type="manual_upload",
    )
    db_session.add(fresh_att)
    await db_session.flush()

    fresh_time = datetime.now(UTC) - timedelta(days=2)
    fresh_order = Order(
        sync_seq=2,
        attachment_id=fresh_att.id,
        status="synced_to_1c",
        order_number="FRESH-2D",
        counterparty_inn="7700000002",
        created_at=fresh_time,
        updated_at=fresh_time,
    )
    db_session.add(fresh_order)

    # Кэш адресов должен сохраниться
    db_session.add(
        AddressCache(
            canonical_key="г москва ул ленина|h:1|c:|b:|l:|f:",
            raw_sample="г Москва, ул Ленина, 1",
            street_norm="г москва ул ленина",
            house_norm="1",
            normalized_address="г Москва, ул Ленина, д 1",
            confidence=0.95,
            source="manual",
            is_verified=True,
        )
    )
    await db_session.commit()

    # Поступление новой заявки запускает удаление устаревших ("по мере появления")
    new_xlsx = tmp_path / "new_order.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Заказ № NEW-TODAY от 01.12.2026 ИНН 7711223344"])
    ws.append(["Адрес доставки: г. Москва, ул. Тверская, д. 7"])
    wb.save(str(new_xlsx))

    with new_xlsx.open("rb") as f:
        up = await api_client.post(
            "/api/v1/orders/upload?process_now=true",
            files={"file": ("new_order.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=ui_headers,
        )
    assert up.status_code == 201

    remaining_orders = (await db_session.execute(select(Order))).scalars().all()
    remaining_nums = {o.order_number for o in remaining_orders}
    assert "OLD-16D" not in remaining_nums
    assert "FRESH-2D" in remaining_nums
    assert "NEW-TODAY" in remaining_nums
    assert not old_file.exists()
    assert fresh_file.exists()
    assert (await db_session.execute(select(AddressCache))).scalar_one_or_none() is not None

    # Уменьшаем срок хранения до 1 дня и запускаем ручную очистку -> FRESH-2D удаляется
    upd = await api_client.put(
        "/api/v1/settings/retention",
        headers=ui_headers,
        json={"enabled": True, "retention_days": 1, "delete_statuses": ["synced_to_1c"]},
    )
    assert upd.status_code == 200
    clean = await api_client.post("/api/v1/settings/retention/cleanup", headers=ui_headers)
    assert clean.status_code == 200
    assert clean.json()["deleted_orders"] == 1
    assert not fresh_file.exists()


async def test_filters_inn_departure_date_address_and_guids(
    api_client: AsyncClient,
    db_session: AsyncSession,
):
    cfg = get_config()
    ui_headers = await _login_headers(api_client)
    onec_headers = {"X-API-Key": cfg.secrets.onec_api_key}

    att = Attachment(
        filename="batch.xlsx",
        detected_format="xlsx",
        sha256="c" * 64,
        file_size=100,
        storage_path="/tmp/nonexistent",
        source_type="manual_upload",
    )
    db_session.add(att)
    await db_session.flush()

    o1_id = uuid.uuid4()
    i1_id = uuid.uuid4()
    o1 = Order(
        id=o1_id,
        sync_seq=10,
        attachment_id=att.id,
        status="ready_for_1c",
        onec_status="pending",
        order_number="ORD-MSK-1",
        order_date="29.11.2026",
        counterparty_inn="7718908630",
        counterparty_name="ООО Грандо",
        origin_raw_address="Долгопрудный, Промышленный проезд, 14",
        origin_normalized_address="Московская область, г. Долгопрудный, пр-д Промышленный, д. 14",
        raw_address="Рябиновая, 47, стр. 2",
        normalized_address="г. Москва, ул. Рябиновая, д. 47, к. 2",
        address_confidence=0.94,
        address_source="fias_public",
        items=[
            OrderItem(
                id=i1_id,
                line_no=1,
                customer_inn="7718908630",
                document_number="ORD-MSK-1",
                departure_date="29.11.2026",
                consignee="ООО Грандо",
                origin_normalized_address="Московская область, г. Долгопрудный, пр-д Промышленный, д. 14",
                normalized_address="г. Москва, ул. Рябиновая, д. 47, к. 2",
                name="Рейс 1",
            )
        ],
    )

    o2_id = uuid.uuid4()
    i2_id = uuid.uuid4()
    o2 = Order(
        id=o2_id,
        sync_seq=11,
        attachment_id=att.id,
        status="ready_for_1c",
        onec_status="pending",
        order_number="ORD-SPB-2",
        order_date="05.12.2026",
        counterparty_inn="7841482147",
        counterparty_name="ООО Останкино",
        origin_raw_address="Санкт-Петербург, Шушары",
        origin_normalized_address="г. Санкт-Петербург, п. Шушары, Московское шоссе, д. 145",
        raw_address="Вологодская область, г. Харовск, ул. Кубенская, д. 1",
        normalized_address="Вологодская область, г. Харовск, ул. Кубенская, д. 1",
        address_confidence=0.90,
        address_source="fias_public",
        items=[
            OrderItem(
                id=i2_id,
                line_no=1,
                customer_inn="7841482147",
                document_number="ORD-SPB-2",
                departure_date="05.12.2026",
                consignee="ООО Останкино",
                origin_normalized_address="г. Санкт-Петербург, п. Шушары, Московское шоссе, д. 145",
                normalized_address="Вологодская область, г. Харовск, ул. Кубенская, д. 1",
                name="Рейс 2",
            )
        ],
    )
    db_session.add_all([o1, o2])
    await db_session.commit()

    # 1. Фильтр по ИНН + проверка GUID в /api/v1/orders и /api/v1/1c/orders
    r_inn = await api_client.get("/api/v1/orders?inn=7718908630", headers=ui_headers)
    assert r_inn.status_code == 200
    assert [x["order_guid"] for x in r_inn.json()] == [str(o1_id)]

    r_1c_inn = await api_client.get("/api/v1/1c/orders?after_seq=0&inn=7841482147", headers=onec_headers)
    assert r_1c_inn.status_code == 200
    assert len(r_1c_inn.json()["items"]) == 1
    dto2 = r_1c_inn.json()["items"][0]
    assert dto2["order_guid"] == str(o2_id)
    assert dto2["items"][0]["row_guid"] == str(i2_id)

    # 2. Фильтр по дате отгрузки (в ISO-формате YYYY-MM-DD должен находить ДД.ММ.ГГГГ и диапазон)
    r_dt = await api_client.get("/api/v1/1c/orders?departure_date=2026-11-29", headers=onec_headers)
    assert r_dt.status_code == 200
    assert [x["order_guid"] for x in r_dt.json()["items"]] == [str(o1_id)]

    r_rng = await api_client.get(
        "/api/v1/orders?departure_date_from=2026-12-01&departure_date_to=2026-12-10",
        headers=ui_headers,
    )
    assert r_rng.status_code == 200
    assert [x["order_guid"] for x in r_rng.json()] == [str(o2_id)]

    # 3. Фильтр по адресу (отправления/разгрузки)
    r_orig = await api_client.get("/api/v1/1c/orders?origin_address=Долгопрудный", headers=onec_headers)
    assert [x["order_guid"] for x in r_orig.json()["items"]] == [str(o1_id)]

    r_dest = await api_client.get("/api/v1/orders?dest_address=Харовск", headers=ui_headers)
    assert [x["order_guid"] for x in r_dest.json()] == [str(o2_id)]

    # 4. Фильтрованный экспорт XLSX (стандартные 15 колонок vs +GUID=17 колонок)
    r_xlsx_std = await api_client.get(
        "/api/v1/orders/export-canonical.xlsx?inn=7718908630",
        headers=ui_headers,
    )
    wb_std = openpyxl.load_workbook(io.BytesIO(r_xlsx_std.content))
    assert wb_std.active.max_column == 15
    assert wb_std.active.max_row == 3

    r_xlsx_guid = await api_client.get(
        "/api/v1/orders/export-canonical.xlsx?inn=7718908630&include_guids=true",
        headers=ui_headers,
    )
    wb_guid = openpyxl.load_workbook(io.BytesIO(r_xlsx_guid.content))
    ws_guid = wb_guid.active
    assert ws_guid.max_column == 17
    assert ws_guid.cell(3, 16).value == str(o1_id)
    assert ws_guid.cell(3, 17).value == str(i1_id)

    # 5. Фильтр по order_guid и row_guid
    r_oguid = await api_client.get(f"/api/v1/1c/orders?order_guid={o1_id}", headers=onec_headers)
    assert r_oguid.status_code == 200
    assert [x["order_guid"] for x in r_oguid.json()["items"]] == [str(o1_id)]

    r_rguid = await api_client.get(f"/api/v1/orders?row_guid={i2_id}", headers=ui_headers)
    assert r_rguid.status_code == 200
    assert [x["order_guid"] for x in r_rguid.json()] == [str(o2_id)]

    # 6. Многострочный файл (несколько рейсов в одном Order): построчная фильтрация в 1C, экспортах и /orders/items
    i3_id = uuid.uuid4()
    i4_id = uuid.uuid4()
    o3_id = uuid.uuid4()
    o3 = Order(
        id=o3_id,
        sync_seq=12,
        attachment_id=att.id,
        status="needs_review",
        onec_status="pending",
        order_number="5672",
        order_date="30.11.2025",
        counterparty_inn="7730248208",
        counterparty_name="ООО Транс",
        origin_normalized_address="Московская обл., г.о. Долгопрудный, г. Долгопрудный, пр-д Промышленный, д. 14",
        normalized_address="г. Санкт-Петербург, вн.тер.г. п. Шушары, ш. Московское, д. 145 стр. 1",
        address_confidence=0.94,
        address_source="fias_public",
        items=[
            OrderItem(
                id=i3_id,
                line_no=1,
                customer_inn="7730248208",
                document_number="5672",
                departure_date="30.11.2025",
                origin_normalized_address="Московская обл., г.о. Долгопрудный, г. Долгопрудный, пр-д Промышленный, д. 14",
                normalized_address="г. Санкт-Петербург, вн.тер.г. п. Шушары, ш. Московское, д. 145 стр. 1",
                name="Рейс 5672",
            ),
            OrderItem(
                id=i4_id,
                line_no=2,
                customer_inn="7730248208",
                document_number="5689",
                departure_date="01.12.2025",
                origin_normalized_address="Московская обл., г.о. Долгопрудный, г. Долгопрудный, пр-д Промышленный, д. 14",
                normalized_address="Ленинградская обл., м.р-н Тосненский, г.п. Фёдоровское, ул. Почтовая, зд. 18А",
                name="Рейс 5689",
            ),
        ],
    )
    db_session.add(o3)
    await db_session.commit()

    # Фильтр в 1С должен отбирать только подходящую строку (i4_id), а не все строки файла
    r_1c_row = await api_client.get(
        "/api/v1/1c/orders?after_seq=11&departure_date=01.12.2025&include_needs_review=true",
        headers=onec_headers,
    )
    assert r_1c_row.status_code == 200
    assert [x["row_guid"] for x in r_1c_row.json()["items"][0]["items"]] == [str(i4_id)]

    # Построчный эндпоинт /api/v1/orders/items отдаёт все строки и фильтрует их построчно
    r_flat_all = await api_client.get(f"/api/v1/orders/items?order_guid={o3_id}", headers=ui_headers)
    assert r_flat_all.status_code == 200
    assert [x["row_guid"] for x in r_flat_all.json()] == [str(i3_id), str(i4_id)]

    r_flat_shushary = await api_client.get("/api/v1/orders/items?dest_address=Шушары", headers=ui_headers)
    assert r_flat_shushary.status_code == 200
    assert [x["row_guid"] for x in r_flat_shushary.json()] == [str(i3_id)]

    # Экспорт XLSX по фильтру даты тоже отдаёт только отфильтрованную строку
    r_xlsx_dt = await api_client.get(
        "/api/v1/orders/export-canonical.xlsx?departure_date=01.12.2025&include_guids=true",
        headers=ui_headers,
    )
    wb_dt = openpyxl.load_workbook(io.BytesIO(r_xlsx_dt.content))
    ws_dt = wb_dt.active
    assert ws_dt.max_row == 3
    assert ws_dt.cell(3, 17).value == str(i4_id)


async def test_imap_security_modes_password_and_russian_openapi(
    api_client: AsyncClient,
    db_session: AsyncSession,
):
    from app.services.settings_service import resolve_imap_password

    ui_headers = await _login_headers(api_client)
    save_resp = await api_client.put(
        "/api/v1/settings/imap",
        headers=ui_headers,
        json={
            "enabled": True,
            "host": "imap.company.ru",
            "port": 143,
            "security_mode": "starttls",
            "use_ssl": False,
            "username": "zayavka@company.ru",
            "password": "my_secret_app_password",
            "folder": "INBOX",
            "mark_seen": True,
            "poll_interval_sec": 45,
            "allowed_senders": ["partner.ru"],
        },
    )
    assert save_resp.status_code == 200
    body = save_resp.json()
    assert body["security_mode"] == "starttls"
    assert body["port"] == 143
    assert body["password"] is None
    assert body["password_configured"] is True

    # Пароль расшифровывается внутри бэкенда для worker'а и не отдаётся в GET /settings
    assert await resolve_imap_password(db_session) == "my_secret_app_password"
    get_resp = await api_client.get("/api/v1/settings", headers=ui_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["imap"]["password"] is None
    assert get_resp.json()["imap"]["password_configured"] is True
    assert get_resp.json()["secrets_status"]["imap_password"] is True

    # OpenAPI спецификация документирована на русском
    spec = (await api_client.get("/openapi.json")).json()
    tag_names = [t["name"] for t in spec.get("tags", [])]
    assert "Интеграция с 1С" in tag_names
    assert "Настройки" in tag_names
    assert "GUID" in spec["paths"]["/api/v1/1c/orders"]["get"]["summary"]


async def test_create_use_and_revoke_bearer_tokens_in_settings(api_client: AsyncClient):
    ui_headers = await _login_headers(api_client)

    # 1. Создаём Bearer-токен со scope=all прямо из API настроек
    c_resp = await api_client.post(
        "/api/v1/settings/tokens",
        headers=ui_headers,
        json={"name": "Интеграция 1С Тест", "scope": "all", "expires_days": 30},
    )
    assert c_resp.status_code == 201
    created = c_resp.json()
    raw_token = created["token"]
    token_id = created["id"]
    assert raw_token.startswith("gk_tok_")
    assert created["token_prefix"] == raw_token[:16]

    # 2. Список токенов возвращает только префикс без секрета
    l_resp = await api_client.get("/api/v1/settings/tokens", headers=ui_headers)
    assert l_resp.status_code == 200
    assert len(l_resp.json()) == 1
    assert "token" not in l_resp.json()[0]

    # 3. Токен работает как Bearer для UI/orders и для 1C (/api/v1/1c/orders)
    bearer_hdrs = {"Authorization": f"Bearer {raw_token}"}
    assert (await api_client.get("/api/v1/orders", headers=bearer_hdrs)).status_code == 200
    assert (await api_client.get("/api/v1/1c/orders", headers=bearer_hdrs)).status_code == 200
    assert (await api_client.get("/api/v1/1c/orders", headers={"X-API-Key": raw_token})).status_code == 200

    # 4. Токен со scope=1c не допускается к админским настройкам/заявкам UI
    c1c = await api_client.post(
        "/api/v1/settings/tokens",
        headers=ui_headers,
        json={"name": "Только 1С", "scope": "1c"},
    )
    assert c1c.status_code == 201
    tok_1c = c1c.json()["token"]
    assert (await api_client.get("/api/v1/1c/orders", headers={"Authorization": f"Bearer {tok_1c}"})).status_code == 200
    assert (await api_client.get("/api/v1/orders", headers={"Authorization": f"Bearer {tok_1c}"})).status_code == 401

    # 5. Отзыв (удаление) токена немедленно блокирует доступ
    d_resp = await api_client.delete(f"/api/v1/settings/tokens/{token_id}", headers=ui_headers)
    assert d_resp.status_code == 200
    assert (await api_client.get("/api/v1/orders", headers=bearer_hdrs)).status_code == 401
    assert (await api_client.get("/api/v1/1c/orders", headers=bearer_hdrs)).status_code == 401


async def test_orders_list_and_items_after_seq_cursor(
    api_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
):
    from app.models.order import Order as OrderModel

    ui_headers = await _login_headers(api_client)
    att = Attachment(
        filename="cursor_test.xlsx",
        detected_format="xlsx",
        sha256="cursor" + "0" * 58,
        file_size=128,
        storage_path=str(tmp_path / "cursor_test.xlsx"),
        source_type="manual",
    )
    db_session.add(att)
    await db_session.flush()

    created_orders = []
    for seq, dep_dt in ((101, "02.12.2026"), (102, "25.11.2026"), (103, "05.12.2026")):
        o = OrderModel(
            attachment_id=att.id,
            sync_seq=seq,
            status="ready_for_1c",
            order_number=f"CUR-{seq}",
            order_date=dep_dt,
            items=[
                OrderItem(
                    line_no=1,
                    document_number=f"CUR-{seq}",
                    departure_date=dep_dt,
                    raw_address="г. Москва, ул. Тверская, д. 7",
                    name=f"Груз {seq}",
                )
            ],
        )
        db_session.add(o)
        created_orders.append(o)
    await db_session.commit()

    # 1. after_seq=0 + departure_date_from=01.12.2026 -> возвращает по sync_seq ASC [101, 103]
    r1 = await api_client.get(
        "/api/v1/orders?limit=1&departure_date_from=01.12.2026&after_seq=0",
        headers=ui_headers,
    )
    assert r1.status_code == 200
    assert [o["sync_seq"] for o in r1.json()] == [101]

    # 2. after_seq=101 -> возвращает 103 (пропуская 102 с датой 25.11.2026)
    r2 = await api_client.get(
        "/api/v1/orders?limit=100&departure_date_from=01.12.2026&after_seq=101",
        headers=ui_headers,
    )
    assert r2.status_code == 200
    assert [o["sync_seq"] for o in r2.json()] == [103]

    # 3. after_seq=4000 -> пусто, а не первые 100
    r3 = await api_client.get(
        "/api/v1/orders?limit=100&departure_date_from=01.12.2026&after_seq=4000",
        headers=ui_headers,
    )
    assert r3.status_code == 200
    assert r3.json() == []

    # 4. То же для /api/v1/orders/items
    ri = await api_client.get(
        "/api/v1/orders/items?limit=100&departure_date_from=01.12.2026&after_seq=101",
        headers=ui_headers,
    )
    assert ri.status_code == 200
    assert [it["sync_seq"] for it in ri.json()] == [103]
    ri_empty = await api_client.get(
        "/api/v1/orders/items?limit=100&departure_date_from=01.12.2026&after_seq=4000",
        headers=ui_headers,
    )
    assert ri_empty.status_code == 200
    assert ri_empty.json() == []

    # 5. Массовый экспорт с after_seq, limit и is_duplicate=false/true
    exp_csv = await api_client.get(
        "/api/v1/orders/export-canonical.csv?after_seq=101&limit=10&departure_date_from=01.12.2026&is_duplicate=false",
        headers=ui_headers,
    )
    assert exp_csv.status_code == 200
    assert "CUR-103" in exp_csv.content.decode("utf-8-sig")
    assert "CUR-101" not in exp_csv.content.decode("utf-8-sig")

    exp_xlsx_empty = await api_client.get(
        "/api/v1/orders/export-canonical.xlsx?status=duplicate&limit=5",
        headers=ui_headers,
    )
    assert exp_xlsx_empty.status_code == 200
