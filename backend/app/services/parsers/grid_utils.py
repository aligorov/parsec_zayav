from __future__ import annotations

import hashlib
import re
from typing import Iterable

from app.services.parsers.types import ParsedSheet

HEADER_KEYWORDS = (
    "инн",
    "заказчик",
    "накладн",
    "вид перевозки",
    "перевозк",
    "отправлен",
    "погрузк",
    "отгруз",
    "грузополучател",
    "получател",
    "разгруз",
    "выгруз",
    "прибыт",
    "паллет",
    "вес",
    "масса",
    "объем",
    "объём",
    "температур",
    "режим",
    "стоимост",
    "ставка",
    "фрахт",
    "номенклатур",
    "наименован",
    "товар",
    "продукц",
    "материал",
    "артикул",
    "код",
    "кол-во",
    "количеств",
    "кол.",
    "ед.",
    "единиц",
    "цена",
    "сумм",
    "адрес",
    "объект",
    "пункт",
    "доставк",
    "улиц",
    "город",
    "индекс",
    "примечан",
    "комментар",
    "№",
)

FOOTER_ROW_MARKERS = (
    "итого",
    "всего",
    "в том числе ндс",
    "без ндс",
    "руководитель",
    "бухгалтер",
    "подпись",
    "м.п.",
    "ответственный",
    "согласовано",
    "отпустил",
    "принял",
)


def clean_cell(val: object) -> str:
    if val is None:
        return ""
    s = str(val).replace("\xa0", " ").strip()
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\s*\n\s*", " ", s)
    return s.strip()


def expand_merged_grid(
    raw_rows: list[list[object]],
    merged_ranges: list[tuple[int, int, int, int]] | None = None,
) -> list[list[str]]:
    if not raw_rows:
        return []
    max_cols = max((len(r) for r in raw_rows), default=0)
    if max_cols == 0:
        return []

    grid: list[list[str]] = []
    for row in raw_rows:
        cleaned = [clean_cell(c) for c in row]
        if len(cleaned) < max_cols:
            cleaned.extend([""] * (max_cols - len(cleaned)))
        grid.append(cleaned)

    for r0, r1, c0, c1 in merged_ranges or []:
        if r0 >= len(grid) or c0 >= max_cols:
            continue
        top_left = grid[r0][c0]
        if not top_left:
            continue
        for r in range(max(0, r0), min(len(grid), r1)):
            for c in range(max(0, c0), min(max_cols, c1)):
                if not grid[r][c]:
                    grid[r][c] = top_left
    return grid


def _looks_like_number(val: str) -> bool:
    if not val:
        return False
    norm = val.replace(" ", "").replace(",", ".").replace("₽", "").replace("руб.", "").strip()
    return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", norm))


_KV_VALUE_DATA_RE = re.compile(
    r"\b\d{2}\.\d{2}\.\d{2,4}\b"
    r"|\b(?:р-он|р-н|мкр\.?|ул\.|пр-т|шоссе|обл\.|область)\s+[А-ЯЁа-яё]"
    r"|\b(?:ооо|пао|зао|оао|ао|ип)\s+[«\"'А-ЯЁ]"
    r"|\b\d{6}\b",
    re.IGNORECASE,
)


def _score_header_row(row: list[str]) -> float:
    non_empty = [c for c in row if c]
    if len(non_empty) < 2:
        return 0.0
    # Анкетная строка вида ["Адрес погрузки", "р-он Домодедово, ...", "ул.", "Станционная 10"] — это данные KV, а не шапка
    if any(_KV_VALUE_DATA_RE.search(c) for c in non_empty[1:]):
        return 0.0
    hits = 0
    num_count = 0
    for cell in non_empty:
        low = cell.lower()
        if _looks_like_number(cell):
            num_count += 1
        if any(kw in low for kw in HEADER_KEYWORDS):
            hits += 1
    if hits == 0:
        return 0.0
    if num_count > len(non_empty) / 2:
        return 0.0
    return hits * 2.0 + len(set(non_empty)) * 0.25


def _is_subheader_row(
    header_row: list[str],
    candidate: list[str],
    merged_ranges: list[tuple[int, int, int, int]],
    header_idx: int,
) -> bool:
    non_empty_indices = [i for i, c in enumerate(candidate) if c]
    non_empty = [candidate[i] for i in non_empty_indices]
    if not non_empty:
        return False
    if all(re.fullmatch(r"\d{1,2}", c) for c in non_empty):
        return False

    numeric_cells = sum(1 for c in non_empty if _looks_like_number(c))
    if numeric_cells >= max(2, len(non_empty) // 2):
        return False

    has_parent_hmerge = any(
        r0 <= header_idx < r1 and (c1 - c0) >= 2 for r0, r1, c0, c1 in merged_ranges
    )
    kw_hits = sum(1 for c in non_empty if any(kw in c.lower() for kw in HEADER_KEYWORDS))

    # Случай 1: в строке 1 пустые ячейки под дочерними заголовками строки 2 (например ,,,, -> Паллет, шт. | Вес, кг | Объем, м3)
    empty_parent_slots_filled = sum(
        1 for i in non_empty_indices if i < len(header_row) and not header_row[i]
    )
    fills_all_empty = empty_parent_slots_filled == len(non_empty_indices)
    fills_mostly_empty = (
        empty_parent_slots_filled >= 1
        and len(non_empty_indices) <= max(6, len(header_row) // 2)
        and kw_hits >= 1
    )
    if (fills_all_empty and (kw_hits >= 1 or len(non_empty) >= 2)) or fills_mostly_empty:
        return True

    # Случай 2: в строке 1 есть горизонтально объединённый родитель, а строка 2 разбивает подколонки
    has_split_sublabels = any(
        header_row[i] and candidate[i] and header_row[i] != candidate[i]
        for i in range(min(len(header_row), len(candidate)))
    )
    if has_parent_hmerge and has_split_sublabels:
        return True

    if kw_hits >= 2 and numeric_cells == 0 and len(candidate[0]) < 40:
        return any(
            header_row[i] == header_row[j] and candidate[i] != candidate[j]
            for i in range(len(header_row))
            for j in range(i + 1, len(header_row))
            if header_row[i]
        )

    # Случай 3: разреженный подзаголовок 2-го/3-го уровня 1С (первая колонка пуста, справа единицы измерения или уточняющие заголовки)
    _UNIT_SUBLABELS = {"кг", "т", "тн", "м3", "м³", "шт", "шт.", "руб", "руб.", "пал", "пал.", "плт", "плт."}
    if (
        numeric_cells == 0
        and not candidate[0]
        and len(non_empty) <= max(3, len(header_row) // 2)
        and all(len(c) <= 25 for c in non_empty)
        and (kw_hits >= 1 or all(c.lower().strip() in _UNIT_SUBLABELS for c in non_empty))
    ):
        return True
    return False


def _is_footer_or_empty_row(row: list[str]) -> bool:
    non_empty = [c for c in row if c]
    if not non_empty:
        return True
    if len(non_empty) >= 2 and all(re.fullmatch(r"\d{1,2}", c) for c in non_empty):
        return True
    joined = " ".join(non_empty[:3]).lower()
    if any(joined.startswith(marker) or f" {marker}" in joined for marker in FOOTER_ROW_MARKERS):
        return True
    return False


def compute_header_hash(headers: Iterable[str]) -> str:
    canonical = "|".join(h.strip().lower() for h in headers if h.strip())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_parsed_sheet(
    sheet_name: str,
    raw_rows: list[list[object]],
    merged_ranges: list[tuple[int, int, int, int]] | None = None,
    source_kind: str = "excel",
    warnings: list[str] | None = None,
) -> ParsedSheet:
    merged = merged_ranges or []
    grid = expand_merged_grid(raw_rows, merged)
    warn_list = list(warnings or [])
    if not grid:
        return ParsedSheet(sheet_name=sheet_name, raw_grid=[], source_kind=source_kind, warnings=warn_list)

    best_idx: int | None = None
    best_score = 0.0
    for idx in range(min(len(grid), 40)):
        score = _score_header_row(grid[idx])
        if score > best_score:
            best_score = score
            best_idx = idx

    # Если строка выше тоже является шапкой (2-строчный заголовок, где в нижней строке много ключевых слов), начинаем шапку сверху
    if best_idx is not None and best_idx > 0 and _score_header_row(grid[best_idx - 1]) >= 4.0:
        if _is_subheader_row(grid[best_idx - 1], grid[best_idx], merged, best_idx - 1) or (
            any(not grid[best_idx - 1][c] and grid[best_idx][c] for c in range(len(grid[best_idx])))
        ):
            best_idx -= 1

    if best_idx is None:
        for idx, row in enumerate(grid[:20]):
            if sum(1 for c in row if c) >= 2:
                best_idx = idx
                warn_list.append(
                    f"Шапка таблицы на листе '{sheet_name}' определена эвристически по строке {idx + 1}"
                )
                break

    meta_lines: list[str] = []
    if best_idx is not None and best_idx > 0:
        for r in grid[:best_idx]:
            seen: list[str] = []
            for c in r:
                if c and (not seen or seen[-1] != c):
                    seen.append(c)
            if seen:
                meta_lines.append(" ".join(seen))

    if best_idx is None:
        return ParsedSheet(
            sheet_name=sheet_name,
            raw_grid=grid,
            merged_ranges=merged,
            meta_lines=[" ".join(dict.fromkeys(c for c in r if c)) for r in grid if any(r)],
            source_kind=source_kind,
            warnings=warn_list,
        )

    header_depth = 1
    combined_headers = list(grid[best_idx])
    while (
        header_depth < 3
        and best_idx + header_depth < len(grid)
        and _is_subheader_row(
            grid[best_idx + header_depth - 1],
            grid[best_idx + header_depth],
            merged,
            best_idx + header_depth - 1,
        )
    ):
        sub_row = grid[best_idx + header_depth]
        combined_headers = [
            f"{p} | {s}" if (p and s and s not in p) else (s or p)
            for p, s in zip(combined_headers, sub_row)
        ]
        header_depth += 1

    data_start = best_idx + header_depth
    if data_start < len(grid):
        probe = [c for c in grid[data_start] if c]
        if len(probe) >= 2 and all(re.fullmatch(r"\d{1,2}", c) for c in probe):
            data_start += 1

    raw_data_rows = [r for r in grid[data_start:] if not _is_footer_or_empty_row(r)]

    kept_cols: list[int] = []
    for col_idx in range(len(combined_headers)):
        hdr = combined_headers[col_idx]
        col_vals = [r[col_idx] if col_idx < len(r) else "" for r in raw_data_rows]
        if not hdr and not any(col_vals):
            continue
        if kept_cols:
            prev_idx = kept_cols[-1]
            prev_hdr = combined_headers[prev_idx]
            prev_vals = [r[prev_idx] if prev_idx < len(r) else "" for r in raw_data_rows]
            if hdr == prev_hdr and col_vals == prev_vals:
                continue
        kept_cols.append(col_idx)

    final_headers = [combined_headers[i] or f"Колонка {n + 1}" for n, i in enumerate(kept_cols)]
    final_rows = [[r[i] if i < len(r) else "" for i in kept_cols] for r in raw_data_rows]

    return ParsedSheet(
        sheet_name=sheet_name,
        raw_grid=grid[:120],
        merged_ranges=merged,
        header_row_idx=best_idx,
        header_depth=header_depth,
        headers=final_headers,
        header_hash=compute_header_hash(final_headers),
        rows=final_rows,
        meta_lines=meta_lines,
        source_kind=source_kind,
        warnings=warn_list,
    )
