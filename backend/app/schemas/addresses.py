from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AddressSuggestOut(BaseModel):
    value: str
    short_value: str
    fias_id: str | None = None
    postal_code: str | None = None
    oktmo: str | None = None
    okato: str | None = None
    fias_details: dict[str, Any] = Field(default_factory=dict)
    source: str = "dadata"


class AddressTestRequest(BaseModel):
    raw_address: str


class AddressTestResponse(BaseModel):
    raw_address: str
    cleaned_address: str
    street_norm: str
    house_num: str
    corpus: str
    building: str
    flat: str
    canonical_key: str
    normalized_address: str
    confidence: float
    source: str
    needs_review: bool
    fias_id: str | None = None
    postal_code: str | None = None
    extracted_comment: str | None = None
    issues: list[str] = Field(default_factory=list)
    bsp_address: dict[str, Any] = Field(default_factory=dict)


class AddressCacheOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    canonical_key: str
    raw_sample: str
    street_norm: str
    house_norm: str
    corpus_norm: str
    building_norm: str
    flat_norm: str
    normalized_address: str
    postal_code: str | None = None
    fias_id: str | None = None
    confidence: float
    source: str
    is_verified: bool
    hit_count: int
    updated_at: datetime


class AddressCacheUpsertIn(BaseModel):
    raw_sample: str
    normalized_address: str
    fias_id: str | None = None
    postal_code: str | None = None
    oktmo: str | None = None
    okato: str | None = None
    fias_details: dict[str, Any] = Field(default_factory=dict)
    is_verified: bool = True


class RcAliasItem(BaseModel):
    id: str = Field(default="", max_length=64, description="Уникальный идентификатор алиаса")
    label: str = Field(..., min_length=1, max_length=120, description="Название РЦ / склада")
    keywords: str = Field(..., min_length=1, max_length=500, description="Ключевые фразы через запятую")
    canonical_address: str = Field(..., min_length=5, max_length=500, description="Полный эталонный адрес")
    enabled: bool = Field(default=True, description="Активен ли алиас при парсинге")


class RcAliasesPayload(BaseModel):
    items: list[RcAliasItem] = Field(default_factory=list, description="Список алиасов РЦ")
