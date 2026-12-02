from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import BSPAddressDTO


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    row_guid: UUID
    line_no: int

    # 15-колоночный эталонный шаблон
    customer_inn: str | None = None
    row_num_raw: str | None = None
    document_number: str | None = None
    transport_type: str | None = None

    origin_raw_address: str | None = None
    origin_normalized_address: str | None = None
    origin_confidence: float | None = None
    origin_source: str | None = None
    origin_fias_id: str | None = None
    origin_postal_code: str | None = None
    origin_fias_details: dict[str, Any] = Field(default_factory=dict)
    origin_bsp_address: dict[str, Any] = Field(default_factory=dict)
    origin_issues: list[str] = Field(default_factory=list)

    departure_date: str | None = None
    consignee: str | None = None

    raw_address: str | None = None
    normalized_address: str | None = None
    address_confidence: float | None = None
    dest_source: str | None = None
    fias_id: str | None = None
    dest_postal_code: str | None = None
    dest_fias_details: dict[str, Any] = Field(default_factory=dict)
    bsp_address: dict[str, Any] = Field(default_factory=dict)
    dest_issues: list[str] = Field(default_factory=list)

    arrival_date: str | None = None
    pallets: float | None = None
    weight_kg: float | None = None
    volume_m3: float | None = None
    temperature_regime: str | None = None
    cost: float | None = None
    comment: str | None = None

    # Legacy compatibility
    article: str | None = None
    name: str
    unit: str | None = None
    quantity: float | None = None
    price: float | None = None
    total: float | None = None
    is_duplicate: bool = False
    duplicate_of_order_id: UUID | None = None


class FlatOrderItemOut(OrderItemOut):
    order_guid: UUID
    sync_seq: int
    order_status: str
    sender_email: str | None = None
    subject: str | None = None


class OrderSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_guid: UUID
    sync_seq: int
    attachment_id: UUID
    status: str
    is_duplicate: bool = False
    duplicate_of_order_id: UUID | None = None
    onec_status: str
    onec_guid: str | None = None
    onec_number: str | None = None
    onec_error: str | None = None
    order_number: str | None = None
    order_date: str | None = None
    sender_email: str | None = None
    subject: str | None = None
    counterparty_inn: str | None = None
    counterparty_name: str | None = None
    origin_raw_address: str | None = None
    origin_normalized_address: str | None = None
    origin_confidence: float = 0.0
    origin_fias_id: str | None = None
    raw_address: str | None = None
    normalized_address: str | None = None
    address_confidence: float
    address_source: str
    fias_id: str | None = None
    postal_code: str | None = None
    origin_issues: list[str] = Field(default_factory=list)
    dest_issues: list[str] = Field(default_factory=list)
    items_count: int = 0
    created_at: datetime
    updated_at: datetime


class OrderDetailOut(OrderSummaryOut):
    profile_id: UUID | None = None
    delivery_comment: str | None = None
    cleaned_address: str | None = None
    origin_source: str = "none"
    origin_postal_code: str | None = None
    origin_bsp_address: dict[str, Any] = Field(default_factory=dict)
    gar_object_id: int | None = None
    oktmo: str | None = None
    okato: str | None = None
    fias_details: dict[str, Any] = Field(default_factory=dict)
    bsp_address: dict[str, Any] = Field(default_factory=dict)
    preview_data: dict[str, Any] = Field(default_factory=dict)
    parse_warnings: list[str] = Field(default_factory=list)
    detected_format: str = "unknown"
    filename: str = ""
    items: list[OrderItemOut] = Field(default_factory=list)


class OrderItemPatch(BaseModel):
    id: UUID | None = None
    customer_inn: str | None = None
    row_num_raw: str | None = None
    document_number: str | None = None
    transport_type: str | None = None

    origin_raw_address: str | None = None
    origin_normalized_address: str | None = None
    origin_fias_id: str | None = None
    origin_postal_code: str | None = None
    origin_fias_details: dict[str, Any] | None = None

    departure_date: str | None = None
    consignee: str | None = None

    raw_address: str | None = None
    normalized_address: str | None = None
    fias_id: str | None = None
    dest_postal_code: str | None = None
    dest_fias_details: dict[str, Any] | None = None

    arrival_date: str | None = None
    pallets: Decimal | None = None
    weight_kg: Decimal | None = None
    volume_m3: Decimal | None = None
    temperature_regime: str | None = None
    cost: Decimal | None = None
    comment: str | None = None

    article: str | None = None
    name: str = ""
    unit: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    total: Decimal | None = None


class OrderReviewUpdate(BaseModel):
    order_number: str | None = None
    order_date: str | None = None
    counterparty_inn: str | None = None
    counterparty_name: str | None = None
    delivery_comment: str | None = None

    origin_raw_address: str | None = None
    origin_normalized_address: str | None = None
    origin_fias_id: str | None = None
    origin_postal_code: str | None = None
    origin_fias_details: dict[str, Any] | None = None

    raw_address: str | None = None
    normalized_address: str
    fias_id: str | None = None
    gar_object_id: int | None = None
    postal_code: str | None = None
    oktmo: str | None = None
    okato: str | None = None
    fias_details: dict[str, Any] | None = None
    approve_for_1c: bool = True
    remember_in_cache: bool = True
    is_duplicate: bool | None = None
    items: list[OrderItemPatch] | None = None


class OneCOrderItemDTO(BaseModel):
    id: UUID
    row_guid: UUID
    line_no: int
    customer_inn: str | None = None
    row_num: str | None = None
    document_number: str | None = None
    transport_type: str | None = None

    origin_raw_address: str | None = None
    origin_normalized_address: str | None = None
    origin_confidence: float | None = None
    origin_fias_id: str | None = None
    origin_postal_code: str | None = None
    origin_bsp_address: BSPAddressDTO | None = None
    origin_issues: list[str] = Field(default_factory=list)

    departure_date: str | None = None
    consignee: str | None = None

    dest_raw_address: str | None = None
    dest_normalized_address: str | None = None
    dest_confidence: float | None = None
    dest_fias_id: str | None = None
    dest_postal_code: str | None = None
    dest_bsp_address: BSPAddressDTO | None = None
    dest_issues: list[str] = Field(default_factory=list)

    arrival_date: str | None = None
    pallets: float | None = None
    weight_kg: float | None = None
    volume_m3: float | None = None
    temperature_regime: str | None = None
    cost: float | None = None
    comment: str | None = None

    # Legacy aliases
    article: str | None = None
    name: str
    unit: str | None = None
    quantity: float | None = None
    price: float | None = None
    total: float | None = None
    is_duplicate: bool = False
    duplicate_of_order_id: UUID | None = None
    raw_address: str | None = None
    normalized_address: str | None = None
    fias_id: str | None = None
    bsp_address: BSPAddressDTO | None = None


class OneCOrderDTO(BaseModel):
    id: UUID
    order_guid: UUID
    sync_seq: int
    status: str
    order_number: str | None = None
    order_date: str | None = None
    created_at: str
    sender_email: str | None = None
    subject: str | None = None
    counterparty_inn: str | None = None
    counterparty_name: str | None = None
    delivery_comment: str | None = None

    origin_raw_address: str | None = None
    origin_normalized_address: str | None = None
    origin_confidence: float = 0.0
    origin_fias_id: str | None = None
    origin_postal_code: str | None = None
    origin_bsp_address: BSPAddressDTO | None = None

    raw_address: str | None = None
    normalized_address: str | None = None
    address_confidence: float
    address_source: str
    fias_id: str | None = None
    gar_object_id: int | None = None
    postal_code: str | None = None
    oktmo: str | None = None
    okato: str | None = None
    region_fias_id: str | None = None
    area_fias_id: str | None = None
    city_fias_id: str | None = None
    settlement_fias_id: str | None = None
    street_fias_id: str | None = None
    house_fias_id: str | None = None
    origin_issues: list[str] = Field(default_factory=list)
    dest_issues: list[str] = Field(default_factory=list)
    bsp_address: BSPAddressDTO
    items: list[OneCOrderItemDTO] = Field(default_factory=list)


class OneCOrdersPageOut(BaseModel):
    items: list[OneCOrderDTO]
    next_seq: int
    has_more: bool


class OneCAckItem(BaseModel):
    order_id: UUID
    status: str = Field(..., pattern="^(imported|error)$")
    external_1c_guid: str | None = None
    external_1c_number: str | None = None
    error_message: str | None = None


class OneCAckRequest(BaseModel):
    results: list[OneCAckItem]


class OneCAckResponse(BaseModel):
    processed: int
    imported: int
    errors: int
    not_found: list[UUID] = Field(default_factory=list)
