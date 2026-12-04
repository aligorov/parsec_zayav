from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Cookie, Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import (
    UI_COOKIE_NAME,
    hash_api_token,
    verify_onec_api_key,
    verify_ui_token_with_role,
)
from app.models.api_token import ApiToken

bearer_scheme = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


@dataclass
class UIPrincipal:
    username: str
    role: str  # admin | users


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


async def get_current_ui_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    session_cookie: str | None = Cookie(default=None, alias=UI_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> UIPrincipal:
    principal: UIPrincipal | None = None
    bearer_token = (
        credentials.credentials
        if credentials and credentials.scheme.lower() == "bearer"
        else None
    )
    if bearer_token:
        if bearer_token.startswith("gk_tok_"):
            tok = await _verify_db_api_token(db, bearer_token, ("all", "ui"))
            if tok:
                principal = UIPrincipal(username=f"token:{tok.name}", role="admin")
            else:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Неверный или отозванный Bearer-токен",
                )
        else:
            try:
                uname, role = verify_ui_token_with_role(bearer_token)
                principal = UIPrincipal(username=uname, role=role)
            except HTTPException:
                tok = await _verify_db_api_token(db, bearer_token, ("all", "ui"))
                if tok:
                    principal = UIPrincipal(username=f"token:{tok.name}", role="admin")
                else:
                    raise
    elif session_cookie:
        uname, role = verify_ui_token_with_role(session_cookie)
        principal = UIPrincipal(username=uname, role=role)

    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация (Bearer-токен или вход в Web UI)",
        )

    # Роль 'users' (только просмотр): запрещаем любые изменяющие запросы (POST/PUT/PATCH/DELETE), кроме выхода
    if (
        principal.role == "users"
        and request.method.upper() not in ("GET", "HEAD", "OPTIONS")
        and not request.url.path.endswith("/auth/logout")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав: учётная запись с ролью 'users' работает в режиме только просмотра",
        )
    return principal


async def get_current_ui_user(
    principal: UIPrincipal = Depends(get_current_ui_principal),
) -> str:
    return principal.username


async def require_admin_user(
    principal: UIPrincipal = Depends(get_current_ui_principal),
) -> UIPrincipal:
    if principal.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ разрешён только администратору",
        )
    return principal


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
