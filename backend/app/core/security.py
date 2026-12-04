from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import HTTPException, status

from app.core.config import get_config

ALGORITHM = "HS256"
UI_COOKIE_NAME = "gk_session"


def create_ui_token(username: str, role: str = "admin") -> str:
    cfg = get_config()
    now = datetime.now(UTC)
    payload = {
        "sub": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.security.token_ttl_minutes)).timestamp()),
        "scope": "ui_admin",
    }
    return jwt.encode(payload, cfg.secrets.ui_secret_key, algorithm=ALGORITHM)


def verify_ui_token_with_role(token: str) -> tuple[str, str]:
    cfg = get_config()
    try:
        payload = jwt.decode(token, cfg.secrets.ui_secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token",
        ) from exc
    if payload.get("scope") != "ui_admin" or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token scope",
        )
    role = str(payload.get("role") or "admin")
    return str(payload["sub"]), role


def verify_ui_token(token: str) -> str:
    username, _role = verify_ui_token_with_role(token)
    return username


def verify_ui_credentials(username: str, password: str) -> bool:
    cfg = get_config()
    user_ok = hmac.compare_digest(username.encode("utf-8"), cfg.security.ui_username.encode("utf-8"))
    pass_ok = hmac.compare_digest(
        password.encode("utf-8"), cfg.secrets.ui_admin_password.encode("utf-8")
    )
    return user_ok and pass_ok


def verify_onec_api_key(provided_key: str | None) -> bool:
    cfg = get_config()
    expected = cfg.secrets.onec_api_key
    if not expected or not provided_key:
        return False
    return hmac.compare_digest(provided_key.encode("utf-8"), expected.encode("utf-8"))


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_token() -> tuple[str, str, str]:
    """Генерирует персональный Bearer-токен (raw, display_prefix, sha256_hash)."""
    raw = f"gk_tok_{secrets.token_urlsafe(32)}"
    return raw, raw[:16], hash_api_token(raw)
