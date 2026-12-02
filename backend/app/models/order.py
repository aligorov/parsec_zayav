from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.core.database import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sync_seq: Mapped[int] = mapped_column(
        BigInteger,
        unique=True,
        nullable=False,
        index=True,
        default=0,
    )
    attachment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attachments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("parsing_profiles.id", ondelete="SET NULL"), nullable=True
    )

    status: Mapped[str] = mapped_column(String(32), nullable=False, default="needs_review", index=True)
    is_duplicate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"), index=True
    )
    duplicate_of_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    duplicate_key: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    onec_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    onec_guid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onec_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onec_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    onec_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    order_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    order_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    counterparty_inn: Mapped[str | None] = mapped_column(String(16), nullable=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    delivery_comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Основной адрес отправления на уровне документа (если единый для заявки)
    origin_raw_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin_normalized_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    origin_source: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    origin_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    origin_postal_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    origin_bsp_address: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    # Основной адрес разгрузки / доставки на уровне документа
    raw_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    cleaned_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    address_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    address_source: Mapped[str] = mapped_column(String(32), nullable=False, default="none")

    fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    gar_object_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    oktmo: Mapped[str | None] = mapped_column(String(16), nullable=True)
    okato: Mapped[str | None] = mapped_column(String(16), nullable=True)

    fias_details: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    bsp_address: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    preview_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    parse_warnings: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        foreign_keys="[OrderItem.order_id]",
        cascade="all, delete-orphan",
        order_by="OrderItem.line_no",
    )


class OrderItem(Base):
    """Строка заявки, приведённая к 15-колоночному эталонному логистическому шаблону."""

    __tablename__ = "order_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)

    # Эталонный шаблон (15 колонок)
    customer_inn: Mapped[str | None] = mapped_column(String(16), nullable=True)
    row_num_raw: Mapped[str | None] = mapped_column(String(32), nullable=True)
    document_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    transport_type: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # 5. Адрес отправления (с нормализацией ФИАС/ГАР)
    origin_raw_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin_normalized_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    origin_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    origin_fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    origin_postal_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    origin_fias_details: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    origin_bsp_address: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    # 6-7. Дата отправления, Грузополучатель
    departure_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    consignee: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # 8. Адрес разгрузки (существующие поля raw_address/normalized_address/fias_id/bsp_address + доп.)
    raw_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    address_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    dest_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fias_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    dest_postal_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    dest_fias_details: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    bsp_address: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    # 9-15. Дата прибытия, Паллет, Вес, Объем, Темп. режим, Стоимость, Комментарий
    arrival_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pallets: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    volume_m3: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    temperature_regime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Legacy / совместимость товарных позиций
    article: Mapped[str | None] = mapped_column(String(128), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    is_duplicate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    duplicate_of_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    duplicate_key: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    raw_row: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    order: Mapped[Order] = relationship(back_populates="items", foreign_keys=[order_id])
