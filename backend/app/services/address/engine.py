from __future__ import annotations

import logging
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.address import AddressCache
from app.services.address.bsp_builder import build_bsp_address
from app.services.address.dadata_client import clean_address, format_dadata_1c_address, suggest_addresses
from app.services.address.enricher import (
    abbreviate_1c_address,
    enrich_address_text,
    is_non_address_org_only,
    validate_address_completeness,
)
from app.services.address.fias_public_client import resolve_via_fias_public
from app.services.address.local_gar import lookup_local_gar
from app.services.address.preprocessor import PreprocessedAddress, preprocess_address
from app.services.settings_service import get_setting_group, resolve_dadata_keys

logger = logging.getLogger(__name__)


@dataclass
class AddressResolution:
    raw_address: str
    cleaned_address: str
    normalized_address: str
    confidence: float
    source: str  # cache_exact | cache_trgm | local_gar | fias_public | dadata_clean | dadata_suggest | manual | unverified
    needs_review: bool
    fias_id: str | None
    gar_object_id: int | None
    postal_code: str | None
    oktmo: str | None
    okato: str | None
    fias_details: dict[str, Any]
    bsp_address: dict[str, Any]
    extracted_comment: str | None
    issues: list[str] = field(default_factory=list)


async def _find_cache_match(
    db: AsyncSession,
    pre: PreprocessedAddress,
    trgm_threshold: float,
) -> tuple[AddressCache | None, float, str]:
    # 1. Exact canonical_key match (B-tree)
    exact_res = await db.execute(
        select(AddressCache).where(AddressCache.canonical_key == pre.canonical_key)
    )
    exact = exact_res.scalar_one_or_none()
    if exact:
        exact.hit_count += 1
        await db.flush()
        return exact, float(exact.confidence), "cache_exact"

    if not pre.street_norm:
        return None, 0.0, ""

    # 2. Street fuzzy match + STRICT house/corpus/building/liter equality!
    # Предотвращает коллизии типа "д. 12 к. 1" vs "д. 21 к. 2"
    if db.bind and db.bind.dialect.name == "postgresql":
        res = await db.execute(
            text(
                """
                SELECT id, similarity(street_norm, :street) AS sim
                FROM address_cache
                WHERE house_norm = :house
                  AND corpus_norm = :corpus
                  AND building_norm = :building
                  AND liter_norm = :liter
                  AND street_norm % :street
                  AND similarity(street_norm, :street) >= :threshold
                ORDER BY is_verified DESC, sim DESC
                LIMIT 1
                """
            ),
            {
                "street": pre.street_norm,
                "house": pre.house_num,
                "corpus": pre.corpus,
                "building": pre.building,
                "liter": pre.liter,
                "threshold": trgm_threshold,
            },
        )
        row = res.first()
        if row:
            cached = await db.get(AddressCache, row[0])
            if cached:
                cached.hit_count += 1
                await db.flush()
                sim = float(row[1])
                conf = min(float(cached.confidence), max(0.75, sim))
                return cached, conf, "cache_trgm"
    else:
        # SQLite/unit-test fallback using Python SequenceMatcher with same strict house filter
        candidates = (
            await db.execute(
                select(AddressCache).where(
                    AddressCache.house_norm == pre.house_num,
                    AddressCache.corpus_norm == pre.corpus,
                    AddressCache.building_norm == pre.building,
                    AddressCache.liter_norm == pre.liter,
                )
            )
        ).scalars().all()
        best: AddressCache | None = None
        best_sim = 0.0
        for cand in candidates:
            sim = SequenceMatcher(None, pre.street_norm, cand.street_norm).ratio()
            if sim >= trgm_threshold and sim > best_sim:
                best_sim = sim
                best = cand
        if best:
            best.hit_count += 1
            await db.flush()
            return best, min(float(best.confidence), best_sim), "cache_trgm"

    return None, 0.0, ""


async def upsert_address_cache(
    db: AsyncSession,
    *,
    raw_address: str,
    normalized_address: str,
    source: str,
    confidence: float,
    is_verified: bool,
    fias_id: str | None = None,
    gar_object_id: int | None = None,
    postal_code: str | None = None,
    oktmo: str | None = None,
    okato: str | None = None,
    fias_details: dict[str, Any] | None = None,
    qc: int | None = None,
    raw_provider_json: dict[str, Any] | None = None,
    address_type: str = "Муниципальный",
) -> AddressCache:
    pre = preprocess_address(raw_address)
    details = fias_details or {}
    bsp = build_bsp_address(
        normalized_address=normalized_address,
        postal_code=postal_code,
        oktmo=oktmo,
        okato=okato,
        fias_details=details,
        house_number=pre.house_num or details.get("house"),
        corpus=pre.corpus or details.get("corpus"),
        building=pre.building or details.get("building"),
        flat=pre.flat or details.get("flat"),
        address_type=address_type,
    )

    values = {
        "canonical_key": pre.canonical_key,
        "raw_sample": raw_address,
        "street_norm": pre.street_norm,
        "house_norm": pre.house_num,
        "corpus_norm": pre.corpus,
        "building_norm": pre.building,
        "liter_norm": pre.liter,
        "flat_norm": pre.flat,
        "normalized_address": normalized_address,
        "postal_code": postal_code or details.get("postal_code"),
        "fias_id": fias_id or details.get("fias_id"),
        "gar_object_id": gar_object_id,
        "oktmo": oktmo or details.get("oktmo"),
        "okato": okato or details.get("okato"),
        "region_fias_id": details.get("region_fias_id"),
        "area_fias_id": details.get("area_fias_id"),
        "city_fias_id": details.get("city_fias_id"),
        "settlement_fias_id": details.get("settlement_fias_id"),
        "street_fias_id": details.get("street_fias_id"),
        "house_fias_id": details.get("house_fias_id"),
        "fias_level": int(details["fias_level"])
        if details.get("fias_level") not in (None, "") and str(details.get("fias_level")).isdigit()
        else None,
        "qc": qc,
        "confidence": confidence,
        "source": source,
        "is_verified": is_verified,
        "bsp_json": bsp,
        "raw_provider_json": raw_provider_json or {},
    }

    if db.bind and db.bind.dialect.name == "postgresql":
        import uuid

        stmt = (
            pg_insert(AddressCache)
            .values(id=uuid.uuid4(), **values)
            .on_conflict_do_update(
                index_elements=[AddressCache.canonical_key],
                set_={
                    **{k: v for k, v in values.items() if k != "canonical_key"},
                    "hit_count": AddressCache.hit_count + 1,
                },
            )
            .returning(AddressCache.id)
        )
        res = await db.execute(stmt)
        cache_id = res.scalar_one()
        await db.flush()
        cached = await db.get(AddressCache, cache_id)
        assert cached is not None
        return cached

    existing = (
        await db.execute(
            select(AddressCache).where(AddressCache.canonical_key == pre.canonical_key)
        )
    ).scalar_one_or_none()
    if existing:
        for k, v in values.items():
            setattr(existing, k, v)
        existing.hit_count += 1
        await db.flush()
        return existing
    entry = AddressCache(**values)
    db.add(entry)
    await db.flush()
    return entry


def _merge_comments(*parts: str | None) -> str | None:
    items: list[str] = []
    for part in parts:
        if not part:
            continue
        for chunk in part.split(";"):
            clean = chunk.strip()
            if clean and clean not in items:
                items.append(clean)
    return "; ".join(items) or None


def _is_clean_dadata_house(item: dict[str, Any], pre: PreprocessedAddress) -> bool:
    details = item.get("fias_details") or {}
    cand_house = str(details.get("house") or "").strip().lower()
    if "вл" in cand_house:
        return False
    if details.get("flat") and not pre.flat:
        return False
    if not pre.house_num:
        return True
    return bool(cand_house and cand_house == pre.house_num.lower())


def _score_dadata_candidate(item: dict[str, Any], pre: PreprocessedAddress) -> float:
    details = item.get("fias_details") or {}
    score = 0.0
    cand_house = str(details.get("house") or "").strip().lower()
    exp_house = (pre.house_num or "").strip().lower()
    if "вл" in cand_house:
        score -= 80.0
    if details.get("flat") and not pre.flat:
        score -= 60.0
    if exp_house:
        if cand_house == exp_house:
            score += 100.0
        elif not cand_house:
            score -= 35.0
        else:
            score -= 20.0
    if pre.corpus and str(details.get("corpus") or "").strip().lower() == pre.corpus.lower():
        score += 30.0
    if pre.building and str(details.get("building") or "").strip().lower() == pre.building.lower():
        score += 30.0
    if details.get("house_fias_id"):
        score += 15.0
    if details.get("fias_id"):
        score += 10.0
    val_low = str(item.get("value") or "").lower()
    if (
        pre.street_norm
        and "романцево" not in pre.street_norm
        and "романцево" in val_low
    ):
        score -= 15.0
    return score


def _format_cached_address(cached: AddressCache) -> str:
    raw_json = cached.raw_provider_json if isinstance(cached.raw_provider_json, dict) else {}
    if cached.source in ("dadata_clean", "dadata_suggest"):
        data_blob = raw_json.get("data") if isinstance(raw_json.get("data"), dict) else raw_json
        return format_dadata_1c_address(data_blob or {}, cached.normalized_address) or cached.normalized_address
    return abbreviate_1c_address(cached.normalized_address) or cached.normalized_address


async def resolve_address(
    db: AsyncSession,
    raw_address: str | None,
    *,
    context_hints: dict[str, Any] | None = None,
) -> AddressResolution:
    if not raw_address or not raw_address.strip():
        return AddressResolution(
            raw_address="",
            cleaned_address="",
            normalized_address="",
            confidence=0.0,
            source="none",
            needs_review=True,
            fias_id=None,
            gar_object_id=None,
            postal_code=None,
            oktmo=None,
            okato=None,
            fias_details={"validation_issues": ["Адрес не заполнен"]},
            bsp_address={},
            extracted_comment=None,
            issues=["Адрес не заполнен"],
        )

    addr_cfg = await get_setting_group(db, "address")
    trgm_threshold = float(addr_cfg.get("pg_trgm_threshold", 0.72))
    auto_threshold = float(addr_cfg.get("auto_approve_threshold", 0.85))
    dadata_mode = str(addr_cfg.get("dadata_mode", "suggest_ui_only"))
    daily_limit = int(addr_cfg.get("dadata_daily_limit", 10000))
    prefer_dadata = bool(addr_cfg.get("prefer_dadata", True))
    use_local_gar = bool(addr_cfg.get("use_local_gar", True))
    use_fias_public = bool(addr_cfg.get("use_fias_public_api", True))
    auto_enrich_city = bool(addr_cfg.get("auto_enrich_city", True))
    default_city_hint = str(addr_cfg.get("default_city_hint", "") or "")
    default_region_hint = str(addr_cfg.get("default_region_hint", "") or "")
    require_house = bool(addr_cfg.get("require_house_fias_for_auto", False))

    dadata_api_key, dadata_secret_key = await resolve_dadata_keys(db)
    dadata_auto_active = bool(dadata_api_key) and dadata_mode in ("clean_auto", "suggest_hybrid")

    rc_cfg = await get_setting_group(db, "rc_aliases")
    rc_aliases = rc_cfg.get("items") if isinstance(rc_cfg, dict) else None

    pre_raw = preprocess_address(raw_address)
    enriched = enrich_address_text(
        raw_address,
        context_hints=context_hints,
        default_city_hint=default_city_hint,
        default_region_hint=default_region_hint,
        auto_enrich_city=auto_enrich_city,
        rc_aliases=rc_aliases,
    )
    pre = preprocess_address(enriched.enriched_text or raw_address)
    merged_comment = _merge_comments(
        pre_raw.extracted_comment,
        pre.extracted_comment,
        enriched.extracted_landmark,
    )

    def _build_resolution(
        *,
        normalized_address: str,
        confidence: float,
        source: str,
        is_verified: bool,
        fias_id: str | None,
        gar_object_id: int | None,
        postal_code: str | None,
        oktmo: str | None,
        okato: str | None,
        fias_details: dict[str, Any],
        bsp_address: dict[str, Any],
        extra_notes: list[str] | None = None,
    ) -> AddressResolution:
        notes = list(enriched.notes)
        for n in extra_notes or []:
            if n not in notes:
                notes.append(n)
        issues = validate_address_completeness(
            raw_address=raw_address,
            normalized_address=normalized_address,
            house_num=pre.house_num,
            postal_code=postal_code,
            fias_id=fias_id,
            fias_details=fias_details,
            enrichment_notes=notes,
        )
        det_with_issues = dict(fias_details or {})
        det_with_issues["validation_issues"] = issues
        needs_review = (not is_verified) or (confidence < auto_threshold)
        if require_house and pre.house_num and not det_with_issues.get("house_fias_id"):
            needs_review = True
        return AddressResolution(
            raw_address=raw_address,
            cleaned_address=enriched.enriched_text or pre.cleaned_full,
            normalized_address=normalized_address,
            confidence=confidence,
            source=source,
            needs_review=needs_review,
            fias_id=fias_id,
            gar_object_id=gar_object_id,
            postal_code=postal_code,
            oktmo=oktmo,
            okato=okato,
            fias_details=det_with_issues,
            bsp_address=bsp_address,
            extracted_comment=merged_comment,
            issues=issues,
        )

    # 0. Если в поле передано только название юрлица/бренда без адреса ("ЛФБ ТД ООО", "ТД Перекресток", "ИВЛ") — не ищем случайные места в ФИАС
    if is_non_address_org_only(raw_address, enriched.enriched_text or pre.cleaned_full):
        clean_org = pre.cleaned_full or raw_address.strip()
        bsp = build_bsp_address(normalized_address=clean_org)
        return AddressResolution(
            raw_address=raw_address,
            cleaned_address=clean_org,
            normalized_address=clean_org,
            confidence=0.05,
            source="unverified",
            needs_review=True,
            fias_id=None,
            gar_object_id=None,
            postal_code=None,
            oktmo=None,
            okato=None,
            fias_details={"validation_issues": ["Указано название организации без адреса"]},
            bsp_address=bsp,
            extracted_comment=merged_comment,
            issues=["Указано название организации без адреса"],
        )

    # 1 & 2. Cache lookup (try both enriched key and raw key so either hits)
    cached, cache_conf, cache_source = await _find_cache_match(db, pre, trgm_threshold)
    if not cached and pre_raw.canonical_key != pre.canonical_key:
        cached, cache_conf, cache_source = await _find_cache_match(db, pre_raw, trgm_threshold)

    def _resolution_from_cached() -> AddressResolution:
        assert cached is not None
        cached_norm = _format_cached_address(cached)
        addr_type = "Административный" if cached.source in ("dadata_clean", "dadata_suggest") else "Муниципальный"
        fias_details = {
            "postal_code": cached.postal_code,
            "region_fias_id": cached.region_fias_id,
            "area_fias_id": cached.area_fias_id,
            "city_fias_id": cached.city_fias_id,
            "settlement_fias_id": cached.settlement_fias_id,
            "street_fias_id": cached.street_fias_id,
            "house_fias_id": cached.house_fias_id,
            "fias_id": cached.fias_id,
            "fias_level": cached.fias_level,
            "oktmo": cached.oktmo,
            "okato": cached.okato,
        }
        bsp = cached.bsp_json or build_bsp_address(
            normalized_address=cached_norm,
            postal_code=cached.postal_code,
            oktmo=cached.oktmo,
            okato=cached.okato,
            fias_details=fias_details,
            house_number=pre.house_num,
            corpus=pre.corpus,
            building=pre.building,
            flat=pre.flat,
            address_type=addr_type,
        )
        if bsp.get("value"):
            bsp = dict(bsp)
            bsp["value"] = cached_norm
            if addr_type == "Административный":
                bsp["addressType"] = addr_type
        return _build_resolution(
            normalized_address=cached_norm,
            confidence=cache_conf,
            source=cache_source,
            is_verified=bool(cached.is_verified),
            fias_id=cached.fias_id,
            gar_object_id=cached.gar_object_id,
            postal_code=cached.postal_code,
            oktmo=cached.oktmo,
            okato=cached.okato,
            fias_details=fias_details,
            bsp_address=bsp,
        )

    # Кэш от DaData / ручной проверки отдаём сразу; более ранний кэш (fias_public/local_gar)
    # или некорректные старые разборы вида "д. 10вл" держим как fallback и обновляем через DaData.
    cached_has_vl_bug = bool(cached and cached.normalized_address and "вл" in cached.normalized_address.lower() and "кв." in cached.normalized_address.lower())
    if cached and not cached_has_vl_bug and (
        cached.source in ("manual", "dadata_clean", "dadata_suggest")
        or not (prefer_dadata and dadata_auto_active)
    ):
        return _resolution_from_cached()

    query_for_dadata = enriched.enriched_text or pre.cleaned_full or raw_address

    async def _try_dadata() -> AddressResolution | None:
        if not dadata_auto_active:
            return None

        if dadata_mode == "clean_auto" and dadata_secret_key:
            cleaned = await clean_address(db, query_for_dadata, daily_limit=daily_limit)
            details_c = (cleaned or {}).get("fias_details") or {}
            if cleaned and cleaned.get("qc") != 2 and (
                cleaned.get("fias_id") or details_c.get("street") or details_c.get("city")
            ):
                qc = cleaned.get("qc")
                qc_house = cleaned.get("qc_house")
                conf = 0.98 if qc == 0 else (0.78 if qc in (1, 3) else 0.45)
                if enriched.city_enriched:
                    conf = min(conf, 0.88)
                if require_house and pre.house_num and qc_house not in (2, 3, 4):
                    conf = min(conf, 0.70)
                is_verified = qc == 0 and conf >= auto_threshold
                cached_row = await upsert_address_cache(
                    db,
                    raw_address=enriched.enriched_text or raw_address,
                    normalized_address=cleaned["value"],
                    source="dadata_clean",
                    confidence=conf,
                    is_verified=is_verified,
                    fias_id=cleaned["fias_id"],
                    postal_code=cleaned["postal_code"],
                    oktmo=cleaned["oktmo"],
                    okato=cleaned["okato"],
                    fias_details=details_c,
                    qc=qc,
                    raw_provider_json=cleaned["raw"],
                    address_type="Административный",
                )
                return _build_resolution(
                    normalized_address=cleaned["value"],
                    confidence=conf,
                    source="dadata_clean",
                    is_verified=is_verified,
                    fias_id=cleaned["fias_id"],
                    gar_object_id=None,
                    postal_code=cleaned["postal_code"],
                    oktmo=cleaned["oktmo"],
                    okato=cleaned["okato"],
                    fias_details=details_c,
                    bsp_address=cached_row.bsp_json,
                )

        # Режим suggest_hybrid или автоматический fallback с /clean на /suggest (если нет Secret-ключа или /clean не сработал)
        suggestions = await suggest_addresses(db, query_for_dadata, count=5, daily_limit=daily_limit)
        best_so_far = max(suggestions, key=lambda item: _score_dadata_candidate(item, pre)) if suggestions else None

        if (not suggestions or (best_so_far and not _is_clean_dadata_house(best_so_far, pre))) and enriched.fias_search_queries:
            tried_queries = {query_for_dadata}
            extra_attempts = 0
            for alt_q in enriched.fias_search_queries:
                if not alt_q or alt_q in tried_queries:
                    continue
                if pre.house_num and pre.house_num.lower() not in alt_q.lower():
                    continue
                tried_queries.add(alt_q)
                more = await suggest_addresses(db, alt_q, count=5, daily_limit=daily_limit)
                extra_attempts += 1
                if more:
                    suggestions.extend(more)
                    best_so_far = max(suggestions, key=lambda item: _score_dadata_candidate(item, pre))
                    if _is_clean_dadata_house(best_so_far, pre):
                        break
                if extra_attempts >= 3:
                    break

        if not suggestions:
            return None

        top = max(suggestions, key=lambda item: _score_dadata_candidate(item, pre))
        details = top["fias_details"]
        has_house_match = _is_clean_dadata_house(top, pre) and bool(
            details.get("house_fias_id") or details.get("house")
        )
        if pre.house_num and not has_house_match:
            conf = 0.55
        elif details.get("house_fias_id") or (pre.house_num and has_house_match and details.get("fias_id")):
            conf = 0.94
        elif details.get("street_fias_id") and not pre.house_num:
            conf = 0.86
        else:
            conf = 0.65

        if enriched.city_enriched:
            conf = min(conf, 0.88)
        if require_house and pre.house_num and not details.get("house_fias_id"):
            conf = min(conf, 0.70)

        is_verified = conf >= auto_threshold
        cached_row = await upsert_address_cache(
            db,
            raw_address=enriched.enriched_text or raw_address,
            normalized_address=top["value"],
            source="dadata_suggest",
            confidence=conf,
            is_verified=is_verified,
            fias_id=top["fias_id"],
            postal_code=top["postal_code"],
            oktmo=top["oktmo"],
            okato=top["okato"],
            fias_details=details,
            raw_provider_json=top["raw"],
            address_type="Административный",
        )
        return _build_resolution(
            normalized_address=top["value"],
            confidence=conf,
            source="dadata_suggest",
            is_verified=is_verified,
            fias_id=top["fias_id"],
            gar_object_id=None,
            postal_code=top["postal_code"],
            oktmo=top["oktmo"],
            okato=top["okato"],
            fias_details=details,
            bsp_address=cached_row.bsp_json,
        )

    async def _try_local_and_fias() -> AddressResolution | None:
        if use_local_gar:
            gar_hit = await lookup_local_gar(db, pre, trgm_threshold=trgm_threshold)
            if gar_hit:
                details = gar_hit["fias_details"]
                conf = float(gar_hit["confidence"])
                is_verified = conf >= auto_threshold
                cached_row = await upsert_address_cache(
                    db,
                    raw_address=enriched.enriched_text or raw_address,
                    normalized_address=gar_hit["normalized_address"],
                    source="local_gar",
                    confidence=conf,
                    is_verified=is_verified,
                    fias_id=gar_hit.get("fias_id"),
                    gar_object_id=gar_hit.get("gar_object_id"),
                    postal_code=gar_hit.get("postal_code"),
                    oktmo=gar_hit.get("oktmo"),
                    okato=gar_hit.get("okato"),
                    fias_details=details,
                )
                return _build_resolution(
                    normalized_address=gar_hit["normalized_address"],
                    confidence=conf,
                    source="local_gar",
                    is_verified=is_verified,
                    fias_id=gar_hit.get("fias_id"),
                    gar_object_id=gar_hit.get("gar_object_id"),
                    postal_code=gar_hit.get("postal_code"),
                    oktmo=gar_hit.get("oktmo"),
                    okato=gar_hit.get("okato"),
                    fias_details=details,
                    bsp_address=cached_row.bsp_json,
                )

        if use_fias_public:
            fias_hit = await resolve_via_fias_public(pre, enriched.fias_search_queries)
            if fias_hit and fias_hit.get("normalized_address"):
                details = dict(fias_hit["fias_details"])
                conf = float(fias_hit["confidence"])
                if enriched.city_enriched:
                    conf = min(conf, 0.88)
                house_ok = bool(fias_hit.get("house_confirmed", True))
                has_city_or_region_in_input = bool(enriched.inferred_region or enriched.inferred_city or pre.postal_code)
                if not has_city_or_region_in_input and not house_ok:
                    # Не ставим высокую уверенность случайному региону (напр. Бурятия) при отсутствии города во входе
                    conf = min(conf, 0.60)
                is_verified = conf >= auto_threshold and (not require_house or house_ok)
                extra_notes = []
                if not house_ok and pre.house_num:
                    extra_notes.append(f"Дом {pre.house_num} не найден в ГАР ФНС (привязан к улице)")
                cached_row = await upsert_address_cache(
                    db,
                    raw_address=enriched.enriched_text or raw_address,
                    normalized_address=fias_hit["normalized_address"],
                    source="fias_public",
                    confidence=conf,
                    is_verified=is_verified,
                    fias_id=fias_hit.get("fias_id"),
                    gar_object_id=fias_hit.get("gar_object_id"),
                    postal_code=fias_hit.get("postal_code"),
                    oktmo=fias_hit.get("oktmo"),
                    okato=fias_hit.get("okato"),
                    fias_details=details,
                    raw_provider_json=fias_hit.get("raw"),
                )
                return _build_resolution(
                    normalized_address=fias_hit["normalized_address"],
                    confidence=conf,
                    source="fias_public",
                    is_verified=is_verified,
                    fias_id=fias_hit.get("fias_id"),
                    gar_object_id=fias_hit.get("gar_object_id"),
                    postal_code=fias_hit.get("postal_code"),
                    oktmo=fias_hit.get("oktmo"),
                    okato=fias_hit.get("okato"),
                    fias_details=details,
                    bsp_address=cached_row.bsp_json,
                    extra_notes=extra_notes,
                )
        return None

    if prefer_dadata and dadata_auto_active:
        res_dd = await _try_dadata()
        if res_dd:
            return res_dd
        if cached:
            return _resolution_from_cached()
        res_fias = await _try_local_and_fias()
        if res_fias:
            return res_fias
    else:
        if cached:
            return _resolution_from_cached()
        res_fias = await _try_local_and_fias()
        if res_fias:
            return res_fias
        res_dd = await _try_dadata()
        if res_dd:
            return res_dd

    # 5. Unverified fallback (с уже дополненным городом/регионом и перечнем замечаний)
    norm_fallback = enriched.enriched_text or pre.cleaned_full or raw_address
    bsp = build_bsp_address(
        normalized_address=norm_fallback,
        postal_code=pre.postal_code,
        house_number=pre.house_num,
        corpus=pre.corpus,
        building=pre.building,
        flat=pre.flat,
    )
    return _build_resolution(
        normalized_address=norm_fallback,
        confidence=0.45 if (pre.street_norm and enriched.inferred_region) else (0.35 if pre.street_norm else 0.1),
        source="unverified",
        is_verified=False,
        fias_id=None,
        gar_object_id=None,
        postal_code=pre.postal_code,
        oktmo=None,
        okato=None,
        fias_details={},
        bsp_address=bsp,
    )
