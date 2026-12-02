"""Add duplicate tracking columns, default min_order_date 01.12.2026, and backfill duplicates

Revision ID: 0007_duplicates
Revises: 0006_retry_quarantine
Create Date: 2026-12-02 16:50:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.services.dedup_service import backfill_duplicates_sync

revision: str = "0007_duplicates"
down_revision: Union[str, None] = "0006_retry_quarantine"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "orders",
        sa.Column("duplicate_of_order_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("duplicate_key", sa.String(length=512), nullable=True),
    )
    op.create_index("ix_orders_is_duplicate", "orders", ["is_duplicate"], unique=False)
    op.create_index("ix_orders_duplicate_of_order_id", "orders", ["duplicate_of_order_id"], unique=False)
    op.create_index("ix_orders_duplicate_key", "orders", ["duplicate_key"], unique=False)
    op.create_foreign_key(
        "fk_orders_duplicate_of_order_id",
        "orders",
        "orders",
        ["duplicate_of_order_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "order_items",
        sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "order_items",
        sa.Column("duplicate_of_order_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "order_items",
        sa.Column("duplicate_key", sa.String(length=512), nullable=True),
    )
    op.create_index("ix_order_items_duplicate_key", "order_items", ["duplicate_key"], unique=False)
    op.create_foreign_key(
        "fk_order_items_duplicate_of_order_id",
        "order_items",
        "orders",
        ["duplicate_of_order_id"],
        ["id"],
        ondelete="SET NULL",
    )

    bind = op.get_bind()
    backfill_duplicates_sync(bind)


def downgrade() -> None:
    op.drop_constraint("fk_order_items_duplicate_of_order_id", "order_items", type_="foreignkey")
    op.drop_index("ix_order_items_duplicate_key", table_name="order_items")
    op.drop_column("order_items", "duplicate_key")
    op.drop_column("order_items", "duplicate_of_order_id")
    op.drop_column("order_items", "is_duplicate")

    op.drop_constraint("fk_orders_duplicate_of_order_id", "orders", type_="foreignkey")
    op.drop_index("ix_orders_duplicate_key", table_name="orders")
    op.drop_index("ix_orders_duplicate_of_order_id", table_name="orders")
    op.drop_index("ix_orders_is_duplicate", table_name="orders")
    op.drop_column("orders", "duplicate_key")
    op.drop_column("orders", "duplicate_of_order_id")
    op.drop_column("orders", "is_duplicate")
