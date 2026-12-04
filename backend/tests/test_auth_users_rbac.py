from __future__ import annotations

import pytest

from app.core.config import get_config


@pytest.mark.asyncio
async def test_change_credentials_and_users_readonly_role(api_client):
    cfg = get_config()

    # 1. Вход стандартным админом
    r_login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert r_login.status_code == 200
    assert r_login.json()["role"] == "admin"
    admin_headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}

    # 2. Смена логина и пароля администратора
    r_ch = await api_client.put(
        "/api/v1/auth/credentials",
        headers=admin_headers,
        json={
            "current_password": cfg.secrets.ui_admin_password,
            "new_username": "superadmin",
            "new_password": "NewStrongPassword123",
        },
    )
    assert r_ch.status_code == 200
    assert r_ch.json()["username"] == "superadmin"
    assert r_ch.json()["role"] == "admin"
    admin_headers = {"Authorization": f"Bearer {r_ch.json()['access_token']}"}

    # Старый пароль больше не работает
    r_old = await api_client.post(
        "/api/v1/auth/login",
        json={"username": cfg.security.ui_username, "password": cfg.secrets.ui_admin_password},
    )
    assert r_old.status_code == 401

    # Новый логин/пароль работают
    r_new = await api_client.post(
        "/api/v1/auth/login",
        json={"username": "superadmin", "password": "NewStrongPassword123"},
    )
    assert r_new.status_code == 200

    # 3. Создание пользователя с ролью 'users' (только просмотр)
    r_create = await api_client.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={"username": "viewer_1", "password": "ViewerPass123", "role": "users"},
    )
    assert r_create.status_code == 201
    viewer_id = r_create.json()["id"]
    assert r_create.json()["role"] == "users"

    # 4. Вход под ролью 'users'
    r_v_login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": "viewer_1", "password": "ViewerPass123"},
    )
    assert r_v_login.status_code == 200
    assert r_v_login.json()["role"] == "users"
    viewer_headers = {"Authorization": f"Bearer {r_v_login.json()['access_token']}"}

    # Просмотр разрешён (GET)
    assert (await api_client.get("/api/v1/auth/me", headers=viewer_headers)).json() == {
        "username": "viewer_1",
        "role": "users",
    }
    assert (await api_client.get("/api/v1/orders", headers=viewer_headers)).status_code == 200
    assert (await api_client.get("/api/v1/addresses/rc-aliases", headers=viewer_headers)).status_code == 200
    assert (await api_client.get("/api/v1/profiles", headers=viewer_headers)).status_code == 200

    # Изменения и настройки запрещены (403 Forbidden)
    assert (await api_client.get("/api/v1/settings", headers=viewer_headers)).status_code == 403
    assert (await api_client.get("/api/v1/auth/users", headers=viewer_headers)).status_code == 403
    assert (
        await api_client.put("/api/v1/addresses/rc-aliases", headers=viewer_headers, json={"items": []})
    ).status_code == 403
    assert (
        await api_client.post("/api/v1/orders/quarantine/retry", headers=viewer_headers)
    ).status_code == 403
    assert (
        await api_client.post("/api/v1/addresses/test", headers=viewer_headers, json={"raw_address": "Москва"})
    ).status_code == 403

    # 5. Защита от удаления/понижения последнего админа
    users_list = (await api_client.get("/api/v1/auth/users", headers=admin_headers)).json()
    admin_rec = next(u for u in users_list if u["username"] == "superadmin")
    r_demote = await api_client.patch(
        f"/api/v1/auth/users/{admin_rec['id']}",
        headers=admin_headers,
        json={"role": "users"},
    )
    assert r_demote.status_code == 400

    # 6. Админ обновляет и удаляет пользователя 'users'
    r_upd = await api_client.patch(
        f"/api/v1/auth/users/{viewer_id}",
        headers=admin_headers,
        json={"username": "viewer_renamed", "password": "NewViewerPass99"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["username"] == "viewer_renamed"

    r_del = await api_client.delete(f"/api/v1/auth/users/{viewer_id}", headers=admin_headers)
    assert r_del.status_code == 200
