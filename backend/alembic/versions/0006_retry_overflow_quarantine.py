"""Re-queue quarantined jobs caused by PostgreSQL numeric overflow or varchar truncation

Revision ID: 0006_retry_quarantine
Revises: 0005_norm_temp_regime
Create Date: 2026-12-02 14:40:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_retry_quarantine"
down_revision: Union[str, None] = "0005_norm_temp_regime"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE processing_jobs
            SET status = 'pending',
                attempts = 0,
                locked_by = NULL,
                locked_at = NULL,
                last_error = NULL
            WHERE status = 'quarantine'
              AND (
                last_error LIKE '%numeric field overflow%'
                OR last_error LIKE '%value too long for type character varying%'
              )
            """
        )
    )


def downgrade() -> None:
    pass
