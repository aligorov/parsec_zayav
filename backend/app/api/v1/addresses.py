from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_ui_user
from app.core.database import get_db
from app.models.address import AddressCache
from app.schemas.addresses import (
    AddressCacheOut,
    AddressCacheUpsertIn,
    AddressSuggestOut,
    AddressTestRequest,
    AddressTestResponse,
    RcAliasesPayload,
    RcAliasItem,
)
from app.services.address.dadata_client import format_dadata_1c_address, suggest_addresses
from app.services.address.engine import resolve_address, upsert_address_cache
from app.services.address.fias_public_client import suggest_via_fias_public
from app.services.address.preprocessor import preprocess_address
from app.services.address.rc_aliases import DEFAULT_RC_ALIASES, normalize_rc_aliases
from app.services.settings_service import get_setting_group, resolve_dadata_keys, update_setting_group

router = APIRouter(
    prefix="/addresses", tags=["Адреса ФИАС/ГАР"], dependencies=[Depends(get_current_ui_user)]
)


@router.get(
    "/suggest",
    response_model=list[AddressSuggestOut],
    summary="Подсказки адресов (DaData + кэш + ФИАС ФНС)",
    description="Ищет эталонные адреса с приоритетом DaData (при включённом prefer_dadata и наличии API-ключа), локального кэша и публичного ФИАС/ГАР ФНС (`fias.nalog.ru`).",
)
async def autocomplete_address(
    q: str = Query(..., min_length=3, max_length=300, description="Строка поиска адреса"),
    count: int = Query(default=6, ge=1, le=15, description="Максимум вариантов (1..15)"),
    db: AsyncSession = Depends(get_db),
) -> list[AddressSuggestOut]:
    results: list[AddressSuggestOut] = []
    addr_cfg = await get_setting_group(db, "address")
    prefer_dadata = bool(addr_cfg.get("prefer_dadata", True))
    use_fias_public = bool(addr_cfg.get("use_fias_public_api", True))
    dadata_mode = str(addr_cfg.get("dadata_mode", "suggest_ui_only"))
    daily_limit = int(addr_cfg.get("dadata_daily_limit", 10000))
    dadata_api_key, _ = await resolve_dadata_keys(db)

    pat = f"%{q.strip()}%"
    cached = (
        await db.execute(
            select(AddressCache)
            .where(
                AddressCache.is_verified.is_(True),
                AddressCache.normalized_address.ilike(pat),
            )
            .order_by(AddressCache.hit_count.desc())
            .limit(5)
        )
    ).scalars().all()
    if prefer_dadata and dadata_api_key:
        cached = sorted(
            cached,
            key=lambda c: 0 if c.source in ("manual", "dadata_clean", "dadata_suggest") else 1,
        )

    seen_vals: set[str] = set()
    for c in cached[:3]:
        val = c.normalized_address
        if c.source in ("dadata_clean", "dadata_suggest") and isinstance(c.raw_provider_json, dict):
            data_blob = c.raw_provider_json.get("data") if isinstance(c.raw_provider_json.get("data"), dict) else c.raw_provider_json
            val = format_dadata_1c_address(data_blob or {}, val) or val
        seen_vals.add(val)
        results.append(
            AddressSuggestOut(
                value=val,
                short_value=val,
                fias_id=c.fias_id,
                postal_code=c.postal_code,
                oktmo=c.oktmo,
                okato=c.okato,
                fias_details=c.bsp_json or {},
                source="cache",
            )
        )

    async def _append_dadata() -> None:
        if dadata_mode == "disabled" or not dadata_api_key or len(results) >= count:
            return
        dadata_items = await suggest_addresses(db, q, count=count, daily_limit=daily_limit)
        for item in dadata_items:
            if item["value"] in seen_vals or len(results) >= count:
                continue
            seen_vals.add(item["value"])
            results.append(
                AddressSuggestOut(
                    value=item["value"],
                    short_value=item["short_value"],
                    fias_id=item["fias_id"],
                    postal_code=item["postal_code"],
                    oktmo=item["oktmo"],
                    okato=item["okato"],
                    fias_details=item["fias_details"],
                    source="dadata_suggest",
                )
            )

    async def _append_fias_public() -> None:
        if not use_fias_public or len(results) >= count:
            return
        try:
            fias_items = await suggest_via_fias_public(q, count=count)
        except Exception:
            fias_items = []
        for item in fias_items:
            val = item.get("value") or ""
            if not val or val in seen_vals or len(results) >= count:
                continue
            seen_vals.add(val)
            results.append(
                AddressSuggestOut(
                    value=val,
                    short_value=item.get("short_value") or val,
                    fias_id=item.get("fias_id"),
                    postal_code=item.get("postal_code"),
                    oktmo=item.get("oktmo"),
                    okato=item.get("okato"),
                    fias_details=item.get("fias_details") or {},
                    source="fias_public",
                )
            )

    if prefer_dadata and dadata_api_key and dadata_mode != "disabled":
        await _append_dadata()
        await _append_fias_public()
    else:
        await _append_fias_public()
        await _append_dadata()
    return results[:count]


@router.post(
    "/test",
    response_model=AddressTestResponse,
    summary="Тест нормализации и ФИАС-движка",
    description="Очищает строку от ПДн (152-ФЗ), дополняет город/регион, приводит сокращения к стандарту 1С (`г.о.`, `м.р-н`, `вн.тер.г.`, `м.о.`, `г.п.`, `с.п.`), проверяет ФИАС и формирует `BSPAddressDTO`.",
)
async def test_address_engine(
    payload: AddressTestRequest, db: AsyncSession = Depends(get_db)
) -> AddressTestResponse:
    pre = preprocess_address(payload.raw_address)
    res = await resolve_address(db, payload.raw_address)
    return AddressTestResponse(
        raw_address=payload.raw_address,
        cleaned_address=res.cleaned_address or pre.cleaned_full,
        street_norm=pre.street_norm,
        house_num=pre.house_num,
        corpus=pre.corpus,
        building=pre.building,
        flat=pre.flat,
        canonical_key=pre.canonical_key,
        normalized_address=res.normalized_address,
        confidence=res.confidence,
        source=res.source,
        needs_review=res.needs_review,
        fias_id=res.fias_id,
        postal_code=res.postal_code,
        extracted_comment=res.extracted_comment,
        issues=res.issues,
        bsp_address=res.bsp_address,
    )


@router.get("/cache", response_model=list[AddressCacheOut], summary="Просмотр локального кэша адресов")
async def list_cache(
    q: str | None = Query(default=None, description="Фильтр по строке адреса"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[AddressCacheOut]:
    stmt = select(AddressCache).order_by(AddressCache.hit_count.desc(), AddressCache.updated_at.desc())
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            AddressCache.normalized_address.ilike(pat) | AddressCache.raw_sample.ilike(pat)
        )
    rows = (await db.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return [AddressCacheOut.model_validate(r) for r in rows]


@router.post("/cache", response_model=AddressCacheOut, summary="Добавить или обновить эталон адреса в кэше")
async def upsert_cache(
    payload: AddressCacheUpsertIn, db: AsyncSession = Depends(get_db)
) -> AddressCacheOut:
    entry = await upsert_address_cache(
        db,
        raw_address=payload.raw_sample,
        normalized_address=payload.normalized_address,
        source="manual",
        confidence=1.0 if payload.is_verified else 0.7,
        is_verified=payload.is_verified,
        fias_id=payload.fias_id,
        postal_code=payload.postal_code,
        oktmo=payload.oktmo,
        okato=payload.okato,
        fias_details=payload.fias_details,
    )
    await db.commit()
    await db.refresh(entry)
    return AddressCacheOut.model_validate(entry)


@router.delete("/cache/{entry_id}", summary="Удалить запись из кэша адресов")
async def delete_cache_entry(entry_id: UUID, db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    entry = await db.get(AddressCache, entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Запись кэша не найдена")
    await db.delete(entry)
    await db.commit()
    return {"status": "deleted"}


@router.get(
    "/rc-aliases",
    response_model=RcAliasesPayload,
    summary="Словарь алиасов РЦ и складов",
    description="Возвращает текущий список сокращённых обозначений распределительных центров (РЦ), раскрываемых в полные адреса до обращения в ФИАС/DaData.",
)
async def get_rc_aliases(db: AsyncSession = Depends(get_db)) -> RcAliasesPayload:
    cfg = await get_setting_group(db, "rc_aliases")
    raw_items = cfg.get("items") if isinstance(cfg, dict) else None
    normalized = normalize_rc_aliases(raw_items if isinstance(raw_items, list) else None)
    return RcAliasesPayload(items=[RcAliasItem(**item) for item in normalized])


@router.put(
    "/rc-aliases",
    response_model=RcAliasesPayload,
    summary="Сохранить словарь алиасов РЦ",
    description="Обновляет список алиасов РЦ и складов. Новые правила сразу начинают применяться при разборе входящих заявок и в песочнице адресов.",
)
async def save_rc_aliases(
    payload: RcAliasesPayload, db: AsyncSession = Depends(get_db)
) -> RcAliasesPayload:
    normalized = normalize_rc_aliases([item.model_dump() for item in payload.items])
    await update_setting_group(db, "rc_aliases", {"items": normalized})
    await db.commit()
    return RcAliasesPayload(items=[RcAliasItem(**item) for item in normalized])


@router.post(
    "/rc-aliases/reset",
    response_model=RcAliasesPayload,
    summary="Сбросить словарь алиасов РЦ к стандартному",
    description="Восстанавливает встроенный список типовых распределительных центров (Лента, Перекрёсток, Яндекс Лавка, Магнит, Валищево, Шушары).",
)
async def reset_rc_aliases(db: AsyncSession = Depends(get_db)) -> RcAliasesPayload:
    normalized = normalize_rc_aliases(DEFAULT_RC_ALIASES)
    await update_setting_group(db, "rc_aliases", {"items": normalized})
    await db.commit()
    return RcAliasesPayload(items=[RcAliasItem(**item) for item in normalized])
