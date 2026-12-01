from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.core.database import get_session_factory
from app.core.logging import configure_logging
from app.models.job import ProcessingJob
from app.services.order_service import process_attachment_to_order
from app.services.retention_service import cleanup_expired_orders
from app.workers.common import listen_pg_channels, update_heartbeat

logger = logging.getLogger(__name__)
WORKER_ID = f"parser-{os.getpid()}"


async def _reclaim_stale_jobs(db: AsyncSession, stale_minutes: int) -> None:
    cutoff = datetime.now(UTC) - timedelta(minutes=stale_minutes)
    await db.execute(
        text(
            """
            UPDATE processing_jobs
            SET status = CASE WHEN attempts >= max_attempts THEN 'quarantine' ELSE 'pending' END,
                locked_by = NULL,
                locked_at = NULL,
                last_error = COALESCE(last_error, 'Worker lock expired (reclaimed)'),
                updated_at = now()
            WHERE status = 'processing' AND locked_at < :cutoff
            """
        ),
        {"cutoff": cutoff},
    )
    await db.commit()


async def process_next_job() -> bool:
    """Атомарно захватывает одну задачу через SELECT ... FOR UPDATE SKIP LOCKED."""
    cfg = get_config()
    factory = get_session_factory()

    job_id: UUID | None = None
    attachment_id: UUID | None = None
    attempts = 0
    max_attempts = cfg.workers.max_job_attempts

    async with factory() as db:
        await _reclaim_stale_jobs(db, cfg.workers.stale_lock_minutes)

        row = (
            await db.execute(
                text(
                    """
                    SELECT id, attachment_id, attempts, max_attempts
                    FROM processing_jobs
                    WHERE status = 'pending'
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
            )
        ).first()

        if not row:
            await update_heartbeat(db, "parser_worker", "idle", {"worker_id": WORKER_ID})
            return False

        job_id, attachment_id, attempts, max_attempts = row[0], row[1], row[2], row[3]
        await db.execute(
            text(
                """
                UPDATE processing_jobs
                SET status = 'processing',
                    attempts = attempts + 1,
                    locked_by = :wid,
                    locked_at = now(),
                    updated_at = now()
                WHERE id = :jid
                """
            ),
            {"wid": WORKER_ID, "jid": job_id},
        )
        await db.commit()

    # Execute heavy parsing / OCR outside lock transaction, then finalize status
    async with factory() as db:
        try:
            await update_heartbeat(
                db,
                "parser_worker",
                "processing",
                {"worker_id": WORKER_ID, "job_id": str(job_id)},
            )
            assert attachment_id is not None
            order = await process_attachment_to_order(db, attachment_id)
            job = await db.get(ProcessingJob, job_id)
            if job:
                job.status = "done"
                job.locked_by = None
                job.locked_at = None
                job.last_error = None
                await db.commit()
            try:
                await cleanup_expired_orders(db)
            except Exception as cleanup_exc:
                logger.warning("Post-job retention cleanup warning: %s", cleanup_exc)
            logger.info("Job %s completed -> Order %s (%s)", job_id, order.id, order.status)
            return True
        except Exception as exc:
            logger.exception("Job %s failed", job_id)
            await db.rollback()
            job = await db.get(ProcessingJob, job_id)
            if job:
                next_status = "quarantine" if (attempts + 1) >= max_attempts else "pending"
                job.status = next_status
                job.locked_by = None
                job.locked_at = None
                job.last_error = str(exc)[:2000]
                await db.commit()
                if next_status == "quarantine":
                    logger.error("Job %s moved to QUARANTINE after %d attempts", job_id, attempts + 1)
            return True


async def run_parser_worker() -> None:
    cfg = get_config()
    configure_logging(cfg.app.log_level)
    logger.info("Starting Parser & OCR worker (%s)", WORKER_ID)

    wakeup = asyncio.Event()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    listener_task = asyncio.create_task(
        listen_pg_channels(["jobs_available", "settings_changed"], wakeup, stop)
    )
    last_sweep = 0.0
    sweep_interval = 3600.0
    try:
        while not stop.is_set():
            had_work = await process_next_job()
            if had_work:
                continue
            now_mono = asyncio.get_running_loop().time()
            if (now_mono - last_sweep) >= sweep_interval:
                last_sweep = now_mono
                try:
                    async with get_session_factory()() as sweep_db:
                        await cleanup_expired_orders(sweep_db)
                except Exception as exc:
                    logger.warning("Idle retention sweep error: %s", exc)
            wakeup.clear()
            try:
                await asyncio.wait_for(wakeup.wait(), timeout=cfg.workers.job_poll_sec)
            except TimeoutError:
                pass
    finally:
        stop.set()
        listener_task.cancel()


if __name__ == "__main__":
    asyncio.run(run_parser_worker())
