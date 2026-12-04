from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.core.security import verify_ui_credentials
from app.models.settings import AppSetting

AUTH_USERS_SETTING_KEY = "auth_users"
VALID_ROLES = ("admin", "users")
_PBKDF2_ITERATIONS = 260_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_s, salt, digest_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        return hmac.compare_digest(dk.hex(), digest_hex)
    except Exception:
        return False


def to_public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(user["id"]),
        "username": str(user["username"]),
        "role": str(user.get("role") or "users"),
        "is_active": bool(user.get("is_active", True)),
        "created_at": str(user.get("created_at") or ""),
    }


def _default_bootstrap_admin() -> dict[str, Any]:
    cfg = get_config()
    return {
        "id": "admin_default",
        "username": cfg.security.ui_username,
        "password_hash": hash_password(cfg.secrets.ui_admin_password),
        "role": "admin",
        "is_active": True,
        "created_at": datetime.now(UTC).isoformat(),
    }


async def _load_stored_users(db: AsyncSession) -> list[dict[str, Any]] | None:
    row = await db.get(AppSetting, AUTH_USERS_SETTING_KEY)
    if not row or not isinstance(row.value, dict):
        return None
    items = row.value.get("users")
    if isinstance(items, list) and len(items) > 0:
        return [dict(u) for u in items if isinstance(u, dict)]
    return None


async def _save_stored_users(db: AsyncSession, users: list[dict[str, Any]]) -> None:
    payload = {"users": users}
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = (
            pg_insert(AppSetting)
            .values(key=AUTH_USERS_SETTING_KEY, value=payload)
            .on_conflict_do_update(
                index_elements=[AppSetting.key],
                set_={"value": payload},
            )
        )
        await db.execute(stmt)
    else:
        existing = await db.get(AppSetting, AUTH_USERS_SETTING_KEY)
        if existing:
            existing.value = payload
        else:
            db.add(AppSetting(key=AUTH_USERS_SETTING_KEY, value=payload))
    await db.flush()


async def _ensure_materialized_users(db: AsyncSession) -> list[dict[str, Any]]:
    stored = await _load_stored_users(db)
    if stored is not None:
        return stored
    boot = [_default_bootstrap_admin()]
    await _save_stored_users(db, boot)
    return boot


async def authenticate_ui_user(
    db: AsyncSession, username: str, password: str
) -> dict[str, Any] | None:
    uname = (username or "").strip()
    if not uname or not password:
        return None

    stored = await _load_stored_users(db)
    if stored is None:
        if verify_ui_credentials(uname, password):
            cfg = get_config()
            return {
                "id": "admin_default",
                "username": cfg.security.ui_username,
                "role": "admin",
                "is_active": True,
            }
        return None

    for user in stored:
        if not user.get("is_active", True):
            continue
        stored_uname = str(user.get("username") or "")
        if hmac.compare_digest(uname.encode("utf-8"), stored_uname.encode("utf-8")):
            if verify_password(password, str(user.get("password_hash") or "")):
                return to_public_user(user)
            return None
    return None


async def list_users(db: AsyncSession) -> list[dict[str, Any]]:
    stored = await _load_stored_users(db)
    if stored is None:
        cfg = get_config()
        return [
            {
                "id": "admin_default",
                "username": cfg.security.ui_username,
                "role": "admin",
                "is_active": True,
                "created_at": "",
            }
        ]
    return [to_public_user(u) for u in stored]


def _validate_role(role: str) -> str:
    clean = (role or "").strip().lower()
    if clean not in VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Недопустимая роль '{role}'. Допустимы: admin, users",
        )
    return clean


def _count_active_admins(users: list[dict[str, Any]]) -> int:
    return sum(1 for u in users if u.get("role") == "admin" and u.get("is_active", True))


async def change_own_credentials(
    db: AsyncSession,
    *,
    current_username: str,
    current_password: str,
    new_username: str | None = None,
    new_password: str | None = None,
) -> dict[str, Any]:
    users = await _ensure_materialized_users(db)
    target = next((u for u in users if u.get("username") == current_username), None)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Текущая учётная запись не найдена",
        )
    if not verify_password(current_password, str(target.get("password_hash") or "")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неверный текущий пароль",
        )

    clean_new_user = (new_username or "").strip()
    if clean_new_user and clean_new_user != current_username:
        if len(clean_new_user) < 2 or len(clean_new_user) > 64:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Логин должен быть длиной от 2 до 64 символов",
            )
        if any(
            u["id"] != target["id"] and str(u["username"]).lower() == clean_new_user.lower()
            for u in users
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Пользователь с логином '{clean_new_user}' уже существует",
            )
        target["username"] = clean_new_user

    if new_password is not None and new_password != "":
        if len(new_password) < 4:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Новый пароль должен быть не короче 4 символов",
            )
        target["password_hash"] = hash_password(new_password)

    await _save_stored_users(db, users)
    await db.commit()
    return to_public_user(target)


async def create_user(
    db: AsyncSession,
    *,
    username: str,
    password: str,
    role: str = "users",
) -> dict[str, Any]:
    clean_uname = (username or "").strip()
    if len(clean_uname) < 2 or len(clean_uname) > 64:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Логин должен быть длиной от 2 до 64 символов",
        )
    if len(password or "") < 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пароль должен быть не короче 4 символов",
        )
    clean_role = _validate_role(role)

    users = await _ensure_materialized_users(db)
    if any(str(u["username"]).lower() == clean_uname.lower() for u in users):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Пользователь с логином '{clean_uname}' уже существует",
        )

    new_user = {
        "id": f"usr_{uuid.uuid4().hex[:10]}",
        "username": clean_uname,
        "password_hash": hash_password(password),
        "role": clean_role,
        "is_active": True,
        "created_at": datetime.now(UTC).isoformat(),
    }
    users.append(new_user)
    await _save_stored_users(db, users)
    await db.commit()
    return to_public_user(new_user)


async def update_user(
    db: AsyncSession,
    user_id: str,
    *,
    username: str | None = None,
    password: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any]:
    users = await _ensure_materialized_users(db)
    target = next((u for u in users if u.get("id") == user_id), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден")

    if username is not None and username.strip():
        clean_uname = username.strip()
        if len(clean_uname) < 2 or len(clean_uname) > 64:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Логин должен быть длиной от 2 до 64 символов",
            )
        if any(
            u["id"] != target["id"] and str(u["username"]).lower() == clean_uname.lower()
            for u in users
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Пользователь с логином '{clean_uname}' уже существует",
            )
        target["username"] = clean_uname

    if password is not None and password != "":
        if len(password) < 4:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Пароль должен быть не короче 4 символов",
            )
        target["password_hash"] = hash_password(password)

    new_role = _validate_role(role) if role is not None else str(target.get("role") or "users")
    new_active = bool(is_active) if is_active is not None else bool(target.get("is_active", True))

    was_active_admin = target.get("role") == "admin" and target.get("is_active", True)
    will_be_active_admin = new_role == "admin" and new_active
    if was_active_admin and not will_be_active_admin and _count_active_admins(users) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя отключить или понизить последнего активного администратора",
        )

    target["role"] = new_role
    target["is_active"] = new_active
    await _save_stored_users(db, users)
    await db.commit()
    return to_public_user(target)


async def delete_user(db: AsyncSession, user_id: str, *, actor_username: str) -> None:
    users = await _ensure_materialized_users(db)
    target = next((u for u in users if u.get("id") == user_id), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден")
    if target.get("username") == actor_username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить собственную учётную запись",
        )
    if target.get("role") == "admin" and target.get("is_active", True) and _count_active_admins(users) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить последнего активного администратора",
        )
    users = [u for u in users if u.get("id") != user_id]
    await _save_stored_users(db, users)
    await db.commit()
