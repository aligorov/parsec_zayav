"""Normalize existing order_items.temperature_regime values to '+2 +4' / '-18'

Revision ID: 0005_normalize_temperature_regime
Revises: 0004_refresh_address_cache
Create Date: 2026-12-02 13:15:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.parsers.temperature import normalize_temperature_regime

revision: str = "0005_norm_temp_regime"
down_revision: Union[str, None] = "0004_refresh_address_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, temperature_regime FROM order_items WHERE temperature_regime IS NOT NULL")
    ).fetchall()
    for row_id, raw_temp in rows:
        norm = normalize_temperature_regime(raw_temp)
        if norm != raw_temp:
            bind.execute(
                sa.text("UPDATE order_items SET temperature_regime = :norm WHERE id = :id"),
                {"norm": norm, "id": row_id},
            )


def downgrade() -> None:
    pass
