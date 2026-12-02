from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID

import openpyxl
import pytest
from httpx import AsyncClient
from openapi_spec_validator import validate

from app.core.config import get_config


def _collect_invalid_openapi30_nodes(node: Any, path: str = "") -> list[str]:
    issues: list[str] = []
    if isinstance(node, dict):
        if node.get("type") == "null":
            issues.append(f"{path}.type == 'null'")
        if isinstance(node.get("type"), list):
            issues.append(f"{path}.type is list")
        if "const" in node:
            issues.append(f"{path} has 'const'")
        for k, v in node.items():
            issues.extend(_collect_invalid_openapi30_nodes(v, f"{path}.{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            issues.extend(_collect_invalid_openapi30_nodes(v, f"{path}[{i}]"))
    return issues


async def test_openapi_is_valid_302_without_anyof_null(api_client: AsyncClient):
    resp = await api_client.get("/openapi.json")
    assert resp.status_code == 200
    spec = resp.json()

    assert spec["openapi"] == "3.0.2"
    assert _collect_invalid_openapi30_nodes(spec) == []
    validate(spec)


async def test_1c_cursor_pull_late_review_and_ack_roundtrip(
    api_client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )
    cfg = get_config()
    ui_headers = {}

    # 1. Login Web UI
    login_resp = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    ui_headers["Authorization"] = f"Bearer {token}"

    # 2. Upload XLSX synchronously (unresolved address -> starts as needs_review)
    xlsx_path = tmp_path / "client_order.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Заказ № 1C-101 от 01.12.2026 ИНН 7709998877"])
    ws.append(["Адрес доставки: г. Москва, ул. Новый Арбат, д. 21"])
    ws.append(["Артикул", "Наименование", "Количество", "Ед."])
    ws.append(["SKU-1", "Щит распределительный ЩРН-12", "4", "шт"])
    wb.save(str(xlsx_path))

    with xlsx_path.open("rb") as f:
        up_resp = await api_client.post(
            "/api/v1/orders/upload?process_now=true",
            files={"file": ("client_order.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=ui_headers,
        )
    assert up_resp.status_code == 201
    order_id = up_resp.json()["order_id"]

    # 3. Before approval, 1C pull (include_needs_review=false) returns empty
    onec_headers = {"X-API-Key": cfg.secrets.onec_api_key}
    pull0 = await api_client.get("/api/v1/1c/orders?after_seq=0", headers=onec_headers)
    assert pull0.status_code == 200
    assert pull0.json()["items"] == []

    # Unauthorized 1C request is rejected
    unauth = await api_client.get("/api/v1/1c/orders?after_seq=0")
    assert unauth.status_code == 401

    # 4. Operator approves order & caches FIAS address
    rev_resp = await api_client.patch(
        f"/api/v1/orders/{order_id}/review",
        headers=ui_headers,
        json={
            "order_number": "1C-101",
            "order_date": "01.12.2026",
            "counterparty_inn": "7709998877",
            "counterparty_name": "ООО Тест",
            "normalized_address": "119019, г Москва, ул Новый Арбат, д 21",
            "fias_id": "22222222-2222-2222-2222-222222222222",
            "postal_code": "119019",
            "fias_details": {
                "city": "Москва",
                "city_type": "г",
                "city_fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
                "street": "Новый Арбат",
                "street_type": "ул",
                "street_fias_id": "33333333-3333-3333-3333-333333333333",
                "house": "21",
                "house_fias_id": "22222222-2222-2222-2222-222222222222",
            },
            "approve_for_1c": True,
            "remember_in_cache": True,
        },
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "ready_for_1c"

    # 5. Now 1C pulls the order and gets ready-made БСП JSON!
    pull1 = await api_client.get("/api/v1/1c/orders?after_seq=0", headers=onec_headers)
    assert pull1.status_code == 200
    data = pull1.json()
    assert len(data["items"]) == 1
    dto = data["items"][0]
    assert dto["id"] == order_id
    assert dto["order_guid"] == order_id
    assert dto["bsp_address"]["ZIPcode"] == "119019"
    assert dto["bsp_address"]["streetId"] == "33333333-3333-3333-3333-333333333333"
    assert dto["bsp_address"]["houseId"] == "22222222-2222-2222-2222-222222222222"
    assert len(dto["items"]) == 1
    assert dto["items"][0]["id"] == dto["items"][0]["row_guid"]
    UUID(dto["items"][0]["row_guid"])

    # 6. 1C acknowledges import
    ack_resp = await api_client.post(
        "/api/v1/1c/orders/ack",
        headers=onec_headers,
        json={
            "results": [
                {
                    "order_id": order_id,
                    "status": "imported",
                    "external_1c_guid": "abc-1c-guid-001",
                    "external_1c_number": "ЗК-00001",
                }
            ]
        },
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["imported"] == 1

    # 7. Order is no longer returned by 1C cursor pull
    pull2 = await api_client.get("/api/v1/1c/orders?after_seq=0", headers=onec_headers)
    assert pull2.status_code == 200
    assert pull2.json()["items"] == []


async def test_settings_dadata_keys_and_suggest_priority(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    cfg = get_config()
    login_resp = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    # 1. Сохраняем ключи DaData через API настроек — в GET секреты маскируются
    save_resp = await api_client.put(
        "/api/v1/settings/address",
        headers=headers,
        json={
            "dadata_mode": "clean_auto",
            "dadata_daily_limit": 5000,
            "prefer_dadata": True,
            "dadata_api_key": "ui-api-key-123",
            "dadata_secret_key": "ui-secret-key-456",
            "use_fias_public_api": True,
        },
    )
    assert save_resp.status_code == 200
    body = save_resp.json()
    assert body["dadata_api_key"] is None
    assert body["dadata_secret_key"] is None
    assert body["dadata_api_key_configured"] is True
    assert body["dadata_secret_key_configured"] is True
    assert body["prefer_dadata"] is True

    get_resp = await api_client.get("/api/v1/settings", headers=headers)
    assert get_resp.status_code == 200
    secrets_status = get_resp.json()["secrets_status"]
    assert secrets_status["dadata_api_key"] is True
    assert secrets_status["dadata_secret_key"] is True

    # 2. Тест подключения DaData
    monkeypatch.setattr(
        "app.api.v1.settings.probe_dadata_connection",
        AsyncMock(
            return_value={
                "ok": True,
                "suggest_ok": True,
                "clean_ok": True,
                "secret_key_configured": True,
                "sample_suggest": "г. Москва, ул. Тверская, д. 7",
                "sample_clean": "г. Москва, ул. Тверская, д. 7",
                "error": None,
            }
        ),
    )
    probe_resp = await api_client.post("/api/v1/settings/dadata/test", headers=headers)
    assert probe_resp.status_code == 200
    assert probe_resp.json()["ok"] is True

    # 3. /addresses/suggest отдаёт приоритет DaData перед ФИАС ФНС
    mock_dd_suggest = AsyncMock(
        return_value=[
            {
                "value": "г. Москва, ул. Никулинская, д. 35 стр. 1",
                "short_value": "г. Москва, ул. Никулинская, д. 35 стр. 1",
                "fias_id": "11111111-1111-1111-1111-111111111111",
                "postal_code": "119361",
                "oktmo": "45328000",
                "okato": "45268595000",
                "fias_details": {"city": "Москва", "street": "Никулинская", "house": "35"},
            }
        ]
    )
    mock_fias_suggest = AsyncMock(return_value=[])
    monkeypatch.setattr("app.api.v1.addresses.suggest_addresses", mock_dd_suggest)
    monkeypatch.setattr("app.api.v1.addresses.suggest_via_fias_public", mock_fias_suggest)

    sug_resp = await api_client.get(
        "/api/v1/addresses/suggest?q=Никулинская 35&count=5",
        headers=headers,
    )
    assert sug_resp.status_code == 200
    items = sug_resp.json()
    assert len(items) == 1
    assert items[0]["source"] == "dadata_suggest"
    assert items[0]["value"] == "г. Москва, ул. Никулинская, д. 35 стр. 1"
    mock_dd_suggest.assert_awaited_once()

    # 4. Очистка сохранённых в БД ключей DaData
    clr_resp = await api_client.put(
        "/api/v1/settings/address",
        headers=headers,
        json={"dadata_mode": "suggest_ui_only", "clear_dadata_keys": True},
    )
    assert clr_resp.status_code == 200
    assert clr_resp.json()["dadata_api_key_configured"] is False
    assert clr_resp.json()["dadata_secret_key_configured"] is False
