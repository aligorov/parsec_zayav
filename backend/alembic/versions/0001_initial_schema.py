"""Initial schema with pg_trgm indexes and 1C sync sequence

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-01 13:25:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE SEQUENCE IF NOT EXISTS orders_sync_seq_seq START 1")

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "dadata_usage",
        sa.Column("usage_date", sa.Date(), primary_key=True),
        sa.Column("suggest_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("clean_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_name", sa.String(length=64), primary_key=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="running"),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "email_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("imap_folder", sa.String(length=128), nullable=False),
        sa.Column("uidvalidity", sa.BigInteger(), nullable=False),
        sa.Column("imap_uid", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.String(length=512), nullable=True, unique=True),
        sa.Column("sender_email", sa.String(length=320), nullable=True),
        sa.Column("sender_name", sa.String(length=256), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_eml_path", sa.Text(), nullable=True),
        sa.Column("body_text", sa.Text(), nullable=True),
        sa.Column("body_html", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("imap_folder", "uidvalidity", "imap_uid", name="uq_imap_folder_uid"),
    )

    op.create_table(
        "attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("email_messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("detected_format", sa.String(length=32), nullable=False, server_default="unknown"),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False, server_default="imap"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_attachments_sha256", "attachments", ["sha256"])

    op.create_table(
        "processing_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("attachment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("attachments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("locked_by", sa.String(length=128), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_processing_jobs_attachment_id", "processing_jobs", ["attachment_id"])
    op.create_index("ix_processing_jobs_status", "processing_jobs", ["status"])

    op.create_table(
        "parsing_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("sender_domain", sa.String(length=255), nullable=True),
        sa.Column("header_hash", sa.String(length=64), nullable=False),
        sa.Column("raw_headers", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("column_map", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_parsing_profiles_sender_domain", "parsing_profiles", ["sender_domain"])
    op.create_index("ix_parsing_profiles_header_hash", "parsing_profiles", ["header_hash"])

    op.create_table(
        "address_cache",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("canonical_key", sa.String(length=512), nullable=False, unique=True),
        sa.Column("raw_sample", sa.Text(), nullable=False),
        sa.Column("street_norm", sa.Text(), nullable=False),
        sa.Column("house_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("corpus_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("building_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("liter_norm", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("flat_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("normalized_address", sa.Text(), nullable=False),
        sa.Column("postal_code", sa.String(length=10), nullable=True),
        sa.Column("fias_id", sa.String(length=36), nullable=True),
        sa.Column("gar_object_id", sa.BigInteger(), nullable=True),
        sa.Column("oktmo", sa.String(length=16), nullable=True),
        sa.Column("okato", sa.String(length=16), nullable=True),
        sa.Column("region_fias_id", sa.String(length=36), nullable=True),
        sa.Column("area_fias_id", sa.String(length=36), nullable=True),
        sa.Column("city_fias_id", sa.String(length=36), nullable=True),
        sa.Column("settlement_fias_id", sa.String(length=36), nullable=True),
        sa.Column("street_fias_id", sa.String(length=36), nullable=True),
        sa.Column("house_fias_id", sa.String(length=36), nullable=True),
        sa.Column("fias_level", sa.Integer(), nullable=True),
        sa.Column("qc", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("bsp_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("raw_provider_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_address_cache_fias_id", "address_cache", ["fias_id"])
    op.create_index(
        "ix_address_cache_house_lookup",
        "address_cache",
        ["house_norm", "corpus_norm", "building_norm", "liter_norm"],
    )
    op.execute(
        "CREATE INDEX ix_address_cache_street_trgm ON address_cache USING gin (street_norm gin_trgm_ops)"
    )

    op.create_table(
        "gar_objects",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("object_id", sa.BigInteger(), nullable=False),
        sa.Column("object_guid", sa.String(length=36), nullable=False),
        sa.Column("region_code", sa.String(length=4), nullable=False),
        sa.Column("full_address", sa.Text(), nullable=False),
        sa.Column("street_norm", sa.Text(), nullable=False),
        sa.Column("house_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("corpus_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("building_norm", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("postal_code", sa.String(length=10), nullable=True),
        sa.Column("oktmo", sa.String(length=16), nullable=True),
        sa.Column("okato", sa.String(length=16), nullable=True),
        sa.Column("fias_level", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("hierarchy_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_gar_objects_object_id", "gar_objects", ["object_id"])
    op.create_index("ix_gar_objects_object_guid", "gar_objects", ["object_guid"])
    op.create_index("ix_gar_objects_region_code", "gar_objects", ["region_code"])
    op.create_index(
        "ix_gar_house_lookup",
        "gar_objects",
        ["house_norm", "corpus_norm", "building_norm"],
    )
    op.execute(
        "CREATE INDEX ix_gar_objects_street_trgm ON gar_objects USING gin (street_norm gin_trgm_ops)"
    )

    op.create_table(
        "orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "sync_seq",
            sa.BigInteger(),
            server_default=sa.text("nextval('orders_sync_seq_seq')"),
            nullable=False,
            unique=True,
        ),
        sa.Column("attachment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("attachments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("parsing_profiles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="needs_review"),
        sa.Column("onec_status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("onec_guid", sa.String(length=64), nullable=True),
        sa.Column("onec_number", sa.String(length=64), nullable=True),
        sa.Column("onec_error", sa.Text(), nullable=True),
        sa.Column("onec_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("order_number", sa.String(length=128), nullable=True),
        sa.Column("order_date", sa.String(length=64), nullable=True),
        sa.Column("sender_email", sa.String(length=320), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("counterparty_inn", sa.String(length=16), nullable=True),
        sa.Column("counterparty_name", sa.String(length=512), nullable=True),
        sa.Column("delivery_comment", sa.Text(), nullable=True),
        sa.Column("raw_address", sa.Text(), nullable=True),
        sa.Column("cleaned_address", sa.Text(), nullable=True),
        sa.Column("normalized_address", sa.Text(), nullable=True),
        sa.Column("address_confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("address_source", sa.String(length=32), nullable=False, server_default="none"),
        sa.Column("fias_id", sa.String(length=36), nullable=True),
        sa.Column("gar_object_id", sa.BigInteger(), nullable=True),
        sa.Column("postal_code", sa.String(length=10), nullable=True),
        sa.Column("oktmo", sa.String(length=16), nullable=True),
        sa.Column("okato", sa.String(length=16), nullable=True),
        sa.Column("fias_details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("bsp_address", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("preview_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("parse_warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_orders_sync_seq", "orders", ["sync_seq"])
    op.create_index("ix_orders_attachment_id", "orders", ["attachment_id"])
    op.create_index("ix_orders_status", "orders", ["status"])
    op.create_index("ix_orders_onec_status", "orders", ["onec_status"])

    op.create_table(
        "order_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("article", sa.String(length=128), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("price", sa.Numeric(14, 2), nullable=True),
        sa.Column("total", sa.Numeric(14, 2), nullable=True),
        sa.Column("raw_address", sa.Text(), nullable=True),
        sa.Column("normalized_address", sa.Text(), nullable=True),
        sa.Column("address_confidence", sa.Float(), nullable=True),
        sa.Column("fias_id", sa.String(length=36), nullable=True),
        sa.Column("bsp_address", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("raw_row", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"])


def downgrade() -> None:
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("gar_objects")
    op.drop_table("address_cache")
    op.drop_table("parsing_profiles")
    op.drop_table("processing_jobs")
    op.drop_table("attachments")
    op.drop_table("email_messages")
    op.drop_table("worker_heartbeats")
    op.drop_table("dadata_usage")
    op.drop_table("app_settings")
    op.execute("DROP SEQUENCE IF EXISTS orders_sync_seq_seq")
