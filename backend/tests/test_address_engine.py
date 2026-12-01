from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.services.address.engine import resolve_address, upsert_address_cache
from app.services.address.preprocessor import preprocess_address


def test_preprocessor_strips_pii_and_extracts_strict_house_tokens():
    raw = (
        "125009, г. Москва, ул. Тверская, д. 12, корп. 1, стр. 2, кв. 45, "
        "Иванов Иван Петрович, тел. +7 (916) 123-45-67 (вход со двора)"
    )
    pre = preprocess_address(raw)

    assert pre.postal_code == "125009"
    assert pre.house_num == "12"
    assert pre.corpus == "1"
    assert pre.building == "2"
    assert pre.flat == "45"
    assert "+7" not in pre.cleaned_full
    assert "вход со двора" not in pre.cleaned_full
    assert "Иванов" not in pre.cleaned_full
    assert pre.extracted_comment is not None
    assert "вход со двора" in pre.extracted_comment


async def test_pg_trgm_logic_never_collides_different_house_numbers(
    db_session, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "app.services.address.engine.resolve_via_fias_public",
        AsyncMock(return_value=None),
    )
    await upsert_address_cache(
        db_session,
        raw_address="г. Москва, ул. Ленина, д. 12, корп. 1",
        normalized_address="г Москва, ул Ленина, д 12, к 1",
        source="manual",
        confidence=1.0,
        is_verified=True,
        fias_id="11111111-1111-1111-1111-111111111111",
        postal_code="101000",
    )
    await db_session.commit()

    # Похожая улица, но ДРУГОЙ дом и корпус -> НЕ должен совпадать!
    diff_house = await resolve_address(db_session, "г. Москва, ул. Ленина, д. 21, корп. 2")
    assert diff_house.fias_id is None
    assert diff_house.needs_review is True
    assert diff_house.source != "cache_trgm"

    # Небольшая опечатка в названии улицы ("Ленена"), но ТОЧНЫЙ дом 12 корп 1 -> должен сработать кэш!
    typo_street_same_house = await resolve_address(
        db_session, "Москва, ул Ленена, дом 12, корп 1"
    )
    assert typo_street_same_house.fias_id == "11111111-1111-1111-1111-111111111111"
    assert typo_street_same_house.source in ("cache_exact", "cache_trgm")
