from __future__ import annotations

import re

_EMPTY_TEMP_VALUES = {"", "-", "—", "–", "н/д", "нет", "none", "null", "n/a", "б/т", "без температуры", "без темп."}
_DATE_LIKE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{2,4}(?:\s+\d{1,2}:\d{2})?$")
_BELOW_MINUS_6_RE = re.compile(
    r"(?:ниже\s*[-−–—]?\s*6\b|менее\s*[-−–—]?\s*6\b|<\s*[-−–—]?\s*6\b|<=\s*[-−–—]?\s*7\b)",
    re.IGNORECASE,
)
_FROZEN_KW_RE = re.compile(r"(?:замороз|морож|deep\s*freeze|глуб\w*\s+замороз)", re.IGNORECASE)
_CHILLED_KW_RE = re.compile(r"(?:охлажд|chilled|свеж)", re.IGNORECASE)
_TEMP_NOISE_RE = re.compile(
    r"(?:градус[а-яё]*|°\s*[cсf]?|(?<![а-яёa-z])[cс](?![а-яёa-z])|по\s+цельсию|включительно|темп(?:ератур[а-яё]*)?|режим|t\s*=)",
    re.IGNORECASE,
)
_TEMP_RANGE_DASH_RE = re.compile(r"(\d)\s*[-–—]+\s*(?=[+-]?\d)")
_TEMP_NUM_RE = re.compile(r"[+-]?\d+(?:[.,]\d+)?")


def normalize_temperature_regime(value: str | None) -> str | None:
    """Нормализует температурный режим перевозки к стандартам '-18' (< -6°C) или '+2 +4' (>= -6°C и <= +6°C)."""
    if value is None:
        return None
    s = value.replace("\xa0", " ").strip(" \"'«»;.,:\t\r\n")
    if not s or s.lower() in _EMPTY_TEMP_VALUES:
        return None
    if _DATE_LIKE_RE.match(s):
        return s

    if _BELOW_MINUS_6_RE.search(s):
        return "-18"

    has_digits = bool(re.search(r"\d", s))
    if not has_digits:
        if _FROZEN_KW_RE.search(s):
            return "-18"
        if _CHILLED_KW_RE.search(s):
            return "+2 +4"
        return s[:64]

    normalized = (
        s.replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
    )
    normalized = _TEMP_NOISE_RE.sub(" ", normalized)
    # Заменяем ".."/"..."/"/" и диапазонный дефис между числами на пробел (сохраняя знак у первого или второго с явным знаком)
    normalized = re.sub(r"\.{2,}|/", " ", normalized)
    normalized = _TEMP_RANGE_DASH_RE.sub(r"\1 ", normalized)

    nums: list[float] = []
    for raw_num in _TEMP_NUM_RE.findall(normalized):
        try:
            num = float(raw_num.replace(",", "."))
        except ValueError:
            continue
        if -60.0 <= num <= 60.0:
            nums.append(num)

    if nums:
        t_min = min(nums)
        t_max = max(nums)
        if t_min < -6.0:
            return "-18"
        if t_min >= -6.0 and t_max <= 6.0:
            return "+2 +4"
        return s[:64]

    if _FROZEN_KW_RE.search(s):
        return "-18"
    if _CHILLED_KW_RE.search(s):
        return "+2 +4"
    return s[:64]
