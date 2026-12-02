from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from datetime import date
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import DaDataUsage
from app.services.address.enricher import abbreviate_1c_address, canonical_1c_element_type
from app.services.settings_service import resolve_dadata_keys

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
_CLEAN_DISABLED_PAIR_HASHES: set[str] = set()


def _clean_pair_hash(api_key: str, secret_key: str) -> str:
    return hashlib.sha256(f"{api_key}:{secret_key}".encode("utf-8")).hexdigest()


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


_POSTFIX_ELEMENT_TYPES = {"обл.", "край", "р-н", "округ", "АО", "Аобл."}
_MUNICIPAL_AREA_TYPES = {
    "г.о.",
    "м.о.",
    "м.р-н",
    "вн.тер.г.",
    "вн.тер.",
    "вн.р-н",
    "городской округ",
    "муниципальный округ",
    "муниципальный район",
    "внутригородская территория",
}
_UNDOTTED_TEXT_ABBREVS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^\s*(?:российская\s+федерация|россия|рф)\s*,?\s*", re.IGNORECASE), ""),
    (re.compile(r"^\s*\d{6}\s*,\s*"), ""),
    (re.compile(r"(?:(?<=^)|(?<=,\s))г\.?\s*о\.\s+[^,]+,\s*", re.IGNORECASE), ""),
    (re.compile(r"(?:(?<=^)|(?<=,\s))м\.?\s*о\.\s+[^,]+,\s*", re.IGNORECASE), ""),
    (re.compile(r"(?:(?<=^)|(?<=,\s))вн\.?\s*тер\.?\s*(?:г\.?)?\s*", re.IGNORECASE), ""),
    (re.compile(r"(?:(?<=^)|(?<=,\s))(г|п|д|с|х|ул|пер|наб|пл|тер|зд)(?=\s+[А-ЯЁA-Z0-9])", re.IGNORECASE), lambda m: f"{m.group(1).lower()}."),
    (re.compile(r"(?:(?<=^)|(?<=,\s)|\b)(обл|ш)(?=\s*,|\s*$)", re.IGNORECASE), lambda m: f"{m.group(1).lower()}."),
    (re.compile(r"\b(к|стр|соор|влд|кв|оф|пом|комн)(?=\s+\d)", re.IGNORECASE), lambda m: f"{m.group(1).lower()}."),
    (re.compile(r"\bвл\.?(?=\s*\d)", re.IGNORECASE), "влд."),
    (re.compile(r"\bресп(?=\s+[А-ЯЁA-Z])", re.IGNORECASE), "Респ."),
    (re.compile(r",\s*(?=(?:к|стр|соор|влд)\.\s*\d)", re.IGNORECASE), " "),
)


def _format_admin_component(
    with_type: str | None,
    name: str | None,
    raw_type: str | None,
) -> str:
    clean_name = (name or "").strip()
    if not clean_name:
        return abbreviate_1c_address((with_type or "").strip())
    canon_type = canonical_1c_element_type(raw_type)
    if not canon_type:
        return clean_name
    wt = (with_type or "").strip()
    wt_low = wt.lower()
    name_low = clean_name.lower()
    if wt and wt_low.startswith(name_low) and not wt_low.endswith(name_low):
        return f"{clean_name} {canon_type}"
    if wt and wt_low.endswith(name_low):
        return f"{canon_type} {clean_name}"
    if canon_type in _POSTFIX_ELEMENT_TYPES:
        return f"{clean_name} {canon_type}"
    return f"{canon_type} {clean_name}"


def format_dadata_1c_address(data: dict[str, Any], raw_value: str = "") -> str:
    """Форматирует ответ DaData в компактный административный вид 1С с точками (без г.о./м.о./вн.тер.г., индекса и дублей)."""
    has_struct = any(
        data.get(k)
        for k in ("region", "area", "city", "settlement", "street", "stead", "house", "block", "flat")
    )
    if has_struct:
        parts: list[str] = []
        reg_name = str(data.get("region") or "").strip()
        if reg_name:
            parts.append(_format_admin_component(data.get("region_with_type"), reg_name, data.get("region_type")))

        area_name = str(data.get("area") or "").strip()
        area_type_low = str(data.get("area_type") or "").strip().lower()
        area_type_canon = canonical_1c_element_type(area_type_low)
        city_name = str(data.get("city") or "").strip()
        if (
            area_name
            and area_type_low not in _MUNICIPAL_AREA_TYPES
            and area_type_canon not in _MUNICIPAL_AREA_TYPES
            and not (area_type_canon == "г." and city_name)
            and area_name.lower() != reg_name.lower()
            and (not city_name or area_name.lower() != city_name.lower())
        ):
            parts.append(_format_admin_component(data.get("area_with_type"), area_name, data.get("area_type")))

        if city_name and city_name.lower() != reg_name.lower():
            parts.append(_format_admin_component(data.get("city_with_type"), city_name, data.get("city_type")))

        sett_name = str(data.get("settlement") or "").strip()
        if sett_name and sett_name.lower() not in (reg_name.lower(), city_name.lower()):
            parts.append(
                _format_admin_component(data.get("settlement_with_type"), sett_name, data.get("settlement_type"))
            )

        street_name = str(data.get("street") or "").strip()
        if street_name:
            parts.append(_format_admin_component(data.get("street_with_type"), street_name, data.get("street_type")))

        stead_name = str(data.get("stead") or "").strip()
        if stead_name and not data.get("house"):
            parts.append(f"уч. {stead_name}")

        house_tokens: list[str] = []
        house_val = str(data.get("house") or "").strip()
        if house_val:
            h_type = canonical_1c_element_type(data.get("house_type") or "д") or "д."
            house_tokens.append(f"{h_type} {house_val}")
        block_val = str(data.get("block") or "").strip()
        if block_val:
            b_type = canonical_1c_element_type(data.get("block_type") or "стр", is_block=True) or "стр."
            house_tokens.append(f"{b_type} {block_val}")
        if house_tokens:
            parts.append(" ".join(house_tokens))

        flat_val = str(data.get("flat") or "").strip()
        if flat_val:
            f_type = canonical_1c_element_type(data.get("flat_type") or "кв") or "кв."
            parts.append(f"{f_type} {flat_val}")

        if parts:
            joined = ", ".join(p for p in parts if p)
            return re.sub(r"\.{2,}", ".", re.sub(r"\s+", " ", joined)).strip(" ,")

    s = (raw_value or "").strip()
    for pat, repl in _UNDOTTED_TEXT_ABBREVS:
        s = pat.sub(repl, s)
    s = abbreviate_1c_address(s)
    s = re.sub(r",\s*(?=(?:к|стр|соор|влд)\.\s*\d)", " ", s, flags=re.IGNORECASE)
    return s.strip(" ,")


def _extract_fias_details(data: dict[str, Any]) -> dict[str, Any]:
    block_type_key = str(data.get("block_type") or "").strip().lower().rstrip(".")
    block_val = data.get("block")
    corpus = block_val if block_type_key in ("к", "корп", "корпус") else None
    building = (
        block_val
        if block_type_key in ("стр", "с", "строение", "соор", "сооружение", "вл", "влд", "владение", "лит", "литера")
        else None
    )
    house_type_full = data.get("house_type_full")
    if house_type_full:
        house_type_full = str(house_type_full).strip().capitalize()
    return {
        "country": data.get("country") or "Россия",
        "postal_code": data.get("postal_code"),
        "region": data.get("region"),
        "region_type": canonical_1c_element_type(data.get("region_type")) or None,
        "region_fias_id": data.get("region_fias_id"),
        "area": data.get("area"),
        "area_type": canonical_1c_element_type(data.get("area_type")) or None,
        "area_fias_id": data.get("area_fias_id"),
        "mun_district": None,
        "mun_district_type": None,
        "city": data.get("city"),
        "city_type": canonical_1c_element_type(data.get("city_type")) or None,
        "city_fias_id": data.get("city_fias_id"),
        "settlement": data.get("settlement"),
        "settlement_type": canonical_1c_element_type(data.get("settlement_type")) or None,
        "settlement_fias_id": data.get("settlement_fias_id"),
        "street": data.get("street"),
        "street_type": canonical_1c_element_type(data.get("street_type")) or None,
        "street_fias_id": data.get("street_fias_id"),
        "house": data.get("house"),
        "house_type_full": house_type_full or "Дом",
        "house_fias_id": data.get("house_fias_id"),
        "corpus": corpus,
        "building": building,
        "flat": data.get("flat"),
        "flat_type_full": str(data.get("flat_type_full")).strip().capitalize() if data.get("flat_type_full") else None,
        "fias_id": data.get("fias_id"),
        "fias_level": int(data["fias_level"]) if str(data.get("fias_level", "")).isdigit() else None,
        "oktmo": data.get("oktmo"),
        "okato": data.get("okato"),
        "geo_lat": data.get("geo_lat"),
        "geo_lon": data.get("geo_lon"),
        "qc": data.get("qc"),
        "qc_house": data.get("qc_house"),
    }


async def suggest_addresses(
    db: AsyncSession,
    query: str,
    count: int = 5,
    daily_limit: int = 10000,
) -> list[dict[str, Any]]:
    api_key, _ = await resolve_dadata_keys(db)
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
        raw_val = item.get("value") or item.get("unrestricted_value") or ""
        formatted = format_dadata_1c_address(data, raw_val)
        if not formatted:
            continue
        results.append(
            {
                "value": formatted,
                "short_value": formatted,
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
    api_key, secret_key = await resolve_dadata_keys(db)
    if not api_key or not secret_key or not query.strip():
        return None
    pair_hash = _clean_pair_hash(api_key, secret_key)
    if pair_hash in _CLEAN_DISABLED_PAIR_HASHES:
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
                if resp.status_code == 403:
                    _CLEAN_DISABLED_PAIR_HASHES.add(pair_hash)
                logger.warning("DaData clean returned %s: %s", resp.status_code, resp.text[:200])
                return None
            arr = resp.json()
            if not arr:
                return None
            data = arr[0]
    except Exception as exc:
        logger.warning("DaData clean request error: %s", exc)
        return None

    raw_val = str(data.get("result") or trimmed)
    formatted = format_dadata_1c_address(data, raw_val) or raw_val
    return {
        "value": formatted,
        "qc": data.get("qc"),
        "qc_house": data.get("qc_house"),
        "fias_id": data.get("fias_id"),
        "postal_code": data.get("postal_code"),
        "oktmo": data.get("oktmo"),
        "okato": data.get("okato"),
        "fias_details": _extract_fias_details(data),
        "raw": data,
    }


async def probe_dadata_connection(
    db: AsyncSession,
    sample_query: str = "Москва, ул Тверская, д 7",
) -> dict[str, Any]:
    """Проверяет работоспособность ключей DaData (/suggest и, при наличии Secret-ключа, /clean)."""
    api_key, secret_key = await resolve_dadata_keys(db)
    if not api_key:
        return {
            "ok": False,
            "suggest_ok": False,
            "clean_ok": False,
            "error": "API-ключ DaData не задан. Введите его в настройках или в secrets/dadata_api_key.",
        }

    suggest_ok = False
    clean_ok = False
    sample_suggest = ""
    sample_clean = ""
    errors: list[str] = []

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            s_resp = await client.post(
                DADATA_SUGGEST_URL,
                json={"query": sample_query, "count": 1},
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Authorization": f"Token {api_key}",
                },
            )
            if s_resp.status_code == 200:
                suggestions = s_resp.json().get("suggestions") or []
                suggest_ok = True
                if suggestions:
                    item = suggestions[0]
                    sample_suggest = format_dadata_1c_address(
                        item.get("data") or {},
                        item.get("value") or item.get("unrestricted_value") or "",
                    )
            else:
                errors.append(f"/suggest: HTTP {s_resp.status_code} ({s_resp.text[:140]})")

            if secret_key:
                c_resp = await client.post(
                    DADATA_CLEAN_URL,
                    json=[sample_query],
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "Authorization": f"Token {api_key}",
                        "X-Secret": secret_key,
                    },
                )
                if c_resp.status_code == 200:
                    arr = c_resp.json() or []
                    clean_ok = True
                    _CLEAN_DISABLED_PAIR_HASHES.discard(_clean_pair_hash(api_key, secret_key))
                    if arr:
                        sample_clean = format_dadata_1c_address(arr[0], str(arr[0].get("result") or ""))
                elif c_resp.status_code == 403 and suggest_ok:
                    _CLEAN_DISABLED_PAIR_HASHES.add(_clean_pair_hash(api_key, secret_key))
                    errors.append(
                        "/clean отключён на тарифе (HTTP 403), но бесплатный /suggest работает — воркер автоматически использует /suggest."
                    )
                else:
                    errors.append(f"/clean: HTTP {c_resp.status_code} ({c_resp.text[:140]})")
    except Exception as exc:
        errors.append(f"Ошибка сети при обращении к DaData: {exc}")

    ok = suggest_ok or clean_ok
    return {
        "ok": ok,
        "suggest_ok": suggest_ok,
        "clean_ok": clean_ok,
        "secret_key_configured": bool(secret_key),
        "sample_suggest": sample_suggest or None,
        "sample_clean": sample_clean or None,
        "error": "; ".join(errors) if errors else None,
    }
