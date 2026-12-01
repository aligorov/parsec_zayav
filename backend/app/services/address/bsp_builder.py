from __future__ import annotations

from typing import Any

from app.services.address.enricher import abbreviate_1c_address, canonical_1c_mun_type


def build_bsp_address(
    *,
    normalized_address: str,
    postal_code: str | None = None,
    oktmo: str | None = None,
    okato: str | None = None,
    fias_details: dict[str, Any] | None = None,
    house_number: str | None = None,
    corpus: str | None = None,
    building: str | None = None,
    flat: str | None = None,
    address_type: str = "Муниципальный",
) -> dict[str, Any]:
    """Формирует JSON-структуру адреса, совместимую с 1С БСП (РаботаСАдресами / УправлениеКонтактнойИнформацией)."""
    details = fias_details or {}
    apartments = []
    flat_val = flat or details.get("flat")
    if flat_val:
        apartments.append(
            {
                "type": details.get("flat_type_full") or "Квартира",
                "number": str(flat_val),
            }
        )

    house_parts = [p for p in (house_number or details.get("house"),) if p]
    house_num_str = house_parts[0] if house_parts else ""
    if corpus or details.get("corpus"):
        c_val = corpus or details.get("corpus")
        house_num_str = f"{house_num_str} к. {c_val}".strip()
    if building or details.get("building"):
        b_val = building or details.get("building")
        house_num_str = f"{house_num_str} стр. {b_val}".strip()

    mun_short, _ = canonical_1c_mun_type(details.get("mun_district_type"))
    area_short, _ = canonical_1c_mun_type(details.get("area_type"))
    norm_compact = abbreviate_1c_address(normalized_address) if normalized_address else ""

    return {
        "value": norm_compact or normalized_address,
        "type": "Адрес",
        "country": details.get("country") or "Россия",
        "addressType": address_type,
        "ZIPcode": postal_code or details.get("postal_code") or "",
        "region": details.get("region") or "",
        "regionType": abbreviate_1c_address(details.get("region_type") or "") or (details.get("region_type") or ""),
        "regionId": details.get("region_fias_id") or "",
        "area": details.get("area") or "",
        "areaType": area_short or (details.get("area_type") or ""),
        "areaId": details.get("area_fias_id") or "",
        "munDistrict": details.get("mun_district") or details.get("city_district") or "",
        "munDistrictType": mun_short or (details.get("mun_district_type") or ""),
        "munDistrictId": details.get("mun_district_fias_id") or "",
        "city": details.get("city") or details.get("settlement") or "",
        "cityType": abbreviate_1c_address(details.get("city_type") or details.get("settlement_type") or "") or (details.get("city_type") or details.get("settlement_type") or ""),
        "cityId": details.get("city_fias_id") or details.get("settlement_fias_id") or "",
        "street": details.get("street") or "",
        "streetType": abbreviate_1c_address(details.get("street_type") or "") or (details.get("street_type") or ""),
        "streetId": details.get("street_fias_id") or "",
        "houseType": details.get("house_type_full") or "Дом",
        "houseNumber": house_num_str,
        "houseId": details.get("house_fias_id") or "",
        "apartments": apartments,
        "oktmo": oktmo or details.get("oktmo") or "",
        "okato": okato or details.get("okato") or "",
    }
