from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import UIPrincipal, get_current_ui_principal, require_admin_user
from app.core.database import get_db
from app.core.security import UI_COOKIE_NAME, create_ui_token
from app.schemas.common import (
    AuthMeResponse,
    ChangeCredentialsRequest,
    LoginRequest,
    TokenResponse,
    UIUserCreateIn,
    UIUserOut,
    UIUserUpdateIn,
)
from app.services.user_service import (
    authenticate_ui_user,
    change_own_credentials,
    create_user,
    delete_user,
    list_users,
    update_user,
)

router = APIRouter(prefix="/auth", tags=["Авторизация"])


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=UI_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 12,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Вход в Web UI",
    description="Проверяет логин/пароль пользователя (admin или users) и выдаёт JWT-токен (и httpOnly cookie).",
)
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    user = await authenticate_ui_user(db, payload.username, payload.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )
    token = create_ui_token(user["username"], role=user["role"])
    _set_session_cookie(response, token)
    return TokenResponse(access_token=token, username=user["username"], role=user["role"])


@router.post("/logout", summary="Выход из Web UI", description="Удаляет cookie авторизации.")
async def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(UI_COOKIE_NAME)
    return {"status": "ok"}


@router.get(
    "/me",
    response_model=AuthMeResponse,
    summary="Текущий пользователь",
    description="Возвращает логин и роль (admin | users) авторизованного оператора.",
)
async def me(principal: UIPrincipal = Depends(get_current_ui_principal)) -> AuthMeResponse:
    return AuthMeResponse(username=principal.username, role=principal.role)


@router.put(
    "/credentials",
    response_model=TokenResponse,
    summary="Смена собственного логина и/или пароля",
    description="Позволяет текущему администратору изменить свой логин и/или пароль с автоматическим обновлением сессии.",
)
async def update_own_credentials(
    payload: ChangeCredentialsRequest,
    response: Response,
    principal: UIPrincipal = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    updated = await change_own_credentials(
        db,
        current_username=principal.username,
        current_password=payload.current_password,
        new_username=payload.new_username,
        new_password=payload.new_password,
    )
    token = create_ui_token(updated["username"], role=updated["role"])
    _set_session_cookie(response, token)
    return TokenResponse(
        access_token=token,
        username=updated["username"],
        role=updated["role"],
    )


@router.get(
    "/users",
    response_model=list[UIUserOut],
    summary="Список пользователей Web UI",
    description="Возвращает все учётные записи (роли admin и users). Доступно только администратору.",
)
async def get_users(
    _admin: UIPrincipal = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
) -> list[UIUserOut]:
    rows = await list_users(db)
    return [UIUserOut(**r) for r in rows]


@router.post(
    "/users",
    response_model=UIUserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Создать пользователя Web UI",
    description="Создаёт нового пользователя с ролью `users` (только просмотр) или `admin`.",
)
async def add_user(
    payload: UIUserCreateIn,
    _admin: UIPrincipal = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
) -> UIUserOut:
    created = await create_user(
        db,
        username=payload.username,
        password=payload.password,
        role=payload.role,
    )
    return UIUserOut(**created)


@router.patch(
    "/users/{user_id}",
    response_model=UIUserOut,
    summary="Изменить пользователя Web UI",
    description="Меняет логин, пароль, роль (`admin` | `users`) или активность пользователя.",
)
async def edit_user(
    user_id: str,
    payload: UIUserUpdateIn,
    _admin: UIPrincipal = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
) -> UIUserOut:
    updated = await update_user(
        db,
        user_id,
        username=payload.username,
        password=payload.password,
        role=payload.role,
        is_active=payload.is_active,
    )
    return UIUserOut(**updated)


@router.delete(
    "/users/{user_id}",
    summary="Удалить пользователя Web UI",
    description="Удаляет учётную запись (нельзя удалить себя или последнего активного администратора).",
)
async def remove_user(
    user_id: str,
    admin: UIPrincipal = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await delete_user(db, user_id, actor_username=admin.username)
    return {"status": "deleted"}
