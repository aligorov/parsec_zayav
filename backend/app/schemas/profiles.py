from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ParsingProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    sender_domain: str | None = None
    header_hash: str
    raw_headers: list[str]
    column_map: dict[str, int]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ParsingProfileIn(BaseModel):
    name: str
    sender_domain: str | None = None
    header_hash: str
    raw_headers: list[str] = Field(default_factory=list)
    column_map: dict[str, int]
    is_active: bool = True
