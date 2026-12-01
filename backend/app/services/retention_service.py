from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.models.job import ProcessingJob
from app.models.mail import Attachment, EmailMessage
from app.models.order import Order
from app.services.settings_service import get_setting_group

logger = logging.getLogger(__name__)


def _unlink_safe(paths: list[str], storage_root: Path) -> int:
    deleted = 0
    root_resolved = storage_root.resolve()
    for raw_path in set(paths):
        if not raw_path:
            continue
        try:
            p = Path(raw_path).resolve()
            if not p.is_relative_to(root_resolved):
                continue
            if p.is_file():
                p.unlink(missing_ok=True)
                deleted += 1
        except Exception as exc:
            logger.warning("Failed to remove expired storage file %s: %s", raw_path, exc)
    return deleted


async def cleanup_expired_orders(
    db: AsyncSession,
    *,
    force: bool = False,
    batch_limit: int = 500,
) -> dict[str, Any]:
    """Удаляет заявки (и связанные вложения/письма/файлы) старше retention_days.

    Кэш адресов (address_cache) и профили парсинга (parsing_profiles) сохраняются.
    """
    cfg_group = await get_setting_group(db, "retention")
    enabled = bool(cfg_group.get("enabled", True))
    retention_days = max(1, int(cfg_group.get("retention_days", 14)))
    delete_statuses = [str(s) for s in (cfg_group.get("delete_statuses") or []) if s]

    if not enabled and not force:
        return {
            "enabled": False,
            "retention_days": retention_days,
            "deleted_orders": 0,
            "deleted_attachments": 0,
            "deleted_emails": 0,
            "deleted_files": 0,
            "skipped": True,
        }

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)

    stmt = select(Order.id, Order.attachment_id).where(Order.created_at < cutoff)
    if delete_statuses:
        stmt = stmt.where(Order.status.in_(delete_statuses))
    stmt = stmt.order_by(Order.created_at.asc()).limit(batch_limit)

    expired_rows = (await db.execute(stmt)).all()
    if not expired_rows:
        return {
            "enabled": enabled,
            "retention_days": retention_days,
            "cutoff": cutoff.isoformat(),
            "deleted_orders": 0,
            "deleted_attachments": 0,
            "deleted_emails": 0,
            "deleted_files": 0,
            "skipped": False,
        }

    order_ids: list[UUID] = [r[0] for r in expired_rows]
    candidate_att_ids: list[UUID] = list({r[1] for r in expired_rows if r[1]})

    await db.execute(delete(Order).where(Order.id.in_(order_ids)))
    await db.flush()

    paths_to_unlink: list[str] = []
    deleted_attachments = 0
    candidate_email_ids: set[UUID] = set()

    if candidate_att_ids:
        orphan_atts = (
            await db.execute(
                select(Attachment).where(
                    Attachment.id.in_(candidate_att_ids),
                    ~exists().where(Order.attachment_id == Attachment.id),
                    ~exists().where(
                        ProcessingJob.attachment_id == Attachment.id,
                        ProcessingJob.status.in_(["pending", "processing"]),
                    ),
                )
            )
        ).scalars().all()
        orphan_att_ids = [a.id for a in orphan_atts]
        for a in orphan_atts:
            if a.storage_path:
                paths_to_unlink.append(a.storage_path)
            if a.email_id:
                candidate_email_ids.add(a.email_id)
        if orphan_att_ids:
            await db.execute(delete(Attachment).where(Attachment.id.in_(orphan_att_ids)))
            deleted_attachments = len(orphan_att_ids)
            await db.flush()

    deleted_emails = 0
    if candidate_email_ids:
        orphan_emails = (
            await db.execute(
                select(EmailMessage).where(
                    EmailMessage.id.in_(list(candidate_email_ids)),
                    EmailMessage.created_at < cutoff,
                    ~exists().where(Attachment.email_id == EmailMessage.id),
                )
            )
        ).scalars().all()
        orphan_email_ids = [em.id for em in orphan_emails]
        for em in orphan_emails:
            if em.raw_eml_path:
                paths_to_unlink.append(em.raw_eml_path)
        if orphan_email_ids:
            await db.execute(delete(EmailMessage).where(EmailMessage.id.in_(orphan_email_ids)))
            deleted_emails = len(orphan_email_ids)

    await db.commit()

    storage_root = Path(get_config().app.storage_dir)
    deleted_files = _unlink_safe(paths_to_unlink, storage_root)
    logger.info(
        "Retention cleanup (< %s, %dd): orders=%d, attachments=%d, emails=%d, files=%d",
        cutoff.isoformat(),
        retention_days,
        len(order_ids),
        deleted_attachments,
        deleted_emails,
        deleted_files,
    )
    return {
        "enabled": enabled,
        "retention_days": retention_days,
        "cutoff": cutoff.isoformat(),
        "deleted_orders": len(order_ids),
        "deleted_attachments": deleted_attachments,
        "deleted_emails": deleted_emails,
        "deleted_files": deleted_files,
        "skipped": False,
    }
