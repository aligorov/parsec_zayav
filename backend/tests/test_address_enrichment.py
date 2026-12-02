from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.address.engine import resolve_address
from app.services.address.enricher import (
    abbreviate_1c_address,
    canonical_1c_mun_type,
    enrich_address_text,
    validate_address_completeness,
)


def test_enrich_completes_city_from_filename_and_extracts_landmark():
    res = enrich_address_text(
        "Рябиновая, 47, стр. 2 Хладокомбинат №14",
        context_hints={"filename": "ГРАНДО_заявка_88_Мск.pdf"},
    )
    assert "г. Москва" in res.enriched_text
    assert "Рябиновая" in res.enriched_text
    assert res.city_enriched is True
    assert res.extracted_landmark and "Хладокомбинат №14" in res.extracted_landmark
    assert any("Очаково" not in q and "Москва" in q for q in res.fias_search_queries)


def test_enrich_expands_lo_and_pgt_and_shushary_and_dolgoprudny():
    lo = enrich_address_text("ЛО,Тосненский район, ПГТ Федоровское, Почтовая Улица, 18 А")
    assert lo.enriched_text.startswith("Ленинградская область, Тосненский район")
    assert "ул." in lo.enriched_text

    dolg = enrich_address_text("Долгопрудный, Промышленный проезд, 14")
    assert dolg.enriched_text.startswith("Московская область, г. Долгопрудный")
    assert dolg.region_enriched is True

    shushary = enrich_address_text("г.Санкт-Петербург,Шушары Московское шоссе 145, строение 1")
    assert "г. Санкт-Петербург" in shushary.enriched_text
    assert ", Шушары" in shushary.enriched_text


def test_enrich_inverts_1c_postfixes_for_kharovsk():
    res = enrich_address_text("162250, Вологодская обл, Харовский р-н, Харовск г, Кубенская ул, дом № 1А")
    assert "г. Харовск" in res.enriched_text
    assert "ул. Кубенская" in res.enriched_text
    assert "д. 1А" in res.enriched_text
    # Ни один промежуточный поисковый запрос не должен терять "Кубенская"
    assert all("Кубенск" in q for q in res.fias_search_queries)
    # Последний запрос должен быть уровнем улицы (без номера дома) для fallback поиска в ГАР
    assert "1А" not in res.fias_search_queries[-1]
    assert "Кубенская" in res.fias_search_queries[-1]

    from app.services.address.preprocessor import preprocess_address
    litv = preprocess_address("Московская область, г. Солнечногорск, деревня Литвиново")
    assert litv.liter == ""
    assert "литвиново" in litv.street_norm


def test_enrich_federovskoe_district_inference():
    res = enrich_address_text("д. Федоровское, ул. Почтовая, д. 18")
    assert "Ленинградская область" in res.enriched_text
    assert "Тосненский район" in res.enriched_text


def test_validate_address_completeness_reports_gaps():
    issues = validate_address_completeness(
        raw_address="ул. Ленина",
        normalized_address="ул. Ленина",
        house_num="",
        postal_code=None,
        fias_id=None,
        fias_details={},
    )
    assert any("город" in i.lower() for i in issues)
    assert any("дом" in i.lower() for i in issues)
    assert any("индекс" in i.lower() for i in issues)
    assert any("фиас" in i.lower() for i in issues)


async def test_resolve_address_uses_fias_public_and_caches(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    mock_fias = AsyncMock(
        return_value={
            "normalized_address": "г. Москва, вн.тер.г. муниципальный округ Очаково-Матвеевское, ул. Рябиновая, д. 47 к. 2",
            "fias_id": "a4237340-87f0-44af-8f31-64a26cfa350b",
            "gar_object_id": 65566382,
            "postal_code": "119530",
            "oktmo": "45323000",
            "okato": "45268579000",
            "confidence": 0.94,
            "house_confirmed": True,
            "raw": {"object_id": 65566382},
            "fias_details": {
                "region": "Москва",
                "region_type": "г.",
                "region_fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
                "city": "Москва",
                "city_type": "г.",
                "city_fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
                "street": "Рябиновая",
                "street_type": "ул.",
                "street_fias_id": "11111111-1111-1111-1111-111111111111",
                "house": "47",
                "corpus": "2",
                "house_fias_id": "a4237340-87f0-44af-8f31-64a26cfa350b",
                "postal_code": "119530",
            },
        }
    )
    monkeypatch.setattr("app.services.address.engine.resolve_via_fias_public", mock_fias)

    res = await resolve_address(
        db_session,
        "Рябиновая, 47, стр. 2 Хладокомбинат №14",
        context_hints={"filename": "ГРАНДО_заявка_Мск.pdf"},
    )
    assert res.source == "fias_public"
    assert res.fias_id == "a4237340-87f0-44af-8f31-64a26cfa350b"
    assert res.postal_code == "119530"
    assert res.extracted_comment and "Хладокомбинат №14" in res.extracted_comment
    assert res.bsp_address["ZIPcode"] == "119530"
    assert any("контексту" in iss for iss in res.issues)

    # Повторный запрос берётся из кэша БЕЗ повторного вызова внешнего ФИАС API
    mock_fias.reset_mock()
    res2 = await resolve_address(
        db_session,
        "Рябиновая, 47, стр. 2 Хладокомбинат №14",
        context_hints={"filename": "ГРАНДО_заявка_Мск.pdf"},
    )
    assert res2.source in ("cache_exact", "cache_trgm")
    mock_fias.assert_not_awaited()


def test_1c_municipal_abbreviations_and_federal_city_validation():
    long_addr = (
        "город Москва, внутригородская территория (внутригородское муниципальное образование) "
        "города федерального значения муниципальный округ Очаково-Матвеевское, улица Рябиновая, дом 47 строение 2"
    )
    compact = abbreviate_1c_address(long_addr)
    assert compact == "г. Москва, вн.тер.г. м.о. Очаково-Матвеевское, ул. Рябиновая, д. 47 стр. 2"

    for raw_t, expected_short in (
        ("Городской округ", "г.о."),
        ("муниципальный район", "м.р-н"),
        ("Внутригородская территория", "вн.тер."),
        ("ВН.ТЕР.Г.", "вн.тер.г."),
        ("МУН. ОКР.", "м.о."),
        ("Городское поселение", "г.п."),
        ("Г. П.", "г.п."),
        ("Внутригородской район", "вн.р-н"),
        ("Сельское поселение", "с.п."),
        ("Межселенная территория", "меж.тер."),
    ):
        short_code, _ = canonical_1c_mun_type(raw_t)
        assert short_code == expected_short

    # Город федерального значения (Москва/СПб) не должен давать ложное предупреждение об отсутствии субъекта РФ
    spb_issues = validate_address_completeness(
        raw_address="Санкт-Петербург, Шушары",
        normalized_address="г. Санкт-Петербург, вн.тер.г. п. Шушары, ш. Московское, д. 145 стр. 1",
        house_num="145",
        postal_code="196624",
        fias_id="ef9ec3c5-031e-4e93-9868-06403b253d7b",
        fias_details={"house_fias_id": "ef9ec3c5-031e-4e93-9868-06403b253d7b"},
    )
    assert spb_issues == []


def test_standard_address_element_abbreviations_and_preprocessing():
    from app.services.address.preprocessor import preprocess_address

    # Населённые пункты
    settlements = (
        "город Краснодар, посёлок городского типа Яблоновский, пос. Южный, "
        "дачный посёлок Клязьма, село Раздольное, деревня Литвиново, "
        "станица Кущёвская, хутор Красный, населённый пункт Заря"
    )
    assert abbreviate_1c_address(settlements) == (
        "г. Краснодар, пгт Яблоновский, п. Южный, "
        "дп Клязьма, с. Раздольное, д. Литвиново, "
        "ст-ца Кущёвская, х. Красный, нп Заря"
    )

    # Элементы улично-дорожной сети (в т.ч. просп., 12-я Линия, мкр., кв-л без конфликта с кв.)
    roads = (
        "улица Ленина, просп. Мира, проезд Промышленный, переулок Тихий, "
        "площадь Революции, набережная Фонтанки, бульвар Победы, шоссе Энтузиастов, "
        "12-я Линия, микрорайон Северный, квартал 4"
    )
    assert abbreviate_1c_address(roads) == (
        "ул. Ленина, пр-кт Мира, пр-д Промышленный, пер. Тихий, "
        "пл. Революции, наб. Фонтанки, б-р Победы, ш. Энтузиастов, "
        "12-я линия, мкр. Северный, кв-л 4"
    )

    # Здания, сооружения и помещения (+ защита от ложных срабатываний внутри обычных слов)
    buildings = (
        "дом 10, корп. 2, строение 3, сооружение 4, владение 5, "
        "квартира 12, комната 7, помещение 8, офис 301, этаж 5"
    )
    assert abbreviate_1c_address(buildings) == (
        "д. 10, к. 2, стр. 3, соор. 4, влд. 5, "
        "кв. 12, комн. 7, пом. 8, оф. 301, эт. 5"
    )
    # Обычные слова не должны ломаться
    assert abbreviate_1c_address("ул. Комсомольская, Соорганизаторский кв-л") == "ул. Комсомольская, Соорганизаторский кв-л"

    # Препроцессор извлекает влд., корп., соор., комн. и этаж без засорения street_norm
    pre = preprocess_address("ул. Промышленная, владение 14, корп. 2, соор. 3, комн. 9, этаж 4")
    assert pre.house_num == "14"
    assert pre.corpus == "2"
    assert pre.building == "3"
    assert pre.flat == "9"
    assert pre.extracted_comment and "эт. 4" in pre.extracted_comment
    assert "этаж" not in pre.street_norm and "соор" not in pre.street_norm

    # Переворот постфиксов 1С и распознавание станицы/хутора/дп/нп как НП
    stan = enrich_address_text("Краснодарский край, Кущёвский р-н, Кущёвская ст-ца, ул. Красная, д. 1")
    assert "ст-ца Кущевская" in stan.enriched_text
    assert stan.city_enriched is False
    stan_issues = validate_address_completeness(
        raw_address=stan.raw,
        normalized_address=stan.enriched_text,
        house_num="1",
        postal_code="352030",
        fias_id="12345678-1234-1234-1234-123456789012",
        fias_details={"house_fias_id": "12345678-1234-1234-1234-123456789012"},
    )
    assert stan_issues == []


async def test_address_cleanup_org_guard_and_moscow_ranking(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    from app.services.address.enricher import is_non_address_org_only
    from app.services.address.fias_public_client import _score_house_hint
    from app.services.address.preprocessor import preprocess_address

    # 1. Убираем дубли префиксов и вн.тер.г. перед НП (сохраняя смысл в БСП-полях)
    assert (
        abbreviate_1c_address("г. Санкт-Петербург, вн.тер.г. п. Шушары, ш. Московское, д. 145 стр. 1")
        == "г. Санкт-Петербург, п. Шушары, ш. Московское, д. 145 стр. 1"
    )
    assert (
        abbreviate_1c_address("Московская обл., г.о. Долгопрудный, г. Долгопрудный, пр-д Промышленный, д. 14")
        == "Московская обл., г. Долгопрудный, пр-д Промышленный, д. 14"
    )
    assert (
        abbreviate_1c_address("Калининградская обл., г.о. г. Калининград, г. Калининград, ул. Пример, д. 1")
        == "Калининградская обл., г. Калининград, ул. Пример, д. 1"
    )
    assert (
        abbreviate_1c_address("Ленинградская обл., м.р-н Тосненский, г.п. Фёдоровское, гп. Фёдоровское, ул. Почтовая, зд. 18А")
        == "Ленинградская обл., м.р-н Тосненский, г.п. Фёдоровское, ул. Почтовая, зд. 18А"
    )
    assert (
        abbreviate_1c_address("г. Москва, ул. Рябиновая, д. 45, д. 45, стр. 5")
        == "г. Москва, ул. Рябиновая, д. 45, стр. 5"
    )

    # 2. Запрос к ФИАС не должен терять первые буквы ("Складская", "городской") и сохраняет маркер "ЯЛ"
    abk = enrich_address_text("Московская обл., г.о. Мытищи, д. Аббакумово, ул. Складская, стр. 20")
    assert not any("кладская" in q and "Складская" not in q for q in abk.fias_search_queries)
    ryab = enrich_address_text("ЯЛ Мск Москва ул. Рябиновая, д. 45 стр. 5")
    assert ryab.extracted_landmark == "ЯЛ"
    assert "Москва Москва" not in ryab.enriched_text

    # 3. Очаково-Матвеевское на ул. Рябиновая обязано побеждать над Новой Москвой ("д. Романцево")
    exp_ryab = preprocess_address("г. Москва, ул. Рябиновая, д. 45 стр. 5")
    sc_main = _score_house_hint("г. Москва, вн.тер.г. муниципальный округ Очаково-Матвеевское, ул. Рябиновая, д. 45 стр. 5", exp_ryab)
    sc_rom = _score_house_hint("г. Москва, вн.тер.г. м.о. Краснопахорский, д. Романцево, ул. Рябиновая, д. 45", exp_ryab)
    assert sc_main > sc_rom

    # 4. Юрлица/аббревиатуры без адреса не ломаются Наташей и не уходят в ФИАС
    assert "Сидоров" in preprocess_address("ООО Сидоров").cleaned_full
    for bad in ("ЛФБ ТД ООО", "ТД Перекресток", "ООО Сигнал", "ИВЛ", "Технология питания", "Макрон", "ООО Джи Эф Си"):
        assert is_non_address_org_only(bad) is True
    assert is_non_address_org_only("119361, Москва г, ул Никулинская, д. 35, стр. 1") is False
    assert is_non_address_org_only("142450, МО, Ногинский р-н, с/п Буньковское, пос. Затишье, тер. \"Технопарк Успенский\", дом. 6, строение 8") is False

    mock_fias = AsyncMock(return_value=None)
    monkeypatch.setattr("app.services.address.engine.resolve_via_fias_public", mock_fias)
    org_res = await resolve_address(db_session, "ЛФБ ТД ООО")
    assert org_res.source == "unverified"
    assert org_res.confidence <= 0.1
    mock_fias.assert_not_awaited()


def test_format_dadata_1c_administrative_dotted_addresses():
    from app.services.address.dadata_client import format_dadata_1c_address

    assert (
        format_dadata_1c_address(
            {
                "postal_code": "119361",
                "country": "Россия",
                "region": "Москва",
                "region_type": "г",
                "region_with_type": "г Москва",
                "city": "Москва",
                "city_type": "г",
                "city_with_type": "г Москва",
                "street": "Никулинская",
                "street_type": "ул",
                "street_with_type": "ул Никулинская",
                "house": "35",
                "house_type": "д",
                "block": "1",
                "block_type": "стр",
            }
        )
        == "г. Москва, ул. Никулинская, д. 35 стр. 1"
    )

    assert (
        format_dadata_1c_address(
            {
                "postal_code": "196626",
                "region": "Санкт-Петербург",
                "region_type": "г",
                "region_with_type": "г Санкт-Петербург",
                "city": "Санкт-Петербург",
                "settlement": "Шушары",
                "settlement_type": "п",
                "settlement_with_type": "п Шушары",
                "street": "Московское",
                "street_type": "ш",
                "street_with_type": "Московское ш",
                "house": "145",
                "house_type": "д",
                "block": "1",
                "block_type": "стр",
            }
        )
        == "г. Санкт-Петербург, п. Шушары, Московское ш., д. 145 стр. 1"
    )

    assert (
        format_dadata_1c_address(
            {
                "postal_code": "141701",
                "region": "Московская",
                "region_type": "обл",
                "region_with_type": "Московская обл",
                "area": "Долгопрудный",
                "area_type": "г.о.",
                "city": "Долгопрудный",
                "city_type": "г",
                "city_with_type": "г Долгопрудный",
                "street": "Промышленный",
                "street_type": "пр-д",
                "street_with_type": "Промышленный пр-д",
                "house": "14",
                "house_type": "д",
            }
        )
        == "Московская обл., г. Долгопрудный, Промышленный пр-д, д. 14"
    )

    assert (
        format_dadata_1c_address(
            {},
            "Россия, 143180, Московская обл, г Звенигород, Проектируемый проезд, д 10, вл 15",
        )
        == "Московская обл., г. Звенигород, Проектируемый пр-д, д. 10 влд. 15"
    )

    assert (
        format_dadata_1c_address(
            {
                "region": "Московская",
                "region_type": "обл",
                "region_with_type": "Московская обл",
                "area": "Одинцово",
                "area_type": "г",
                "area_with_type": "г Одинцово",
                "city": "Звенигород",
                "city_type": "г",
                "city_with_type": "г Звенигород",
                "street": "Проектируемый",
                "street_type": "пр-д",
                "street_with_type": "Проектируемый пр-д",
                "house": "10",
                "house_type": "д",
            }
        )
        == "Московская обл., г. Звенигород, Проектируемый пр-д, д. 10"
    )

    # Поселение Икша / Ногинский р-н с/п Буньковское и "вл.15" попадают в запасные запросы DaData
    zven_enr = enrich_address_text("143180, Московская обл. г. Звенигород, Проектируемый проезд дом 10 вл.15")
    assert any("вл. 15" in q for q in zven_enr.fias_search_queries)
    assert any(q.endswith("д. 10") for q in zven_enr.fias_search_queries)
    nog_enr = enrich_address_text(
        '142450, МО, Ногинский р-н, с/п Буньковское, пос. Затишье, тер. "Технопарк Успенский", дом. 6, строение 8'
    )
    assert any("Технопарк Успенский" in q and "Буньковское" not in q and "Ногинский" not in q for q in nog_enr.fias_search_queries)


async def test_dadata_priority_upgrade_and_fias_fallback(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    from app.services.settings_service import resolve_dadata_keys, save_dadata_keys_override, update_setting_group

    # 1. Изначально в кэш попадает запись fias_public (пока ключей DaData нет)
    mock_fias = AsyncMock(
        return_value={
            "normalized_address": "г. Санкт-Петербург, п. Шушары, ш. Московское, д. 145 стр. 1",
            "fias_id": "ef9ec3c5-031e-4e93-9868-06403b253d7b",
            "gar_object_id": 1001,
            "postal_code": "196626",
            "oktmo": "40376000",
            "okato": "40294558000",
            "confidence": 0.94,
            "house_confirmed": True,
            "raw": {},
            "fias_details": {
                "region": "Санкт-Петербург",
                "region_type": "г.",
                "settlement": "Шушары",
                "settlement_type": "п.",
                "street": "Московское",
                "street_type": "ш.",
                "house": "145",
                "building": "1",
                "house_fias_id": "ef9ec3c5-031e-4e93-9868-06403b253d7b",
            },
        }
    )
    monkeypatch.setattr("app.services.address.engine.resolve_via_fias_public", mock_fias)

    first = await resolve_address(db_session, "г. Санкт-Петербург, Шушары Московское шоссе 145, строение 1")
    assert first.source == "fias_public"

    # 2. Задаём ключи DaData в БД (как из Web UI) и включаем clean_auto + prefer_dadata=True
    await save_dadata_keys_override(db_session, api_key="test-dd-api", secret_key="test-dd-sec")
    await update_setting_group(
        db_session,
        "address",
        {"dadata_mode": "clean_auto", "prefer_dadata": True, "use_fias_public_api": True},
    )
    assert await resolve_dadata_keys(db_session) == ("test-dd-api", "test-dd-sec")

    mock_clean = AsyncMock(
        return_value={
            "value": "г. Санкт-Петербург, п. Шушары, Московское ш., д. 145 стр. 1",
            "qc": 0,
            "qc_house": 2,
            "fias_id": "ef9ec3c5-031e-4e93-9868-06403b253d7b",
            "postal_code": "196626",
            "oktmo": "40376000",
            "okato": "40294558000",
            "fias_details": {
                "region": "Санкт-Петербург",
                "region_type": "г.",
                "settlement": "Шушары",
                "settlement_type": "п.",
                "street": "Московское",
                "street_type": "ш.",
                "house": "145",
                "building": "1",
                "house_fias_id": "ef9ec3c5-031e-4e93-9868-06403b253d7b",
            },
            "raw": {"qc": 0},
        }
    )
    monkeypatch.setattr("app.services.address.engine.clean_address", mock_clean)

    # При приоритете DaData старый fias_public-кэш обновляется через DaData БЕЗ повторного вызова ФИАС ФНС
    mock_fias.reset_mock()
    upgraded = await resolve_address(db_session, "г. Санкт-Петербург, Шушары Московское шоссе 145, строение 1")
    assert upgraded.source == "dadata_clean"
    assert upgraded.bsp_address["addressType"] == "Административный"
    assert upgraded.normalized_address == "г. Санкт-Петербург, п. Шушары, Московское ш., д. 145 стр. 1"
    mock_clean.assert_awaited_once()
    mock_fias.assert_not_awaited()

    # Повторный запрос берёт dadata_clean уже из кэша БЕЗ вызова API DaData
    mock_clean.reset_mock()
    cached_dd = await resolve_address(db_session, "г. Санкт-Петербург, Шушары Московское шоссе 145, строение 1")
    assert cached_dd.source in ("cache_exact", "cache_trgm")
    mock_clean.assert_not_awaited()

    # 3. Если /clean недоступен (None), а /suggest находит адрес — срабатывает fallback на /suggest;
    # если и /suggest пуст — срабатывает fallback на ФИАС ФНС.
    monkeypatch.setattr("app.services.address.engine.clean_address", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.address.engine.suggest_addresses",
        AsyncMock(
            return_value=[
                {
                    "value": "Московская обл., г. Долгопрудный, Промышленный пр-д, д. 14",
                    "short_value": "Московская обл., г. Долгопрудный, Промышленный пр-д, д. 14",
                    "fias_id": "22222222-2222-2222-2222-222222222222",
                    "postal_code": "141701",
                    "oktmo": "46716000",
                    "okato": "46416000000",
                    "fias_details": {
                        "region": "Московская",
                        "region_type": "обл.",
                        "city": "Долгопрудный",
                        "city_type": "г.",
                        "street": "Промышленный",
                        "street_type": "пр-д",
                        "house": "14",
                        "house_fias_id": "22222222-2222-2222-2222-222222222222",
                    },
                    "raw": {"value": "Московская обл, г Долгопрудный, Промышленный пр-д, д 14"},
                }
            ]
        ),
    )
    via_suggest = await resolve_address(db_session, "Долгопрудный, Промышленный проезд, д. 14")
    assert via_suggest.source == "dadata_suggest"
    assert via_suggest.normalized_address == "Московская обл., г. Долгопрудный, Промышленный пр-д, д. 14"

    # Неадресные строки компаний в DaData не отправляются
    mock_suggest_spy = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.address.engine.suggest_addresses", mock_suggest_spy)
    bad = await resolve_address(db_session, "ТД Перекресток")
    assert bad.source == "unverified"
    mock_suggest_spy.assert_not_awaited()

    # Fallback на ФИАС ФНС, когда DaData не вернула результат
    mock_fias2 = AsyncMock(
        return_value={
            "normalized_address": "г. Москва, ул. Никулинская, д. 35 стр. 1",
            "fias_id": "33333333-3333-3333-3333-333333333333",
            "gar_object_id": 3003,
            "postal_code": "119361",
            "oktmo": "45328000",
            "okato": "45268595000",
            "confidence": 0.94,
            "house_confirmed": True,
            "raw": {},
            "fias_details": {"house_fias_id": "33333333-3333-3333-3333-333333333333"},
        }
    )
    monkeypatch.setattr("app.services.address.engine.resolve_via_fias_public", mock_fias2)
    fb = await resolve_address(db_session, "119361, г. Москва, ул. Никулинская, д. 35, стр. 1")
    assert fb.source == "fias_public"
    mock_fias2.assert_awaited_once()
