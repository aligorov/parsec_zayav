from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_ui_user
from app.core.database import get_db
from app.models.profile import ParsingProfile
from app.schemas.profiles import ParsingProfileIn, ParsingProfileOut

router = APIRouter(
    prefix="/profiles", tags=["Профили таблиц"], dependencies=[Depends(get_current_ui_user)]
)


@router.get("", response_model=list[ParsingProfileOut], summary="Список профилей таблиц", description="Возвращает сохранённые правила маппинга колонок для входящих Excel/PDF.")
async def list_profiles(db: AsyncSession = Depends(get_db)) -> list[ParsingProfileOut]:
    rows = (
        await db.execute(select(ParsingProfile).order_by(ParsingProfile.updated_at.desc()))
    ).scalars().all()
    return [ParsingProfileOut.model_validate(r) for r in rows]


@router.post("", response_model=ParsingProfileOut, status_code=status.HTTP_201_CREATED, summary="Создать или обновить профиль таблицы")
async def create_profile(
    payload: ParsingProfileIn, db: AsyncSession = Depends(get_db)
) -> ParsingProfileOut:
    existing = (
        await db.execute(
            select(ParsingProfile).where(
                ParsingProfile.header_hash == payload.header_hash,
                ParsingProfile.sender_domain == payload.sender_domain,
            )
        )
    ).scalar_one_or_none()
    if existing:
        existing.name = payload.name
        existing.raw_headers = payload.raw_headers
        existing.column_map = payload.column_map
        existing.is_active = payload.is_active
        await db.commit()
        await db.refresh(existing)
        return ParsingProfileOut.model_validate(existing)

    prof = ParsingProfile(**payload.model_dump())
    db.add(prof)
    await db.commit()
    await db.refresh(prof)
    return ParsingProfileOut.model_validate(prof)


@router.delete("/{profile_id}", summary="Удалить профиль таблицы")
async def delete_profile(profile_id: UUID, db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    prof = await db.get(ParsingProfile, profile_id)
    if not prof:
        raise HTTPException(status_code=404, detail="Профиль не найден")
    await db.delete(prof)
    await db.commit()
    return {"status": "deleted"}
