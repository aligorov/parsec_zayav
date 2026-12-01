from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config
from app.models.settings import DaDataUsage

logger = logging.getLogger(__name__)

DADATA_SUGGEST_URL = "https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address"
DADATA_CLEAN_URL = "https://cleaner.dadata.ru/api/v1/clean/address"


class DaDataRateLimiter:
    def __init__(self, max_per_sec: int = 15) -> None:
        self._interval = 1.0 / max(1, max_per_sec)
        self._lock = asyncio.Lock()
        self._last_ts = 0.0

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()
        async with self._lock:
            now = loop.time()
            wait = self._interval - (now - self._last_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_ts = loop.time()


_limiter = DaDataRateLimiter(15)


async def get_today_usage(db: AsyncSession) -> dict[str, int]:
    today = date.today()
    row = await db.get(DaDataUsage, today)
    if not row:
        return {"suggest_count": 0, "clean_count": 0, "total": 0}
    return {
        "suggest_count": row.suggest_count,
        "clean_count": row.clean_count,
        "total": row.suggest_count + row.clean_count,
    }


async def _reserve_quota(db: AsyncSession, kind: str, daily_limit: int) -> bool:
    today = date.today()
    if db.bind and db.bind.dialect.name == "postgresql":
        col = "suggest_count" if kind == "suggest" else "clean_count"
        res = await db.execute(
            text(
                f"""
                INSERT INTO dadata_usage (usage_date, suggest_count, clean_count)
                VALUES (:d, :s_inc, :c_inc)
                ON CONFLICT (usage_date) DO UPDATE
                SET {col} = dadata_usage.{col} + 1,
                    updated_at = now()
                WHERE (dadata_usage.suggest_count + dadata_usage.clean_count) < :lim
                RETURNING suggest_count, clean_count
                """
            ),
            {
                "d": today,
                "s_inc": 1 if kind == "suggest" else 0,
                "c_inc": 1 if kind == "clean" else 0,
                "lim": daily_limit,
            },
        )
        row = res.first()
        await db.commit()
        return row is not None

    usage = await db.get(DaDataUsage, today)
    if not usage:
        usage = DaDataUsage(usage_date=today, suggest_count=0, clean_count=0)
        db.add(usage)
    if usage.suggest_count + usage.clean_count >= daily_limit:
        return False
    if kind == "suggest":
        usage.suggest_count += 1
    else:
        usage.clean_count += 1
    await db.commit()
    return True


def _extract_fias_details(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "country": data.get("country"),
        "postal_code": data.get("postal_code"),
        "region": data.get("region"),
        "region_type": data.get("region_type"),
        "region_fias_id": data.get("region_fias_id"),
        "area": data.get("area"),
        "area_type": data.get("area_type"),
        "area_fias_id": data.get("area_fias_id"),
        "city": data.get("city"),
        "city_type": data.get("city_type"),
        "city_fias_id": data.get("city_fias_id"),
        "settlement": data.get("settlement"),
        "settlement_type": data.get("settlement_type"),
        "settlement_fias_id": data.get("settlement_fias_id"),
        "street": data.get("street"),
        "street_type": data.get("street_type"),
        "street_fias_id": data.get("street_fias_id"),
        "house": data.get("house"),
        "house_type_full": data.get("house_type_full"),
        "house_fias_id": data.get("house_fias_id"),
        "corpus": data.get("block") if data.get("block_type") == "к" else None,
        "building": data.get("block") if data.get("block_type") in ("стр", "с") else None,
        "flat": data.get("flat"),
        "flat_type_full": data.get("flat_type_full"),
        "fias_id": data.get("fias_id"),
        "fias_level": int(data["fias_level"]) if str(data.get("fias_level", "")).isdigit() else None,
        "oktmo": data.get("oktmo"),
        "okato": data.get("okato"),
    }


async def suggest_addresses(
    db: AsyncSession,
    query: str,
    count: int = 5,
    daily_limit: int = 10000,
) -> list[dict[str, Any]]:
    cfg = get_config()
    api_key = cfg.secrets.dadata_api_key
    if not api_key or not query.strip():
        return []

    trimmed = query.strip()[:300]
    if not await _reserve_quota(db, "suggest", daily_limit):
        logger.warning("DaData daily quota (%d) reached for suggest", daily_limit)
        return []

    await _limiter.acquire()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Token {api_key}",
    }
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                DADATA_SUGGEST_URL,
                json={"query": trimmed, "count": count},
                headers=headers,
            )
            if resp.status_code != 200:
                logger.warning("DaData suggest returned %s: %s", resp.status_code, resp.text[:200])
                return []
            suggestions = resp.json().get("suggestions") or []
    except Exception as exc:
        logger.warning("DaData suggest request error: %s", exc)
        return []

    results: list[dict[str, Any]] = []
    for item in suggestions:
        data = item.get("data") or {}
        results.append(
            {
                "value": item.get("unrestricted_value") or item.get("value") or "",
                "short_value": item.get("value") or "",
                "fias_id": data.get("fias_id"),
                "postal_code": data.get("postal_code"),
                "oktmo": data.get("oktmo"),
                "okato": data.get("okato"),
                "fias_details": _extract_fias_details(data),
                "raw": item,
            }
        )
    return results


async def clean_address(
    db: AsyncSession,
    query: str,
    daily_limit: int = 10000,
) -> dict[str, Any] | None:
    cfg = get_config()
    api_key = cfg.secrets.dadata_api_key
    secret_key = cfg.secrets.dadata_secret_key
    if not api_key or not secret_key or not query.strip():
        return None

    trimmed = query.strip()[:300]
    if not await _reserve_quota(db, "clean", daily_limit):
        logger.warning("DaData daily quota (%d) reached for clean", daily_limit)
        return None

    await _limiter.acquire()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Token {api_key}",
        "X-Secret": secret_key,
    }
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(DADATA_CLEAN_URL, json=[trimmed], headers=headers)
            if resp.status_code != 200:
                logger.warning("DaData clean returned %s: %s", resp.status_code, resp.text[:200])
                return None
            arr = resp.json()
            if not arr:
                return None
            data = arr[0]
    except Exception as exc:
        logger.warning("DaData clean request error: %s", exc)
        return None

    return {
        "value": data.get("result") or trimmed,
        "qc": data.get("qc"),
        "qc_house": data.get("qc_house"),
        "fias_id": data.get("fias_id"),
        "postal_code": data.get("postal_code"),
        "oktmo": data.get("oktmo"),
        "okato": data.get("okato"),
        "fias_details": _extract_fias_details(data),
        "raw": data,
    }
