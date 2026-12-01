from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.dependencies import get_current_ui_user
from app.core.security import (
    UI_COOKIE_NAME,
    create_ui_token,
    verify_ui_credentials,
)
from app.schemas.common import LoginRequest, TokenResponse

router = APIRouter(prefix="/auth", tags=["Авторизация"])


@router.post("/login", response_model=TokenResponse, summary="Вход в Web UI", description="Проверяет логин/пароль администратора и выдаёт JWT-токен (и httpOnly cookie).")
async def login(payload: LoginRequest, response: Response) -> TokenResponse:
    if not verify_ui_credentials(payload.username, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )
    token = create_ui_token(payload.username)
    response.set_cookie(
        key=UI_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 12,
    )
    return TokenResponse(access_token=token, username=payload.username)


@router.post("/logout", summary="Выход из Web UI", description="Удаляет cookie авторизации.")
async def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(UI_COOKIE_NAME)
    return {"status": "ok"}


@router.get("/me", summary="Текущий пользователь", description="Возвращает логин авторизованного оператора.")
async def me(username: str = Depends(get_current_ui_user)) -> dict[str, str]:
    return {"username": username}
