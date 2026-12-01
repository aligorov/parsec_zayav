from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Cookie, Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import UI_COOKIE_NAME, hash_api_token, verify_onec_api_key, verify_ui_token
from app.models.api_token import ApiToken

bearer_scheme = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def _verify_db_api_token(
    db: AsyncSession,
    raw_token: str,
    allowed_scopes: tuple[str, ...],
) -> ApiToken | None:
    token_hash = hash_api_token(raw_token)
    row = (
        await db.execute(
            select(ApiToken).where(
                ApiToken.token_hash == token_hash,
                ApiToken.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if not row or row.scope not in allowed_scopes:
        return None
    if row.expires_at is not None:
        exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
        if exp <= datetime.now(UTC):
            return None
    row.last_used_at = datetime.now(UTC)
    await db.flush()
    return row


async def get_current_ui_user(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    session_cookie: str | None = Cookie(default=None, alias=UI_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> str:
    bearer_token = (
        credentials.credentials
        if credentials and credentials.scheme.lower() == "bearer"
        else None
    )
    if bearer_token:
        if bearer_token.startswith("gk_tok_"):
            tok = await _verify_db_api_token(db, bearer_token, ("all", "ui"))
            if tok:
                return f"token:{tok.name}"
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверный или отозванный Bearer-токен",
            )
        try:
            return verify_ui_token(bearer_token)
        except HTTPException:
            tok = await _verify_db_api_token(db, bearer_token, ("all", "ui"))
            if tok:
                return f"token:{tok.name}"
            raise

    if session_cookie:
        return verify_ui_token(session_cookie)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Требуется авторизация (Bearer-токен или вход в Web UI)",
    )


async def require_onec_api_key(
    x_api_key: str | None = Security(api_key_header),
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> str:
    candidate = x_api_key or (credentials.credentials if credentials else None)
    if verify_onec_api_key(candidate):
        return "1c_client"
    if candidate:
        tok = await _verify_db_api_token(db, candidate, ("all", "1c"))
        if tok:
            return f"1c_token:{tok.name}"
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Неверный или отсутствующий ключ 1С / Bearer-токен",
    )
