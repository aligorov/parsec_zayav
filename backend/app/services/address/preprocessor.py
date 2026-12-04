from __future__ import annotations

import inspect
import logging
import re
from dataclasses import dataclass
from functools import lru_cache

logger = logging.getLogger(__name__)

# Совместимость устаревшей зависимости pymorphy2 (внутри natasha) с Python 3.12+
if not hasattr(inspect, "getargspec"):
    from collections import namedtuple

    _ArgSpec = namedtuple("ArgSpec", ["args", "varargs", "keywords", "defaults"])

    def _getargspec_compat(func):  # type: ignore[no-untyped-def]
        spec = inspect.getfullargspec(func)
        return _ArgSpec(spec.args, spec.varargs, spec.varkw, spec.defaults)

    inspect.getargspec = _getargspec_compat  # type: ignore[attr-defined]


PHONE_RE = re.compile(
    r"(?:тел(?:ефон)?\.?|т\.|моб\.?|конт\.?\s*тел\.?)?\s*[:\-]?\s*(?:\+7|8|7)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PAREN_COMMENT_RE = re.compile(
    r"\(([^)]*(?:вход|двор|торец|торца|ворота|шлагбаум|домофон|код|звон|до\s+\d|после\s+\d|прием|приём|склад|этаж|кпп|ук\s+|яндекс)[^)]*)(?:\)|$)",
    re.IGNORECASE,
)
TAIL_COMMENT_RE = re.compile(
    r"(?:[,;.]\s*|\s+)(?:(?:контакт(?:ное\s+лицо|ы)?(?:\s+на\s+\S+)?|получатель|приемка|приёмка|загрузка|выгрузка|окно|домофон|код|ориентир|график|время\s+работы|заезд|вход|тел\.?)\s*[:\-]?.*$)",
    re.IGNORECASE,
)
POSTAL_RE = re.compile(r"(?:^|[\s,])([1-6]\d{5})(?=$|[\s,])")

HOUSE_RE = re.compile(
    r"(?:^|[\s,])(?:д\.?|дом(?:\s*№)?|влд\.?|вл\.?|зд\.?|владение|уч\.?|участок)\s*\.?\s*([0-9]+(?:\s*[А-Яа-яA-Za-z](?=\s*(?:[,;.]|$)))?(?:[/-][0-9]+[А-Яа-яA-Za-z]?)?)",
    re.IGNORECASE,
)
CORPUS_RE = re.compile(
    r"(?:^|[\s,])(?:к\.?|корп\.?|корпус)\s*\.?\s*([0-9]+[А-Яа-яA-Za-z]?)",
    re.IGNORECASE,
)
BUILDING_RE = re.compile(
    r"(?:^|[\s,])(?:с\.?|стр\.?|строение|соор\.?|сооружение)\s*\.?\s*([0-9]+[А-Яа-яA-Za-z]?)",
    re.IGNORECASE,
)
LITER_RE = re.compile(
    r"(?:^|[\s,])(?:лит\.\s*|литера\s+|лит\s+)(?:№\s*)?([А-Яа-яA-Za-z0-9]{1,5})(?=\s*(?:[,;.]|$))",
    re.IGNORECASE,
)
FLAT_RE = re.compile(
    r"(?:^|[\s,])(?:кв\.?|квартира|оф\.?|офис|пом\.?|помещ\.?|помещение|комн\.?|ком\.?|комната|пав\.?|павильон|бокс)\s*\.?\s*([0-9A-Za-zА-Яа-яIVX/-]+)",
    re.IGNORECASE,
)
FLOOR_RE = re.compile(
    r"(?:^|[\s,])(?:эт\.?|этаж)\s*\.?\s*(-?[0-9]+(?:/[0-9]+)?)",
    re.IGNORECASE,
)
WAREHOUSE_DETAIL_RE = re.compile(
    r"(?:^|[\s,;]+)((?:блок|чз\.?|часть\s+здания|пом\.?|помещ\.?|помещение|ворота|рампа|док|секция|ячейка|пандус)(?:\s*\.?\s*|\s+№\s*)\d+[0-9А-Яа-яA-Za-z/-]*)",
    re.IGNORECASE,
)
INDUSTRIAL_STREET_HINT_RE = re.compile(
    r"(?:ш\.|шоссе|промзона|тер\.|парк|склад|рц\b|база|тракт|магистраль|пр-д|проезд|тупик|зона)",
    re.IGNORECASE,
)
TRAILING_TWO_NUMS_RE = re.compile(
    r",\s*([0-9]+[А-Яа-яA-Za-z]?)\s*,\s*([0-9]+[А-Яа-яA-Za-z]?)\s*$"
)

ABBREV_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bг\.\s*", re.IGNORECASE), "г "),
    (re.compile(r"\bгород\b", re.IGNORECASE), "г"),
    (re.compile(r"\bпос[её]лок\s+городского\s+типа\b|\bп\.?\s*г\.?\s*т\.?", re.IGNORECASE), "пгт"),
    (re.compile(r"\bдачный\s+пос[её]лок\b|\bдп\.?(?=\s|,|;|$)", re.IGNORECASE), "дп"),
    (re.compile(r"\bнасел[её]нный\s+пункт\b|\bн\.?\s*п\.?(?=\s|,|;|$)", re.IGNORECASE), "нп"),
    (re.compile(r"\bпос\.?\b|\bп\.\b|\bпоселок\b|\bпосёлок\b", re.IGNORECASE), "п"),
    (re.compile(r"\bсело\b|\bс\.\s*(?=[А-ЯЁа-яё])", re.IGNORECASE), "с "),
    (re.compile(r"\bдер\.?\b|\bд\.\s*(?=[А-ЯЁа-яё])|\bдеревня\b", re.IGNORECASE), "д "),
    (re.compile(r"\bстаница\b|\bст-ца\.?", re.IGNORECASE), "ст-ца"),
    (re.compile(r"\bхутор\b|\bх\.\s*(?=[А-ЯЁа-яё])", re.IGNORECASE), "х "),
    (re.compile(r"\bобл\.?\b", re.IGNORECASE), "обл"),
    (re.compile(r"\bобласть\b", re.IGNORECASE), "обл"),
    (re.compile(r"\bр-н\b", re.IGNORECASE), "р-н"),
    (re.compile(r"\bрайон\b", re.IGNORECASE), "р-н"),
    (re.compile(r"\bул\.?\b", re.IGNORECASE), "ул"),
    (re.compile(r"\bулица\b", re.IGNORECASE), "ул"),
    (re.compile(r"\bпр-?кт\.?\b|\bпросп\.?\b|\bпр\.?\b|\bпроспект\b", re.IGNORECASE), "пр-кт"),
    (re.compile(r"\bпр-?д\.?\b|\bпроезд\b", re.IGNORECASE), "пр-д"),
    (re.compile(r"\bпер\.?\b|\bпереулок\b", re.IGNORECASE), "пер"),
    (re.compile(r"\bш\.?\b|\bшоссе\b", re.IGNORECASE), "ш"),
    (re.compile(r"\bбул\.?\b|\bб-р\.?\b|\bбульвар\b", re.IGNORECASE), "б-р"),
    (re.compile(r"\bнаб\.?\b|\bнабережная\b", re.IGNORECASE), "наб"),
    (re.compile(r"\bпл\.?\b|\bплощадь\b", re.IGNORECASE), "пл"),
    (re.compile(r"\bлиния\b", re.IGNORECASE), "линия"),
    (re.compile(r"\bмкр\.?\b|\bмкр-н\b|\bмикрорайон\b", re.IGNORECASE), "мкр"),
    (re.compile(r"\bкв-л\.?\b|\bквартал\b", re.IGNORECASE), "кв-л"),
]


@lru_cache(maxsize=1)
def _get_names_extractor():
    try:
        from natasha import MorphVocab, NamesExtractor

        return NamesExtractor(MorphVocab())
    except Exception as exc:
        logger.warning("Natasha NamesExtractor unavailable: %s", exc)
        return None


@dataclass
class PreprocessedAddress:
    raw: str
    cleaned_full: str
    street_norm: str
    postal_code: str | None
    house_num: str
    corpus: str
    building: str
    liter: str
    flat: str
    canonical_key: str
    extracted_comment: str | None


FIO_FALLBACK_RE = re.compile(
    r"\b[А-ЯЁ][а-яё]+(?:ов|ова|ев|ева|ин|ина|ский|ская|цкий|цкая|ых|их)\s+[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+(?:ич|на|оглы|кызы))?\b"
)


NON_PERSON_MARKERS = (
    "склад",
    "грандо",
    "яндекс",
    "лавка",
    "перекрест",
    "магнит",
    "светофор",
    "хладокомбинат",
    "шушар",
    "московск",
    "ленинград",
    "федоровск",
    "аббакумов",
    "рябинов",
    "долгопруд",
    "северн",
    "шоссе",
    "проезд",
    "район",
    "поселен",
    "област",
    "улиц",
    "строен",
)


_PERSON_STOP_PREFIX_RE = re.compile(
    r"(?:ооо|оао|зао|пао|ао|тд|тк|гк|ип|нпо|ул\.?|пр-?кт|пр-?д|пер\.?|пл\.?|б-р|ш\.?|г\.?|д\.?|с\.?|х\.?|пос\.?|пгт|ст-ца|тер\.?|«|\")\s*$",
    re.IGNORECASE,
)


def _strip_person_names(text: str) -> tuple[str, list[str]]:
    """Удаляет ФИО из адресной строки (защита ПДн по 152-ФЗ перед внешними API)."""
    if not text:
        return "", []
    # Не вырезаем слова из строк юрлиц ("ООО Сигнал", "ТД Перекресток", "х. Ивлев")
    if re.search(r"\b(?:ооо|оао|зао|пао|ао|тд|тк|ип)\b", text, re.IGNORECASE) and not re.search(
        r"(?:контакт|тел\.?|водитель|менеджер|получатель)", text, re.IGNORECASE
    ):
        return text, []

    extractor = _get_names_extractor()
    if extractor is None:
        found: list[str] = []
        cleaned = text
        for m in reversed(list(FIO_FALLBACK_RE.finditer(text))):
            prefix = text[max(0, m.start() - 18) : m.start()]
            if _PERSON_STOP_PREFIX_RE.search(prefix):
                continue
            found.append(m.group(0))
            cleaned = cleaned[: m.start()] + " " + cleaned[m.end() :]
        return cleaned, list(reversed(found))
    found_names: list[str] = []
    spans: list[tuple[int, int]] = []
    try:
        for match in extractor(text):
            fact = match.fact
            parts = [p for p in (fact.first, fact.last, fact.middle) if p]
            if len(parts) < 2 or not fact.first:
                continue
            snippet = text[match.start : match.stop]
            low_snip = snippet.lower()
            if any(marker in low_snip for marker in NON_PERSON_MARKERS):
                continue
            # Исключаем топонимы/прилагательные среднего и мн. рода (Шушары, Московское, Грандо)
            if any(p.lower().endswith(("ое", "ее", "ые", "ие", "ово", "ево", "ино", "о")) for p in parts):
                continue
            prefix = text[max(0, match.start - 18) : match.start]
            if _PERSON_STOP_PREFIX_RE.search(prefix):
                continue
            spans.append((match.start, match.stop))
            found_names.append(snippet)
    except Exception:
        return text, []

    if not spans:
        return text, []

    result_chars = []
    cursor = 0
    for start, stop in sorted(spans):
        if start >= cursor:
            result_chars.append(text[cursor:start])
            cursor = stop
    result_chars.append(text[cursor:])
    return "".join(result_chars), found_names


def _extract_first_and_strip(pattern: re.Pattern[str], text: str) -> tuple[str, str]:
    match = pattern.search(text)
    if not match:
        return "", text
    val = match.group(1).strip().upper()
    stripped = (text[: match.start()] + " " + text[match.end() :]).strip()
    return val, stripped


def preprocess_address(raw: str | None) -> PreprocessedAddress:
    raw_str = (raw or "").strip()
    if not raw_str:
        return PreprocessedAddress(
            raw="",
            cleaned_full="",
            street_norm="",
            postal_code=None,
            house_num="",
            corpus="",
            building="",
            liter="",
            flat="",
            canonical_key="",
            extracted_comment=None,
        )

    comments: list[str] = []
    working = raw_str.replace("\xa0", " ").replace("ё", "е").replace("Ё", "Е")

    for m in PHONE_RE.finditer(working):
        comments.append(m.group(0).strip())
    working = PHONE_RE.sub(" ", working)

    working = EMAIL_RE.sub(" ", working)

    for m in PAREN_COMMENT_RE.finditer(working):
        comments.append(m.group(1).strip())
    working = PAREN_COMMENT_RE.sub(" ", working)

    tail_match = TAIL_COMMENT_RE.search(working)
    if tail_match:
        comments.append(tail_match.group(0).strip(" ,;."))
        working = working[: tail_match.start()]

    working, stripped_names = _strip_person_names(working)
    if stripped_names:
        comments.extend(f"Контакт: {n}" for n in stripped_names)

    # Выносим складскую детализацию (блок, эт., чз., пом., рампа, ворота) в комментарий до отправки в DaData/ФИАС
    for wm in WAREHOUSE_DETAIL_RE.finditer(working):
        tok = wm.group(1).strip(" ,;.")
        if tok:
            comments.append(tok)
    working = WAREHOUSE_DETAIL_RE.sub(" ", working)

    # Для промышленных/логистических адресов ("Московское ш., 181, 4") второе число — корпус, а не квартира
    if (
        INDUSTRIAL_STREET_HINT_RE.search(working)
        and not FLAT_RE.search(working)
        and not CORPUS_RE.search(working)
        and not BUILDING_RE.search(working)
    ):
        m_two = TRAILING_TWO_NUMS_RE.search(working)
        if m_two:
            working = (
                working[: m_two.start()]
                + f", д. {m_two.group(1)}, корп. {m_two.group(2)}"
            )

    # Extract postal code
    postal_code: str | None = None
    pm = POSTAL_RE.search(working)
    if pm:
        postal_code = pm.group(1)
        working = (working[: pm.start(1)] + " " + working[pm.end(1) :]).strip()

    cleaned_full = re.sub(r"\s*,\s*,+", ",", working)
    cleaned_full = re.sub(r"\s+", " ", cleaned_full).strip(" ,;.")
    if postal_code:
        cleaned_full = f"{postal_code}, {cleaned_full}" if cleaned_full else postal_code

    # Extract strict building/house tokens for collision-free pg_trgm lookup
    street_part = working
    floor_val, street_part = _extract_first_and_strip(FLOOR_RE, street_part)
    if floor_val:
        comments.append(f"эт. {floor_val}")
    flat, street_part = _extract_first_and_strip(FLAT_RE, street_part)
    liter, street_part = _extract_first_and_strip(LITER_RE, street_part)
    building, street_part = _extract_first_and_strip(BUILDING_RE, street_part)
    corpus, street_part = _extract_first_and_strip(CORPUS_RE, street_part)
    house_num, street_part = _extract_first_and_strip(HOUSE_RE, street_part)

    # Fallback: if no explicit "д." keyword, check trailing number after comma or space like "ул Ленина, 15А" or "Московское шоссе 145," or "Почтовая Улица, 18 А"
    if not house_num:
        trailing_house = re.search(
            r"(?:,|\s)\s*([0-9]+(?:\s*[А-Яа-яA-Za-z](?=\s*(?:[,;.]|$)))?(?:/[0-9]+[А-Яа-яA-Za-z]?)?)[\s,;.]*$",
            street_part,
        )
        if trailing_house:
            house_num = re.sub(r"\s+", "", trailing_house.group(1)).upper()
            street_part = street_part[: trailing_house.start()].strip()
    house_num = re.sub(r"\s+", "", house_num).upper()

    # Canonicalize street_norm for pg_trgm
    street_norm = street_part.lower()
    for pat, repl in ABBREV_REPLACEMENTS:
        street_norm = pat.sub(repl, street_norm)
    street_norm = re.sub(r"[,.;:]+", " ", street_norm)
    street_norm = re.sub(r"\bроссийская\s+федерация\b|\bроссия\b|\bрф\b", " ", street_norm)
    street_norm = re.sub(r"\s+", " ", street_norm).strip()

    canonical_key = (
        f"{street_norm}|h:{house_num}|c:{corpus}|b:{building}|l:{liter}|f:{flat}"
    )

    comment_text = "; ".join(dict.fromkeys(c for c in comments if c)) or None
    return PreprocessedAddress(
        raw=raw_str,
        cleaned_full=cleaned_full,
        street_norm=street_norm,
        postal_code=postal_code,
        house_num=house_num,
        corpus=corpus,
        building=building,
        liter=liter,
        flat=flat,
        canonical_key=canonical_key,
        extracted_comment=comment_text,
    )
