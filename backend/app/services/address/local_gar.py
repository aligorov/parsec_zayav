from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.address.preprocessor import PreprocessedAddress


async def lookup_local_gar(
    db: AsyncSession,
    pre: PreprocessedAddress,
    trgm_threshold: float = 0.72,
) -> dict[str, Any] | None:
    """Ищет адрес в опциональной локальной таблице gar_objects с жёстким равенством номера дома/корпуса."""
    if not pre.street_norm:
        return None

    if not db.bind or db.bind.dialect.name != "postgresql":
        return None

    res = await db.execute(
        text(
            """
            SELECT
                object_id,
                object_guid,
                full_address,
                postal_code,
                oktmo,
                okato,
                fias_level,
                hierarchy_ids,
                similarity(street_norm, :street) AS sim
            FROM gar_objects
            WHERE house_norm = :house
              AND corpus_norm = :corpus
              AND building_norm = :building
              AND street_norm % :street
              AND similarity(street_norm, :street) >= :threshold
            ORDER BY sim DESC
            LIMIT 1
            """
        ),
        {
            "street": pre.street_norm,
            "house": pre.house_num,
            "corpus": pre.corpus,
            "building": pre.building,
            "threshold": trgm_threshold,
        },
    )
    row = res.mappings().first()
    if not row:
        return None

    return {
        "gar_object_id": row["object_id"],
        "fias_id": row["object_guid"],
        "normalized_address": row["full_address"],
        "postal_code": row["postal_code"],
        "oktmo": row["oktmo"],
        "okato": row["okato"],
        "fias_level": row["fias_level"],
        "fias_details": dict(row["hierarchy_ids"] or {}),
        "confidence": float(min(0.98, max(0.75, row["sim"]))),
    }
