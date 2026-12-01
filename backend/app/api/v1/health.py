from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.settings import WorkerHeartbeat
from app.schemas.common import HealthResponse
from app.services.address.dadata_client import get_today_usage

router = APIRouter(tags=["Состояние системы"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Состояние сервисов и БД",
    description="Проверяет доступность PostgreSQL, время последнего отклика воркеров (`imap_ingestor`, `parser_worker`) и суточный счётчик обращений к DaData.",
)
async def health(db: AsyncSession = Depends(get_db)) -> HealthResponse:
    db_status = "ok"
    workers: list[dict] = []
    usage: dict[str, int] = {"suggest_count": 0, "clean_count": 0, "total": 0}
    try:
        await db.execute(text("SELECT 1"))
        hbs = (await db.execute(select(WorkerHeartbeat))).scalars().all()
        workers = [
            {
                "worker_name": hb.worker_name,
                "status": hb.status,
                "last_seen_at": hb.last_seen_at.isoformat() if hb.last_seen_at else None,
                "details": hb.details,
            }
            for hb in hbs
        ]
        usage = await get_today_usage(db)
    except Exception as exc:
        db_status = f"error: {exc}"

    return HealthResponse(
        status="ok" if db_status == "ok" else "degraded",
        database=db_status,
        workers=workers,
        dadata_usage=usage,
    )
