from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.core.database import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


class AddressCache(Base):
    __tablename__ = "address_cache"
    __table_args__ = (
        Index("ix_address_cache_house_lookup", "house_norm", "corpus_norm", "building_norm", "liter_norm"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    canonical_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    raw_sample: Mapped[str] = mapped_column(Text, nullable=False)
    street_norm: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    house_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    corpus_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    building_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    liter_norm: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    flat_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    normalized_address: Mapped[str] = mapped_column(Text, nullable=False)
    postal_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    gar_object_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    oktmo: Mapped[str | None] = mapped_column(String(16), nullable=True)
    okato: Mapped[str | None] = mapped_column(String(16), nullable=True)

    region_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    area_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    city_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    settlement_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    street_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    house_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    fias_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    qc: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    bsp_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    raw_provider_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GarObject(Base):
    """Опциональная локальная таблица выгрузки ГАР ФНС по нужным регионам."""

    __tablename__ = "gar_objects"
    __table_args__ = (
        Index("ix_gar_house_lookup", "house_norm", "corpus_norm", "building_norm"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    object_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    object_guid: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    region_code: Mapped[str] = mapped_column(String(4), nullable=False, index=True)
    full_address: Mapped[str] = mapped_column(Text, nullable=False)
    street_norm: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    house_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    corpus_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    building_norm: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    postal_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    oktmo: Mapped[str | None] = mapped_column(String(16), nullable=True)
    okato: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fias_level: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    hierarchy_ids: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
