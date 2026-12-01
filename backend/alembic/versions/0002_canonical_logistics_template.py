"""Add canonical 15-column logistics template fields to orders and order_items

Revision ID: 0002_canonical_template
Revises: 0001_initial_schema
Create Date: 2026-12-01 14:40:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_canonical_template"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("origin_raw_address", sa.Text(), nullable=True))
    op.add_column("orders", sa.Column("origin_normalized_address", sa.Text(), nullable=True))
    op.add_column("orders", sa.Column("origin_confidence", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("orders", sa.Column("origin_source", sa.String(length=32), nullable=False, server_default="none"))
    op.add_column("orders", sa.Column("origin_fias_id", sa.String(length=36), nullable=True))
    op.add_column("orders", sa.Column("origin_postal_code", sa.String(length=10), nullable=True))
    op.add_column(
        "orders",
        sa.Column(
            "origin_bsp_address",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )

    op.add_column("order_items", sa.Column("customer_inn", sa.String(length=16), nullable=True))
    op.add_column("order_items", sa.Column("row_num_raw", sa.String(length=32), nullable=True))
    op.add_column("order_items", sa.Column("document_number", sa.String(length=128), nullable=True))
    op.add_column("order_items", sa.Column("transport_type", sa.String(length=128), nullable=True))
    op.add_column("order_items", sa.Column("origin_raw_address", sa.Text(), nullable=True))
    op.add_column("order_items", sa.Column("origin_normalized_address", sa.Text(), nullable=True))
    op.add_column("order_items", sa.Column("origin_confidence", sa.Float(), nullable=True))
    op.add_column("order_items", sa.Column("origin_source", sa.String(length=32), nullable=True))
    op.add_column("order_items", sa.Column("origin_fias_id", sa.String(length=36), nullable=True))
    op.add_column("order_items", sa.Column("origin_postal_code", sa.String(length=10), nullable=True))
    op.add_column(
        "order_items",
        sa.Column(
            "origin_fias_details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "order_items",
        sa.Column(
            "origin_bsp_address",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("order_items", sa.Column("departure_date", sa.String(length=64), nullable=True))
    op.add_column("order_items", sa.Column("consignee", sa.String(length=512), nullable=True))
    op.add_column("order_items", sa.Column("dest_source", sa.String(length=32), nullable=True))
    op.add_column("order_items", sa.Column("dest_postal_code", sa.String(length=10), nullable=True))
    op.add_column(
        "order_items",
        sa.Column(
            "dest_fias_details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("order_items", sa.Column("arrival_date", sa.String(length=64), nullable=True))
    op.add_column("order_items", sa.Column("pallets", sa.Numeric(12, 2), nullable=True))
    op.add_column("order_items", sa.Column("weight_kg", sa.Numeric(14, 3), nullable=True))
    op.add_column("order_items", sa.Column("volume_m3", sa.Numeric(14, 4), nullable=True))
    op.add_column("order_items", sa.Column("temperature_regime", sa.String(length=64), nullable=True))
    op.add_column("order_items", sa.Column("cost", sa.Numeric(14, 2), nullable=True))
    op.add_column("order_items", sa.Column("comment", sa.Text(), nullable=True))


def downgrade() -> None:
    for col in (
        "comment",
        "cost",
        "temperature_regime",
        "volume_m3",
        "weight_kg",
        "pallets",
        "arrival_date",
        "dest_fias_details",
        "dest_postal_code",
        "dest_source",
        "consignee",
        "departure_date",
        "origin_bsp_address",
        "origin_fias_details",
        "origin_postal_code",
        "origin_fias_id",
        "origin_source",
        "origin_confidence",
        "origin_normalized_address",
        "origin_raw_address",
        "transport_type",
        "document_number",
        "row_num_raw",
        "customer_inn",
    ):
        op.drop_column("order_items", col)

    for col in (
        "origin_bsp_address",
        "origin_postal_code",
        "origin_fias_id",
        "origin_source",
        "origin_confidence",
        "origin_normalized_address",
        "origin_raw_address",
    ):
        op.drop_column("orders", col)
