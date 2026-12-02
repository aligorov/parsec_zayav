from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import asyncpg
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.models.settings import WorkerHeartbeat

logger = logging.getLogger(__name__)


async def update_heartbeat(
    db: AsyncSession,
    worker_name: str,
    status: str,
    details: dict[str, Any] | None = None,
) -> None:
    payload = details or {}
    now = datetime.now(UTC)
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = (
            pg_insert(WorkerHeartbeat)
            .values(worker_name=worker_name, status=status, details=payload, last_seen_at=now)
            .on_conflict_do_update(
                index_elements=[WorkerHeartbeat.worker_name],
                set_={"status": status, "details": payload, "last_seen_at": now},
            )
        )
        await db.execute(stmt)
        await db.commit()
    else:
        hb = await db.get(WorkerHeartbeat, worker_name)
        if hb:
            hb.status = status
            hb.details = payload
            hb.last_seen_at = now
        else:
            db.add(WorkerHeartbeat(worker_name=worker_name, status=status, details=payload, last_seen_at=now))
        await db.commit()


async def listen_pg_channels(
    channels: list[str],
    wakeup_event: asyncio.Event,
    stop_event: asyncio.Event,
) -> None:
    """Подписка на PostgreSQL LISTEN/NOTIFY для мгновенной реакции на настройки и новые задачи."""
    cfg = get_config()
    dsn = cfg.asyncpg_dsn
    if not dsn.startswith("postgresql://"):
        return

    while not stop_event.is_set():
        conn: asyncpg.Connection | None = None
        try:
            conn = await asyncpg.connect(dsn)

            def _cb(_conn, _pid, _channel, _payload):
                wakeup_event.set()

            for ch in channels:
                await conn.add_listener(ch, _cb)

            while not stop_event.is_set():
                await asyncio.sleep(5)
                await conn.execute("SELECT 1")
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("PG LISTEN connection error (%s), retrying in 5s", exc)
            await asyncio.sleep(5)
        finally:
            if conn is not None:
                try:
                    await conn.close()
                except Exception:
                    pass
