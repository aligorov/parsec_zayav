from __future__ import annotations

import copy
import re
import uuid
from typing import Any

# Стандартный словарь сокращённых обозначений распределительных центров (РЦ) и складов сетей.
# Может редактироваться пользователем через веб-интерфейс («Кэш ГАР/ФИАС» -> «Словарь РЦ»).
DEFAULT_RC_ALIASES: list[dict[str, Any]] = [
    {
        "id": "rc_perekrestok_litvinovo",
        "label": "РЦ Перекрёсток Литвиново",
        "keywords": "перекресток литвиново, x5 литвиново, х5 литвиново, рц литвиново",
        "canonical_address": "141142, Московская область, г.о. Щёлково, тер. Логопарк Литвиново, д. 1",
        "enabled": True,
    },
    {
        "id": "rc_lenta_shushary",
        "label": "РЦ Лента Шушары",
        "keywords": "лента шушары, рц лента московское",
        "canonical_address": "196626, г. Санкт-Петербург, п. Шушары, Московское ш., д. 177",
        "enabled": True,
    },
    {
        "id": "rc_lenta_krasnoborskoe",
        "label": "РЦ Лента Красноборское (Тельмана)",
        "keywords": "лента тельмана, лента красноборское, рц красноборское",
        "canonical_address": "187015, Ленинградская область, Тосненский р-н, г.п. Красноборское, зона Тельмана, зд. 1",
        "enabled": True,
    },
    {
        "id": "rc_yandex_podolino",
        "label": "РЦ Яндекс Лавка Подолино",
        "keywords": "яндекс подолино, ял подолино, я.л. подолино, лавка подолино",
        "canonical_address": "141544, Московская область, г.о. Химки, д. Подолино, тер. Логопарк",
        "enabled": True,
    },
    {
        "id": "rc_magnit_kolpino",
        "label": "РЦ Магнит Колпино",
        "keywords": "магнит колпино, тандер колпино, рц колпино",
        "canonical_address": "196650, г. Санкт-Петербург, г. Колпино, ул. Финляндская, д. 17",
        "enabled": True,
    },
    {
        "id": "rc_valishchevo",
        "label": "РЦ Валищево",
        "keywords": "рц валищево, подольск валищево",
        "canonical_address": "142155, Московская область, г.о. Подольск, д. Валищево, тер. промышленного парка Валищево",
        "enabled": True,
    },
    {
        "id": "rc_shushary",
        "label": "РЦ Шушары",
        "keywords": "рц шушары",
        "canonical_address": "196626, г. Санкт-Петербург, п. Шушары, Московское ш., д. 177",
        "enabled": True,
    },
]

_HAS_EXPLICIT_STREET_HOUSE_RE = re.compile(
    r"(?i)\b(?:ул\.|улица|ш\.|шоссе|пр-кт|проспект|пер\.|переулок|б-р|бульвар|пр-д|проезд)\b.*\b(?:д\.|дом|зд\.|стр\.|к\.|корп\.)?\s*\d+"
)


def _norm_tokens(text: str) -> str:
    s = (text or "").lower().replace("ё", "е")
    s = re.sub(r"[^a-zа-я0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _phrase_matches(norm_raw: str, phrase: str) -> bool:
    norm_phrase = _norm_tokens(phrase)
    if not norm_phrase:
        return False
    tokens = norm_phrase.split()
    raw_words = norm_raw.split()
    for tok in tokens:
        # Совпадение по целому слову или префиксу (для окончаний вроде "шушары"/"шушарах")
        if len(tok) >= 4:
            stem = tok[:-1] if len(tok) >= 6 else tok
            if not any(w.startswith(stem) for w in raw_words):
                return False
        else:
            if tok not in raw_words:
                return False
    return True


def normalize_rc_aliases(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if items is None:
        return copy.deepcopy(DEFAULT_RC_ALIASES)
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        label = str(raw.get("label") or "").strip()[:120]
        keywords = str(raw.get("keywords") or "").strip()[:500]
        canonical = str(raw.get("canonical_address") or "").strip()[:500]
        if not label or not keywords or not canonical:
            continue
        item_id = str(raw.get("id") or "").strip()[:64] or f"rc_{uuid.uuid4().hex[:8]}"
        if item_id in seen_ids:
            item_id = f"rc_{uuid.uuid4().hex[:8]}"
        seen_ids.add(item_id)
        out.append(
            {
                "id": item_id,
                "label": label,
                "keywords": keywords,
                "canonical_address": canonical,
                "enabled": bool(raw.get("enabled", True)),
            }
        )
    return out


def resolve_rc_alias(
    raw_text: str,
    aliases: list[dict[str, Any]] | None = None,
) -> tuple[str, str] | None:
    """Если строка — краткое название известного РЦ без полного адреса, возвращает (канонический адрес, метка РЦ)."""
    s = (raw_text or "").strip()
    if not s or len(s) > 160:
        return None
    if _HAS_EXPLICIT_STREET_HOUSE_RE.search(s):
        return None

    norm_raw = _norm_tokens(s)
    if not norm_raw:
        return None

    active_aliases = DEFAULT_RC_ALIASES if aliases is None else aliases
    for entry in active_aliases:
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            continue
        keywords_str = str(entry.get("keywords") or "")
        canonical = str(entry.get("canonical_address") or "").strip()
        label = str(entry.get("label") or "").strip() or "РЦ"
        if not keywords_str or not canonical:
            continue
        for phrase in re.split(r"[,;\n]+", keywords_str):
            if _phrase_matches(norm_raw, phrase):
                return canonical, label
    return None
