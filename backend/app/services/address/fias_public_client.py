from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import httpx

from app.services.address.enricher import (
    abbreviate_1c_address,
    canonical_1c_mun_type,
    is_non_address_org_only,
)
from app.services.address.preprocessor import PreprocessedAddress, preprocess_address

logger = logging.getLogger(__name__)

FIAS_TOKEN_URL = "https://fias.nalog.ru/Home/GetSpasSettings"
FIAS_SPAS_BASE = "https://fias-public-service.nalog.ru/api/spas/v2.0"

_TOKEN_CACHE: dict[str, Any] = {"token": "", "fetched_at": 0.0}
_TOKEN_LOCK = asyncio.Lock()
_SEMAPHORE = asyncio.Semaphore(4)


async def _get_spas_token(client: httpx.AsyncClient, force_refresh: bool = False) -> str | None:
    now = time.monotonic()
    if not force_refresh and _TOKEN_CACHE["token"] and (now - _TOKEN_CACHE["fetched_at"]) < 1500:
        return str(_TOKEN_CACHE["token"])

    async with _TOKEN_LOCK:
        now = time.monotonic()
        if not force_refresh and _TOKEN_CACHE["token"] and (now - _TOKEN_CACHE["fetched_at"]) < 1500:
            return str(_TOKEN_CACHE["token"])
        try:
            resp = await client.get(FIAS_TOKEN_URL, params={"url": "https://fias.nalog.ru/"})
            if resp.status_code != 200:
                logger.warning("FIAS public token status %s", resp.status_code)
                return None
            tok = resp.json().get("Token")
            if tok:
                _TOKEN_CACHE["token"] = tok
                _TOKEN_CACHE["fetched_at"] = now
                return str(tok)
        except Exception as exc:
            logger.warning("FIAS public token fetch error: %s", exc)
    return None


async def _spas_request(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    for attempt in range(2):
        tok = await _get_spas_token(client, force_refresh=(attempt == 1))
        if not tok:
            return None
        headers = {
            "accept": "application/json",
            "master-token": tok,
            "Content-Type": "application/json",
        }
        try:
            async with _SEMAPHORE:
                if method == "GET":
                    resp = await client.get(f"{FIAS_SPAS_BASE}/{path}", params=params, headers=headers)
                else:
                    resp = await client.post(f"{FIAS_SPAS_BASE}/{path}", json=json_body, headers=headers)
            if resp.status_code in (401, 403) and attempt == 0:
                continue
            if resp.status_code != 200:
                logger.debug("FIAS SPAS %s -> %s", path, resp.status_code)
                return None
            return resp.json()
        except Exception as exc:
            logger.warning("FIAS SPAS %s failed: %s", path, exc)
            return None
    return None


def _extract_details_from_spas_item(addr: dict[str, Any]) -> dict[str, Any]:
    ad = addr.get("address_details") or {}
    hierarchy = addr.get("hierarchy") or []
    lvl_raw = addr.get("object_level_id")
    fias_level = int(lvl_raw) if lvl_raw not in (None, "") and str(lvl_raw).isdigit() else None
    details: dict[str, Any] = {
        "postal_code": ad.get("postal_code"),
        "okato": ad.get("okato"),
        "oktmo": ad.get("oktmo"),
        "fias_id": addr.get("object_guid"),
        "fias_level": fias_level,
    }

    for node in hierarchy:
        lvl = node.get("object_level_id")
        obj_type = node.get("object_type")
        guid = node.get("object_guid")
        name = node.get("name") or ""
        short_type = (node.get("type_short_name") or "").strip()

        if lvl == 1 or obj_type == "region":
            details["region"] = name
            details["region_type"] = abbreviate_1c_address(short_type) or short_type
            details["region_fias_id"] = guid
        elif lvl == 2:
            short_1c, full_1c = canonical_1c_mun_type(short_type or node.get("type_name"))
            details["area"] = name
            details["area_type"] = short_1c or short_type
            details["area_type_full"] = full_1c
            details["area_fias_id"] = guid
        elif lvl == 3:
            short_1c, full_1c = canonical_1c_mun_type(short_type or node.get("type_name"))
            details["mun_district"] = name
            details["mun_district_type"] = short_1c or short_type
            details["mun_district_type_full"] = full_1c
            details["mun_district_fias_id"] = guid
        elif lvl == 4 or obj_type == "city_district":
            details["city_district"] = name
        elif lvl == 5:
            details["city"] = name
            details["city_type"] = abbreviate_1c_address(short_type) or short_type
            details["city_fias_id"] = guid
        elif lvl == 6:
            short_1c, _ = canonical_1c_mun_type(short_type)
            details["settlement"] = name
            details["settlement_type"] = short_1c or abbreviate_1c_address(short_type) or short_type
            details["settlement_fias_id"] = guid
        elif lvl == 8:
            details["street"] = name
            details["street_type"] = abbreviate_1c_address(short_type) or short_type
            details["street_fias_id"] = guid
        elif lvl == 10 or obj_type == "house":
            details["house"] = node.get("number") or ""
            details["house_type_full"] = node.get("type_name") or "Дом"
            details["house_fias_id"] = guid
            for num_k, type_k in (("add_number1", "add_type1_short_name"), ("add_number2", "add_type2_short_name")):
                anum = node.get(num_k)
                atype = (node.get(type_k) or "").lower()
                if anum:
                    if "к" in atype:
                        details["corpus"] = str(anum)
                    elif "стр" in atype or "соор" in atype:
                        details["building"] = str(anum)

    # Для городов федерального значения заполняем city, если оно пусто на уровне 5
    if not details.get("city") and details.get("region") in ("Москва", "Санкт-Петербург", "Севастополь"):
        details["city"] = details["region"]
        details["city_type"] = "г."
        details["city_fias_id"] = details.get("region_fias_id")

    return details


_GENERIC_ADDR_TOKENS = {
    "область",
    "обл",
    "край",
    "республика",
    "респ",
    "район",
    "р-н",
    "округ",
    "поселение",
    "сельское",
    "городское",
    "город",
    "г",
    "поселок",
    "посёлок",
    "пос",
    "п",
    "пгт",
    "гп",
    "дп",
    "дачный",
    "нп",
    "населенный",
    "населённый",
    "пункт",
    "станица",
    "ст-ца",
    "хутор",
    "х",
    "деревня",
    "дер",
    "д",
    "село",
    "с",
    "улица",
    "ул",
    "проспект",
    "просп",
    "пр-кт",
    "проезд",
    "пр-д",
    "шоссе",
    "ш",
    "переулок",
    "пер",
    "бульвар",
    "б-р",
    "набережная",
    "наб",
    "площадь",
    "пл",
    "линия",
    "микрорайон",
    "мкр",
    "квартал",
    "кв-л",
    "дом",
    "владение",
    "влд",
    "строение",
    "стр",
    "сооружение",
    "соор",
    "корпус",
    "корп",
    "к",
    "квартира",
    "кв",
    "комната",
    "комн",
    "помещение",
    "пом",
    "офис",
    "оф",
    "этаж",
    "эт",
    "федерация",
    "российская",
    "россия",
    "вн",
    "тер",
    "мо",
    "м",
    "го",
}


def _extract_key_street_tokens(expected: PreprocessedAddress) -> list[str]:
    """Возвращает ключевые значимые слова адреса (улица, НП) после региона/района для защиты от ложных совпадений."""
    parts = [p.strip().lower() for p in re.split(r"[,;]+", expected.cleaned_full or expected.raw) if p.strip()]
    tokens: list[str] = []
    short_tokens: list[str] = []
    skip_extra = {"ооо", "оао", "зао", "пао", "ао", "тд", "тк", "гк", "ип"}
    for part in parts:
        # Пропускаем индекс, субъект РФ, муниципальный район и чисто домовые части
        if re.fullmatch(r"\d{6}", part):
            continue
        if re.search(r"\b(?:область|обл\.?|край|республика|респ\.?|район|р-н|округ|поселение)\b", part):
            continue
        for w in re.findall(r"[а-яёa-z\-]+", part):
            w_norm = w.replace("ё", "е").strip("-")
            if w_norm in _GENERIC_ADDR_TOKENS or w_norm in skip_extra:
                continue
            if len(w_norm) >= 4:
                tokens.append(w_norm)
            elif len(w_norm) >= 3:
                short_tokens.append(w_norm)
    return list(dict.fromkeys(tokens or short_tokens))


def _hint_target_segment(hint_low: str) -> str:
    """Возвращает последний адресный сегмент (улица или НП) без номеров дома/квартиры/строения."""
    segments = [s.strip() for s in hint_low.split(",") if s.strip()]
    house_seg_re = re.compile(
        r"^(?:д\.|дом|зд\.|вл\.|влд\.|владение|к\.|корп\.|корпус|стр\.|строение|соор\.|сооружение|кв\.|квартира|комн\.|комната|оф\.|офис|пом\.|помещение|эт\.|этаж|\d)"
    )
    non_house = [s for s in segments if not house_seg_re.match(s)]
    # Иногда в конце "дом 145 строение 1", а перед ним "шоссе Московское"
    if not non_house:
        return hint_low
    return non_house[-1]


def _score_house_hint(hint_name: str, expected: PreprocessedAddress) -> float:
    hint_pre = preprocess_address(hint_name)
    hint_low = hint_name.lower().replace("ё", "е")
    target_seg = _hint_target_segment(hint_low)
    # Сегмент, свободный от "муниципальный район / сельское поселение / область" (чтобы не путать "Харовск" с "Харовский район")
    non_district_low = ", ".join(
        s
        for s in (x.strip() for x in hint_low.split(","))
        if s and not re.search(r"\b(?:область|обл\.?|край|республика|район|м\.р-н|с\.п\.|сельское поселение)\b", s)
    )
    score = 0.0
    if hint_pre.flat and not expected.flat:
        # Никогда не выбираем квартиру/офис ("дом 4, квартира 47"), если искали номер дома ("д. 47")
        return -2.0

    # Обязательно проверяем, что улица / целевой НП из запроса совпадают ИМЕННО с улицей/НП подсказки (а не с названием района/с.п.)
    key_tokens = _extract_key_street_tokens(expected)
    if not key_tokens:
        return -1.0
    anchor = key_tokens[-1]
    anchor_stem = anchor[:5] if len(anchor) >= 6 else anchor
    if anchor_stem not in target_seg:
        return -2.0
    matched_cnt = 0
    for tok in key_tokens:
        stem = tok[:5] if len(tok) >= 6 else tok
        if stem in non_district_low or (tok == key_tokens[0] and stem in hint_low):
            matched_cnt += 1
    if len(key_tokens) >= 2 and matched_cnt < len(key_tokens):
        score -= 0.75 * (len(key_tokens) - matched_cnt)
    else:
        score += 0.20 * (matched_cnt / len(key_tokens))

    if expected.house_num:
        if hint_pre.house_num == expected.house_num:
            score += 0.60
        elif re.sub(r"[А-ЯA-Z]+$", "", hint_pre.house_num) == re.sub(r"[А-ЯA-Z]+$", "", expected.house_num):
            score += 0.30
        else:
            return -1.0
    else:
        # Если в исходном адресе нет номера дома (например "д. Литвиново"), штрафуем конкретные дома/строения
        if hint_pre.house_num or hint_pre.building or hint_pre.corpus:
            score -= 0.50

    # Проверяем совпадение типа улицы ("ул." предпочтительнее "проезд" если во входе указана улица)
    exp_low = (expected.cleaned_full or expected.raw).lower()
    if ("ул." in exp_low or "улица" in exp_low) and ("ул." in hint_low or "улица" in hint_low):
        score += 0.10

    # Проверяем совпадение корпуса/строения (в ГАР стр. и к. иногда взаимозаменяемы)
    if expected.building:
        if hint_pre.building == expected.building:
            score += 0.25
        elif hint_pre.corpus == expected.building:
            score += 0.15
        elif not hint_pre.building and not hint_pre.corpus:
            score += 0.0
        else:
            score -= 0.35

    if expected.corpus:
        if hint_pre.corpus == expected.corpus:
            score += 0.25
        elif hint_pre.building == expected.corpus:
            score += 0.15
        elif hint_pre.corpus or hint_pre.building:
            score -= 0.35

    # Предпочитаем прямой адрес (если во входе нет "д. Мешково" / "д. Романцево" / "д. Крёкшино")
    if expected.street_norm:
        exp_words = {w for w in expected.street_norm.split() if len(w) > 3}
        hint_words = set(hint_pre.street_norm.split())
        if exp_words:
            overlap = len(exp_words & hint_words) / max(len(exp_words), 1)
            score += 0.2 * overlap
        extra_villages = len(
            [
                w
                for w in ("мешково", "власово", "крекшино", "романцево", "толстопальцево", "марушкино")
                if w in hint_pre.street_norm and w not in expected.street_norm
            ]
        )
        score -= 0.85 * extra_villages
        # Если в Москве/СПб во входе не указана деревня/посёлок ("д. ..."), но подсказка из Новой Москвы/пригорода — штрафуем
        if re.search(r"\bг\.?\s*(?:москва|санкт-петербург)\b", exp_low) and not re.search(
            r"(?:^|,\s*)(?:д|п|пос|с)\.\s*[а-яё]", exp_low
        ):
            if re.search(r",\s*(?:д|п|пос|с)\.\s*[а-яё]", hint_low) and "шушары" not in hint_low:
                score -= 0.45

    return score


async def suggest_via_fias_public(query: str, count: int = 6) -> list[dict[str, Any]]:
    """Быстрый бесплатный автоподбор адресов через публичный ФИАС/ГАР ФНС."""
    q = (query or "").strip()
    if len(q) < 3:
        return []

    async with httpx.AsyncClient(timeout=8.0) as client:
        data = await _spas_request(
            client,
            "GET",
            "GetAddressHint",
            params={"search_string": q, "address_type": 2},
        )
        hints = (data or {}).get("hints") or []
        results: list[dict[str, Any]] = []
        for h in hints[:count]:
            oid = h.get("object_id")
            det = await _spas_request(
                client,
                "GET",
                "GetAddressItemById",
                params={"object_id": oid, "address_type": 2},
            )
            addrs = (det or {}).get("addresses") or []
            if addrs:
                details = _extract_details_from_spas_item(addrs[0])
                full_val = abbreviate_1c_address(addrs[0].get("full_name") or h.get("full_name") or "")
                results.append(
                    {
                        "value": full_val,
                        "short_value": abbreviate_1c_address(h.get("full_name") or "") or full_val,
                        "fias_id": details.get("fias_id"),
                        "postal_code": details.get("postal_code"),
                        "oktmo": details.get("oktmo"),
                        "okato": details.get("okato"),
                        "fias_details": details,
                    }
                )
            else:
                results.append(
                    {
                        "value": h.get("full_name") or "",
                        "short_value": h.get("full_name") or "",
                        "fias_id": None,
                        "postal_code": None,
                        "oktmo": None,
                        "okato": None,
                        "fias_details": {},
                    }
                )
        return results


async def resolve_via_fias_public(
    expected_pre: PreprocessedAddress,
    queries: list[str],
) -> dict[str, Any] | None:
    """Многоступенчатый поиск и верификация адреса в официальном ФИАС/ГАР ФНС (бесплатно)."""
    if not queries or is_non_address_org_only(expected_pre.raw, expected_pre.cleaned_full):
        return None

    async with httpx.AsyncClient(timeout=8.0) as client:
        best_house_hint: dict[str, Any] | None = None
        best_house_score = -999.0

        # Шаг 1: ищем по всем поисковым запросам (от точного до "<город>, <улица>")
        for q in queries:
            data = await _spas_request(
                client,
                "GET",
                "GetAddressHint",
                params={"search_string": q, "address_type": 2},
            )
            hints = (data or {}).get("hints") or []
            for h in hints[:12]:
                sc = _score_house_hint(h.get("full_name") or "", expected_pre)
                if sc > best_house_score:
                    best_house_score = sc
                    best_house_hint = h
            if best_house_hint and best_house_score >= 0.70:
                break

        if best_house_hint and best_house_score >= 0.45:
            det = await _spas_request(
                client,
                "GET",
                "GetAddressItemById",
                params={"object_id": best_house_hint["object_id"], "address_type": 2},
            )
            addrs = (det or {}).get("addresses") or []
            if addrs:
                item = addrs[0]
                details = _extract_details_from_spas_item(item)
                has_exact_house = bool(details.get("house_fias_id"))
                conf = 0.94 if (has_exact_house and best_house_score >= 0.70) else 0.84
                raw_full = item.get("full_name") or best_house_hint.get("full_name") or ""
                return {
                    "normalized_address": abbreviate_1c_address(raw_full),
                    "fias_id": details.get("fias_id"),
                    "gar_object_id": item.get("object_id"),
                    "postal_code": details.get("postal_code"),
                    "oktmo": details.get("oktmo"),
                    "okato": details.get("okato"),
                    "fias_details": details,
                    "confidence": conf,
                    "raw": item,
                    "house_confirmed": has_exact_house and best_house_score >= 0.70,
                }

        # Шаг 2: fallback до уровня улицы / НП, затем проверяем дочерние дома через GetAddressItems
        s_items: list[dict[str, Any]] = []
        street_queries = list(dict.fromkeys(queries[-2:])) if len(queries) >= 2 else [queries[-1]]
        for sq in street_queries:
            h_data = await _spas_request(
                client,
                "GET",
                "GetAddressHint",
                params={"search_string": sq, "address_type": 2},
            )
            hints = (h_data or {}).get("hints") or []
            for h in hints[:6]:
                if _score_house_hint(h.get("full_name") or "", expected_pre) >= -0.4:
                    det = await _spas_request(
                        client,
                        "GET",
                        "GetAddressItemById",
                        params={"object_id": h["object_id"], "address_type": 2},
                    )
                    s_items.extend((det or {}).get("addresses") or [])
            s_data = await _spas_request(
                client,
                "GET",
                "SearchAddressItems",
                params={"search_string": sq, "address_type": 2},
            )
            s_items.extend((s_data or {}).get("addresses") or [])
            if any(_score_house_hint(x.get("full_name") or "", expected_pre) >= 0.0 for x in s_items):
                break

        if not s_items:
            return None

        # Берём элемент с максимальным совпадением ключевых слов (город + улица/деревня) и глубиной
        street_item = max(
            s_items,
            key=lambda x: (
                _score_house_hint(x.get("full_name") or "", expected_pre),
                int(x.get("object_level_id") or 0),
            ),
        )
        if _score_house_hint(street_item.get("full_name") or "", expected_pre) <= -0.5:
            return None
        if expected_pre.house_num and street_item.get("path"):
            base_num = re.match(r"^\d+", expected_pre.house_num)
            if base_num:
                kids_data = await _spas_request(
                    client,
                    "POST",
                    "GetAddressItems",
                    json_body={
                        "path": street_item["path"],
                        "address_type": 2,
                        "name_part": base_num.group(0),
                    },
                )
                kids = (kids_data or {}).get("addresses") or []
                for kid in kids:
                    sc = _score_house_hint(kid.get("full_name") or "", expected_pre)
                    if sc >= 0.60:
                        k_det = await _spas_request(
                            client,
                            "GET",
                            "GetAddressItemById",
                            params={"object_id": kid["object_id"], "address_type": 2},
                        )
                        k_addrs = (k_det or {}).get("addresses") or []
                        k_obj = k_addrs[0] if k_addrs else kid
                        details = _extract_details_from_spas_item(k_obj)
                        return {
                            "normalized_address": abbreviate_1c_address(k_obj.get("full_name") or ""),
                            "fias_id": details.get("fias_id"),
                            "gar_object_id": k_obj.get("object_id"),
                            "postal_code": details.get("postal_code"),
                            "oktmo": details.get("oktmo"),
                            "okato": details.get("okato"),
                            "fias_details": details,
                            "confidence": 0.92,
                            "raw": k_obj,
                            "house_confirmed": True,
                        }

        # Точный дом в ГАР отсутствует (например 1А vs 1), но улица/НП подтверждены
        det = await _spas_request(
            client,
            "GET",
            "GetAddressItemById",
            params={"object_id": street_item["object_id"], "address_type": 2},
        )
        full_street_obj = ((det or {}).get("addresses") or [street_item])[0]
        details = _extract_details_from_spas_item(full_street_obj)
        street_full = full_street_obj.get("full_name") or ""
        composed_full = street_full
        if expected_pre.house_num:
            has_same_house = bool(
                re.search(
                    rf"(?:^|,\s*)(?:д\.|дом|зд\.|влд\.)\s*{re.escape(expected_pre.house_num)}(?=\s*(?:,|стр\.|к\.|$))",
                    street_full,
                    re.IGNORECASE,
                )
            )
            if not details.get("house_fias_id") and not has_same_house:
                composed_full += f", д. {expected_pre.house_num}"
        if expected_pre.corpus and not details.get("corpus") and not re.search(rf"\b(?:к|корп)\.?\s*{re.escape(expected_pre.corpus)}\b", composed_full, re.I):
            composed_full += f", к. {expected_pre.corpus}"
        if expected_pre.building and not details.get("building") and not re.search(rf"\b(?:стр|соор|с)\.?\s*{re.escape(expected_pre.building)}\b", composed_full, re.I):
            composed_full += f", стр. {expected_pre.building}"
        return {
            "normalized_address": abbreviate_1c_address(composed_full),
            "fias_id": details.get("fias_id"),
            "gar_object_id": full_street_obj.get("object_id"),
            "postal_code": details.get("postal_code"),
            "oktmo": details.get("oktmo"),
            "okato": details.get("okato"),
            "fias_details": details,
            "confidence": 0.78 if (expected_pre.house_num or expected_pre.building) else 0.88,
            "raw": full_street_obj,
            "house_confirmed": not bool(expected_pre.house_num or expected_pre.building),
        }
