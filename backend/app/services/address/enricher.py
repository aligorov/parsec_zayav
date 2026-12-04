from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.address.preprocessor import preprocess_address
from app.services.address.rc_aliases import resolve_rc_alias

# Карта известных городов/посёлков и их родительских регионов/типов для автодополнения
LOCALITY_PARENT_MAP: dict[str, tuple[str, str]] = {
    # Московская область
    "долгопрудный": ("Московская область", "г. Долгопрудный"),
    "солнечногорск": ("Московская область", "г. Солнечногорск"),
    "мытищи": ("Московская область", "г. Мытищи"),
    "королев": ("Московская область", "г. Королёв"),
    "королёв": ("Московская область", "г. Королёв"),
    "химки": ("Московская область", "г. Химки"),
    "балашиха": ("Московская область", "г. Балашиха"),
    "люберцы": ("Московская область", "г. Люберцы"),
    "подольск": ("Московская область", "г. Подольск"),
    "одинцово": ("Московская область", "г. Одинцово"),
    "красногорск": ("Московская область", "г. Красногорск"),
    "домодедово": ("Московская область", "г. Домодедово"),
    "щелково": ("Московская область", "г. Щёлково"),
    "щёлково": ("Московская область", "г. Щёлково"),
    "раменское": ("Московская область", "г. Раменское"),
    "пушкино": ("Московская область", "г. Пушкино"),
    "ногинск": ("Московская область", "г. Ногинск"),
    "серпухов": ("Московская область", "г. Серпухов"),
    "коломна": ("Московская область", "г. Коломна"),
    "чехов": ("Московская область", "г. Чехов"),
    "видное": ("Московская область", "г. Видное"),
    "лобня": ("Московская область", "г. Лобня"),
    "реутов": ("Московская область", "г. Реутов"),
    "клин": ("Московская область", "г. Клин"),
    "дмитров": ("Московская область", "г. Дмитров"),
    "истра": ("Московская область", "г. Истра"),
    "наро-фоминск": ("Московская область", "г. Наро-Фоминск"),
    "ступино": ("Московская область", "г. Ступино"),
    "электросталь": ("Московская область", "г. Электросталь"),
    "жуковский": ("Московская область", "г. Жуковский"),
    "фрязино": ("Московская область", "г. Фрязино"),
    "лыткарино": ("Московская область", "г. Лыткарино"),
    "котельники": ("Московская область", "г. Котельники"),
    "дзержинский": ("Московская область", "г. Дзержинский"),
    "звенигород": ("Московская область", "г. Звенигород"),
    # Внутригородские территории / спутники СПб
    "шушары": ("г. Санкт-Петербург", "п. Шушары"),
    "парголово": ("г. Санкт-Петербург", "п. Парголово"),
    "колпино": ("г. Санкт-Петербург", "г. Колпино"),
    "пушкин": ("г. Санкт-Петербург", "г. Пушкин"),
    "петергоф": ("г. Санкт-Петербург", "г. Петергоф"),
    "сестрорецк": ("г. Санкт-Петербург", "г. Сестрорецк"),
    "ломоносов": ("г. Санкт-Петербург", "г. Ломоносов"),
    "кронштадт": ("г. Санкт-Петербург", "г. Кронштадт"),
    "металлострой": ("г. Санкт-Петербург", "п. Металлострой"),
    "стрельна": ("г. Санкт-Петербург", "п. Стрельна"),
    "павловск": ("г. Санкт-Петербург", "г. Павловск"),
    # Ленинградская область
    "мурино": ("Ленинградская область", "г. Мурино"),
    "кудрово": ("Ленинградская область", "г. Кудрово"),
    "всеволожск": ("Ленинградская область", "г. Всеволожск"),
    "гатчина": ("Ленинградская область", "г. Гатчина"),
    "тосно": ("Ленинградская область", "г. Тосно"),
    "выборг": ("Ленинградская область", "г. Выборг"),
    "сертолово": ("Ленинградская область", "г. Сертолово"),
    "кириши": ("Ленинградская область", "г. Кириши"),
    "тихвин": ("Ленинградская область", "г. Тихвин"),
    "кингисепп": ("Ленинградская область", "г. Кингисепп"),
    "луга": ("Ленинградская область", "г. Луга"),
    "коммунар": ("Ленинградская область", "г. Коммунар"),
    "никольское": ("Ленинградская область", "г. Никольское"),
    "янино": ("Ленинградская область", "г.п. Янино-1"),
    # Региональные центры и крупные города
    "харовск": ("Вологодская область, Харовский район", "г. Харовск"),
    "вологда": ("Вологодская область", "г. Вологда"),
    "череповец": ("Вологодская область", "г. Череповец"),
    "екатеринбург": ("Свердловская область", "г. Екатеринбург"),
    "новосибирск": ("Новосибирская область", "г. Новосибирск"),
    "казань": ("Республика Татарстан", "г. Казань"),
    "нижний новгород": ("Нижегородская область", "г. Нижний Новгород"),
    "челябинск": ("Челябинская область", "г. Челябинск"),
    "самара": ("Самарская область", "г. Самара"),
    "омск": ("Омская область", "г. Омск"),
    "ростов-на-дону": ("Ростовская область", "г. Ростов-на-Дону"),
    "уфа": ("Республика Башкортостан", "г. Уфа"),
    "красноярск": ("Красноярский край", "г. Красноярск"),
    "воронеж": ("Воронежская область", "г. Воронеж"),
    "пермь": ("Пермский край", "г. Пермь"),
    "волгоград": ("Волгоградская область", "г. Волгоград"),
    "краснодар": ("Краснодарский край", "г. Краснодар"),
    "саратов": ("Саратовская область", "г. Саратов"),
    "тюмень": ("Тюменская область", "г. Тюмень"),
    "ярославль": ("Ярославская область", "г. Ярославль"),
    "тверь": ("Тверская область", "г. Тверь"),
    "тула": ("Тульская область", "г. Тула"),
    "рязань": ("Рязанская область", "г. Рязань"),
    "калуга": ("Калужская область", "г. Калуга"),
    "смоленск": ("Смоленская область", "г. Смоленск"),
    "липецк": ("Липецкая область", "г. Липецк"),
    "белгород": ("Белгородская область", "г. Белгород"),
    "курск": ("Курская область", "г. Курск"),
    "орел": ("Орловская область", "г. Орёл"),
    "орёл": ("Орловская область", "г. Орёл"),
    "брянск": ("Брянская область", "г. Брянск"),
    "иваново": ("Ивановская область", "г. Иваново"),
    "кострома": ("Костромская область", "г. Кострома"),
    "псков": ("Псковская область", "г. Псков"),
    "великий новгород": ("Новгородская область", "г. Великий Новгород"),
    "петрозаводск": ("Республика Карелия", "г. Петрозаводск"),
    "мурманск": ("Мурманская область", "г. Мурманск"),
    "архангельск": ("Архангельская область", "г. Архангельск"),
    "калининград": ("Калининградская область", "г. Калининград"),
    "владимир": ("Владимирская область", "г. Владимир"),
    "пенза": ("Пензенская область", "г. Пенза"),
    "ульяновск": ("Ульяновская область", "г. Ульяновск"),
    "ижевск": ("Удмуртская Республика", "г. Ижевск"),
    "барнаул": ("Алтайский край", "г. Барнаул"),
    "иркутск": ("Иркутская область", "г. Иркутск"),
    "томск": ("Томская область", "г. Томск"),
    "кемерово": ("Кемеровская область", "г. Кемерово"),
    "ставрополь": ("Ставропольский край", "г. Ставрополь"),
    "сочи": ("Краснодарский край", "г. Сочи"),
    "тольятти": ("Самарская область", "г. Тольятти"),
}

CONTEXT_CITY_TOKENS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![а-яё])(?:г\.?\s*)?(?:москва|мск)(?![а-яё])", re.IGNORECASE), "г. Москва"),
    (re.compile(r"(?<![а-яё])(?:г\.?\s*)?(?:санкт[-\s]?петербург|спб|питер)(?![а-яё])", re.IGNORECASE), "г. Санкт-Петербург"),
    (re.compile(r"(?<![а-яё])(?:г\.?\s*)?(?:екатеринбург|екб)(?![а-яё])", re.IGNORECASE), "Свердловская область, г. Екатеринбург"),
    (re.compile(r"(?<![а-яё])(?:г\.?\s*)?(?:новосибирск|нск)(?![а-яё])", re.IGNORECASE), "Новосибирская область, г. Новосибирск"),
    (re.compile(r"(?<![а-яё])(?:московская\s+обл\.?|мо)(?![а-яё])", re.IGNORECASE), "Московская область"),
    (re.compile(r"(?<![а-яё])(?:ленинградская\s+обл\.?|ло)(?![а-яё])", re.IGNORECASE), "Ленинградская область"),
)

# Постфиксы в выгрузках 1С: "Харовск г", "Кубенская ул", "Московская обл", "Кущёвская ст-ца"
INVERTED_TYPE_RE = re.compile(
    r"(?:(?<=^)|(?<=,\s))"
    r"([А-ЯЁA-Z0-9][А-ЯЁа-яёA-Za-z0-9\- ]{1,40}?[А-ЯЁа-яёA-Za-z])(?<!\d)\s+"
    r"(г\.?|пгт|дп|нп|ст-ца|станица|хутор|р-н|обл\.?|область|край|респ\.?|ул\.?|улица|пер\.?|переулок|пр-кт|просп\.?|проспект|пр-д|проезд|ш\.?|шоссе|б-р|бульвар|наб\.?|набережная|пл\.?|площадь|линия|мкр\.?|микрорайон|кв-л|квартал|деревня|село|пос\.?|пос[её]лок)"
    r"(?=\s*(?:,|$))",
    re.IGNORECASE,
)

# Объекты/ориентиры в строке адреса ("Хладокомбинат №14", "РЦ Северный", "Склад А-1", "ЯЛ")
FACILITY_MARKER_RE = re.compile(
    r"(?:^|[,;\s]+)((?:яндекс[\s\-]+лавка|я\.?\s*л\.?(?=\s|,|;|$)|(?:хладокомбинат|логистический\s+центр|распределительный\s+центр|терминал|база|склад|рц|лк|тк)\s*(?:№\s*[0-9А-Яа-я\-]+|«[^»]+»|\"[^\"]+\"|[А-ЯЁA-Z0-9\-]{1,20})?))",
    re.IGNORECASE,
)

CITY_INDICATOR_RE = re.compile(
    r"(?<![а-яё])(?:г\.|город|пгт|дп|дачный\s+пос[её]лок|нп|насел[её]нный\s+пункт|г\.?\s*п\.|р\.?\s*п\.|с\.?\s*п\.|пос\.|поселок|посёлок|п\.\s*[а-яё]|дер\.|деревня|д\.\s*[а-яё]|село|с\.\s*[а-яё]|станица|ст-ца|хутор|х\.\s*[а-яё]|москва|санкт[-\s]?петербург|шушары|долгопрудный|солнечногорск|харовск|мытищи|подольск|химки|мурино|кудрово)",
    re.IGNORECASE,
)

GEO_ANCHOR_RE = re.compile(
    r"(?:^|[\s,])(?:[1-6]\d{5})(?=$|[\s,])"
    r"|(?<![а-яё])(?:р-н|р-он|район|м\.?\s*р-н|г\.?\s*о\.|м\.?\s*о\.|г\.?\s*п\.|с\.?\s*п\.|р\.?\s*п\.|обл\.?|область|край|респ\.?|республика)",
    re.IGNORECASE,
)

# Справочник сокращений муниципальных образований строго по 1С БСП (МуниципальныеРайоны)
MUNICIPAL_1C_MAP: dict[str, str] = {
    "Г.О.": "Городской округ",
    "М.Р-Н": "муниципальный район",
    "ВН.ТЕР.": "Внутригородская территория",
    "ВН.ТЕР.Г.": "Внутригородская территория",
    "М.О.": "Муниципальный округ",
    "МУН. ОКР.": "Муниципальный округ",
    "Г.П.": "Городское поселение",
    "Г. П.": "Городское поселение",
    "ВН.Р-Н": "Внутригородской район",
    "С.П.": "Сельское поселение",
    "МЕЖ.ТЕР.": "Межселенная территория",
}

# Эталонный справочник сокращений адресных элементов (Населённые пункты, УДС, Здания/помещения)
ADDRESS_ELEMENT_ABBREVS: dict[str, dict[str, str]] = {
    "settlements": {
        "Город": "г.",
        "Посёлок городского типа": "пгт",
        "Посёлок": "п.",
        "Дачный посёлок": "дп",
        "Село": "с.",
        "Деревня": "д.",
        "Станица": "ст-ца",
        "Хутор": "х.",
        "Населённый пункт": "нп",
    },
    "roads": {
        "Улица": "ул.",
        "Проспект": "пр-кт",
        "Проезд": "пр-д",
        "Переулок": "пер.",
        "Площадь": "пл.",
        "Набережная": "наб.",
        "Бульвар": "б-р",
        "Шоссе": "ш.",
        "Линия": "линия",
        "Микрорайон": "мкр.",
        "Квартал": "кв-л",
    },
    "buildings": {
        "Дом": "д.",
        "Корпус": "к.",
        "Строение": "стр.",
        "Сооружение": "соор.",
        "Владение": "влд.",
        "Квартира": "кв.",
        "Комната": "комн.",
        "Помещение": "пом.",
        "Офис": "оф.",
        "Этаж": "эт.",
    },
}

_FLIP_TYPE_CANON: dict[str, str] = {
    "г": "г.",
    "город": "г.",
    "пгт": "пгт",
    "посёлок городского типа": "пгт",
    "поселок городского типа": "пгт",
    "п": "п.",
    "пос": "п.",
    "посёлок": "п.",
    "поселок": "п.",
    "дп": "дп",
    "село": "с.",
    "с": "с.",
    "деревня": "д.",
    "дер": "д.",
    "д": "д.",
    "станица": "ст-ца",
    "ст-ца": "ст-ца",
    "хутор": "х.",
    "х": "х.",
    "населённый пункт": "нп",
    "населенный пункт": "нп",
    "нп": "нп",
    "улица": "ул.",
    "ул": "ул.",
    "проспект": "пр-кт",
    "просп": "пр-кт",
    "пр-кт": "пр-кт",
    "проезд": "пр-д",
    "пр-д": "пр-д",
    "переулок": "пер.",
    "пер": "пер.",
    "площадь": "пл.",
    "пл": "пл.",
    "набережная": "наб.",
    "наб": "наб.",
    "бульвар": "б-р",
    "б-р": "б-р",
    "шоссе": "ш.",
    "ш": "ш.",
    "линия": "линия",
    "микрорайон": "мкр.",
    "мкр": "мкр.",
    "квартал": "кв-л",
    "кв-л": "кв-л",
    "территория": "тер.",
    "тер": "тер.",
    "аллея": "аллея",
    "тупик": "туп.",
    "туп": "туп.",
}

_EXTRA_ELEMENT_CANON: dict[str, str] = {
    "обл": "обл.",
    "область": "обл.",
    "край": "край",
    "респ": "Респ.",
    "республика": "Респ.",
    "ао": "АО",
    "аобл": "Аобл.",
    "р-н": "р-н",
    "район": "р-н",
    "округ": "округ",
    "гп": "гп.",
    "рп": "рп",
    "кп": "кп",
    "тракт": "тракт",
    "дом": "д.",
    "зд": "зд.",
    "здание": "зд.",
    "к": "к.",
    "корп": "к.",
    "корпус": "к.",
    "стр": "стр.",
    "строение": "стр.",
    "соор": "соор.",
    "сооружение": "соор.",
    "вл": "влд.",
    "влд": "влд.",
    "владение": "влд.",
    "лит": "лит.",
    "литера": "лит.",
    "кв": "кв.",
    "квартира": "кв.",
    "оф": "оф.",
    "офис": "оф.",
    "пом": "пом.",
    "помещение": "пом.",
    "ком": "комн.",
    "комн": "комн.",
    "комната": "комн.",
    "уч": "уч.",
    "участок": "уч.",
}


def canonical_1c_element_type(raw_type: str | None, *, is_block: bool = False) -> str:
    """Возвращает стандартное сокращение 1С с точками для адресного элемента."""
    raw = (raw_type or "").strip()
    if not raw:
        return ""
    key = raw.lower().rstrip(".")
    if is_block and key == "с":
        return "стр."
    if key in _FLIP_TYPE_CANON:
        return _FLIP_TYPE_CANON[key]
    if key in _EXTRA_ELEMENT_CANON:
        return _EXTRA_ELEMENT_CANON[key]
    return raw

# Преобразование длинных наименований ФНС/ГАР и полных слов в компактные сокращения 1С БСП / ФИАС
_ABBREV_1C_FULL_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"внутригородская\s+территория\s*\(внутригородское\s+муниципальное\s+образование\)\s+города\s+федерального\s+значения",
            re.IGNORECASE,
        ),
        "вн.тер.г.",
    ),
    (re.compile(r"\bвнутригородская\s+территория\b", re.IGNORECASE), "вн.тер."),
    (re.compile(r"\bвн\.?\s*тер\.?\s*г\.?", re.IGNORECASE), "вн.тер.г."),
    (re.compile(r"\bвн\.?\s*тер\.?", re.IGNORECASE), "вн.тер."),
    (re.compile(r"\bвнутригородской\s+район\b", re.IGNORECASE), "вн.р-н"),
    (re.compile(r"\bвн\.?\s*р-?н\.?", re.IGNORECASE), "вн.р-н"),
    (re.compile(r"\bгородской\s+округ\b", re.IGNORECASE), "г.о."),
    (re.compile(r"(?:(?<=^)|(?<=[\s,]))г\.?\s*о\.", re.IGNORECASE), "г.о."),
    (re.compile(r"\bмуниципальный\s+район\b", re.IGNORECASE), "м.р-н"),
    (re.compile(r"(?:(?<=^)|(?<=[\s,]))м\.?\s*р-?н\.?", re.IGNORECASE), "м.р-н"),
    (re.compile(r"\bмуниципальный\s+округ\b", re.IGNORECASE), "м.о."),
    (re.compile(r"\bмун\.?\s*окр\.?", re.IGNORECASE), "м.о."),
    (re.compile(r"(?:(?<=^)|(?<=[\s,]))м\.?\s*о\.", re.IGNORECASE), "м.о."),
    (re.compile(r"\bгородское\s+поселение\b", re.IGNORECASE), "г.п."),
    (re.compile(r"(?:(?<=^)|(?<=[\s,]))г\.?\s*п\.", re.IGNORECASE), "г.п."),
    (re.compile(r"\bсельское\s+поселение\b", re.IGNORECASE), "с.п."),
    (re.compile(r"(?:(?<=^)|(?<=[\s,]))с\.?\s*п\.", re.IGNORECASE), "с.п."),
    (re.compile(r"\bмежселенная\s+территория\b", re.IGNORECASE), "меж.тер."),
    (re.compile(r"\bмеж\.?\s*тер\.?", re.IGNORECASE), "меж.тер."),
    # Населённые пункты (составные выражения идут раньше одиночных слов)
    (re.compile(r"\bпос[её]лок\s+городского\s+типа\b|\bп\.?\s*г\.?\s*т\.?(?=\s|,|;|$)", re.IGNORECASE), "пгт"),
    (re.compile(r"\bгородской\s+пос[её]лок\b", re.IGNORECASE), "гп."),
    (re.compile(r"\bдачный\s+пос[её]лок\b|\bдп\.?(?=\s|,|;|$)", re.IGNORECASE), "дп"),
    (re.compile(r"\bнасел[её]нный\s+пункт\b|\bн\.?\s*п\.?(?=\s|,|;|$)", re.IGNORECASE), "нп"),
    (re.compile(r"\bобласть\b", re.IGNORECASE), "обл."),
    (re.compile(r"\bгород\b", re.IGNORECASE), "г."),
    (re.compile(r"\bпос[её]лок\b|\bпос\.", re.IGNORECASE), "п."),
    (re.compile(r"\bдеревня\b|\bдер\.", re.IGNORECASE), "д."),
    (re.compile(r"\bсело\b", re.IGNORECASE), "с."),
    (re.compile(r"\bстаница\b|\bст-ца\.?", re.IGNORECASE), "ст-ца"),
    (re.compile(r"\bхутор\b", re.IGNORECASE), "х."),
    # Элементы улично-дорожной сети
    (re.compile(r"\bулица\b", re.IGNORECASE), "ул."),
    (re.compile(r"\bпроспект\b|\bпросп\.|\bпр-?кт\.?(?=\s|,|;|$)", re.IGNORECASE), "пр-кт"),
    (re.compile(r"\bпроезд\b|\bпр-?д\.?(?=\s|,|;|$)", re.IGNORECASE), "пр-д"),
    (re.compile(r"\bпереулок\b|\bпер\.", re.IGNORECASE), "пер."),
    (re.compile(r"\bплощадь\b|\bпл\.", re.IGNORECASE), "пл."),
    (re.compile(r"\bнабережная\b|\bнаб\.", re.IGNORECASE), "наб."),
    (re.compile(r"\bбульвар\b|\bб-р\.?|\bбул\.", re.IGNORECASE), "б-р"),
    (re.compile(r"\bшоссе\b|\bш\.", re.IGNORECASE), "ш."),
    (re.compile(r"\bлиния\b", re.IGNORECASE), "линия"),
    (re.compile(r"\bмикрорайон\b|\bмкр-?н\.?(?=\s|,|;|$)|\bмкр\.?(?=\s|,|;|$)", re.IGNORECASE), "мкр."),
    (re.compile(r"\bквартал\b|\bкв-л\.?(?=\s|,|;|$)", re.IGNORECASE), "кв-л"),
    (re.compile(r"\bтерритория\b", re.IGNORECASE), "тер."),
    # Здания, сооружения и помещения ("кв." требует точки, чтобы не задеть "кв-л")
    (re.compile(r"\bдом\b", re.IGNORECASE), "д."),
    (re.compile(r"\bздание\b|\bзд\.", re.IGNORECASE), "зд."),
    (re.compile(r"\bкорпус\b|\bкорп\.", re.IGNORECASE), "к."),
    (re.compile(r"\bстроение\b|\bстр\.", re.IGNORECASE), "стр."),
    (re.compile(r"\bсооружение\b|\bсоор\.?(?=\s|,|;|$|\d)", re.IGNORECASE), "соор."),
    (re.compile(r"\bвладение\b|\bвлд\.?(?=\s|,|;|$|\d)|\bвл\.", re.IGNORECASE), "влд."),
    (re.compile(r"\bквартира\b|\bкв\.(?=\s|,|;|$|\d)", re.IGNORECASE), "кв."),
    (re.compile(r"\bкомната\b|\bкомн\.?(?=\s|,|;|$|\d)|\bком\.(?=\s|,|;|$|\d)", re.IGNORECASE), "комн."),
    (re.compile(r"\bпомещение\b|\bпомещ\.?(?=\s|,|;|$|\d)|\bпом\.(?=\s|,|;|$|\d)", re.IGNORECASE), "пом."),
    (re.compile(r"\bофис\b|\bоф\.(?=\s|,|;|$|\d)|\bоф(?=\s*\d)", re.IGNORECASE), "оф."),
    (re.compile(r"\bэтаж\b|\bэт\.(?=\s|,|;|$|\d)|\bэт(?=\s*\d)", re.IGNORECASE), "эт."),
)


def abbreviate_1c_address(text: str) -> str:
    """Приводит адресную строку к компактным сокращениям 1С БСП и убирает избыточные дубли префиксов."""
    s = (text or "").strip()
    if not s:
        return ""
    for pat, repl in _ABBREV_1C_FULL_RULES:
        s = pat.sub(repl, s)
    # Убираем технический префикс вн.тер.г. непосредственно перед посёлком/городом/деревней ("вн.тер.г. п. Шушары" -> "п. Шушары")
    s = re.sub(
        r"\bвн\.?\s*тер\.?\s*(?:г\.?)?\s+(?=(?:г|п|пос|д|с|х)\.|пгт\b|дп\b|нп\b|ст-ца\b)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    # Убираем дубли вида "г.о. Долгопрудный, г. Долгопрудный" и "г.о. г. Калининград, г. Калининград"
    s = re.sub(
        r"\b(?:г\.о\.|м\.о\.)\s+(?:г\.\s+)?([А-ЯЁA-Z][А-ЯЁа-яёA-Za-z0-9\- ]{1,40}?)\s*,\s*((?:г\.|пгт|п\.)\s*\1)\b",
        r"\2",
        s,
        flags=re.IGNORECASE,
    )
    # Убираем дубль вида "г.п. Фёдоровское, гп. Фёдоровское" -> "г.п. Фёдоровское"
    s = re.sub(
        r"\b(г\.п\.|с\.п\.)\s+([А-ЯЁA-Z][А-ЯЁа-яёA-Za-z0-9\- ]{1,40}?)\s*,\s*(?:г\.?п\.?|с\.?п\.?|п\.|с\.|д\.|пгт)?\s*\2\b",
        r"\1 \2",
        s,
        flags=re.IGNORECASE,
    )
    # Убираем повтор одного и того же города ("г. Москва, г. Москва" / "г. Москва Москва")
    s = re.sub(
        r"\b(г\.\s*([А-ЯЁA-Z][А-ЯЁа-яё\-]{2,}))(?:\s*,\s*|\s+)(?:г\.\s*)?\2\b",
        r"\1",
        s,
        flags=re.IGNORECASE,
    )
    # Убираем повтор одного и того же номера дома ("д. 45, д. 45" -> "д. 45")
    s = re.sub(
        r"\b(д\.\s*[0-9]+[А-ЯЁа-яёA-Za-z0-9/\-]*)\s*,?\s*\1\b",
        r"\1",
        s,
        flags=re.IGNORECASE,
    )
    # Убираем случайное задвоение точки и нормализуем пробелы
    s = re.sub(r"\.{2,}", ".", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*,\s*", ", ", s).strip(" ,;")
    return s


_LEGAL_ENTITY_RE = re.compile(
    r"(?<![а-яё])(?:ооо|оао|зао|пао|ао|тд|тк|гк|ип|кфх|нпо|fmcg|llc|ltd)(?![а-яё])",
    re.IGNORECASE,
)
_KNOWN_LOCALITY_WORDS_RE = re.compile(
    r"(?<![а-яё])(?:" + "|".join(re.escape(k) for k in LOCALITY_PARENT_MAP) + r")(?![а-яё])",
    re.IGNORECASE,
)
_STREET_NUMBER_PAIR_RE = re.compile(r"[а-яё]{4,}\s*,\s*\d{1,4}\b", re.IGNORECASE)
_STRICT_ADDR_MARKER_RE = re.compile(
    r"(?:\b[1-6]\d{5}\b"
    r"|(?<![а-яё])(?:МО|ЛО|Мск|СПб)(?![а-яё])"
    r"|\b(?:ул\.?|улица|пр-?кт|просп\.?|пр-?д|проезд|пер\.?|переулок|ш\.?|шоссе|б-р|бульвар|наб\.?|площадь|пл\.|мкр\.?|кв-л|линия|"
    r"обл\.?|область|край|респ\.?|р-н|район|округ|посел[её]к|поселение|[сг]\s*/\s*п|г\.?\s*о\.?|м\.?\s*о\.?|м\.?\s*р-?н|г\.?\s*п\.?|с\.?\s*п\.?|"
    r"г\.|город|пгт|дп|нп|ст-ца|хутор|село|деревня|пос\.?|тер\.?|территория|"
    r"д\.\s*\d+|дом\.?\s*№?\s*\d+|к\.\s*\d+|корп\.?|корпус|стр\.?|строение|соор\.?|сооружение|влд\.?|вл\.?|владение|зд\.?)\b)",
    re.IGNORECASE,
)


def has_address_signals(text: str | None) -> bool:
    """Проверяет наличие явных адресных признаков (отличает реальный адрес от названия организации/контрагента)."""
    txt = (text or "").strip()
    if not txt:
        return False
    return bool(
        _STRICT_ADDR_MARKER_RE.search(txt)
        or CITY_INDICATOR_RE.search(txt)
        or REGION_INDICATOR_RE.search(txt)
        or _KNOWN_LOCALITY_WORDS_RE.search(txt)
        or _STREET_NUMBER_PAIR_RE.search(txt)
    )


def is_non_address_org_only(raw_text: str | None, cleaned_text: str = "") -> bool:
    """Отсекает любые неадресные строки (названия компаний, бренды, 'Технология питания', 'Макрон', 'ИВЛ')."""
    return not (has_address_signals(raw_text) or has_address_signals(cleaned_text))


def canonical_1c_mun_type(short_or_full: str | None) -> tuple[str, str]:
    """Возвращает (сокращение 1С нижним регистром, полное наименование 1С из МуниципальныеРайоны)."""
    raw = (short_or_full or "").strip()
    if not raw:
        return "", ""
    abbr = abbreviate_1c_address(raw)
    upper_key = abbr.upper()
    if upper_key in MUNICIPAL_1C_MAP:
        return abbr.lower(), MUNICIPAL_1C_MAP[upper_key]
    for k, full_v in MUNICIPAL_1C_MAP.items():
        if full_v.lower() == raw.lower():
            return k.lower(), full_v
    return raw, raw


REGION_INDICATOR_RE = re.compile(
    r"(?<![а-яё])(?:область|обл\.?|край|республика|респ\.?|ао|автономный\s+округ|(?:г\.?\s*|город\s+)?(?:москва|санкт[-\s]?петербург|севастополь))(?![а-яё])",
    re.IGNORECASE,
)


@dataclass
class EnrichmentResult:
    raw: str
    enriched_text: str
    fias_search_queries: list[str]
    extracted_landmark: str | None = None
    inferred_city: str | None = None
    inferred_region: str | None = None
    city_enriched: bool = False
    region_enriched: bool = False
    notes: list[str] = field(default_factory=list)


def _normalize_spacing_and_abbrev(text: str) -> str:
    s = text.replace("\xa0", " ").strip()
    s = re.sub(r"[\"«»]", " ", s)
    # Удаляем страну из начала строки (ГАР и поиск не требуют РФ)
    s = re.sub(r"^\s*(?:российская\s+федерация|россия|рф)\s*,?\s*", "", s, flags=re.IGNORECASE)
    # Пробелы после запятых и сокращений ("ЛО,Тосненский", "г.Санкт-Петербург,Шушары", "вл.15", "Архангельскул.Павла", "6Лит.М")
    s = re.sub(
        r"([А-ЯЁа-яё]{4,})(?=(?:ул|пр-кт|пр-д|пер|ш|б-р|наб|пл|мкр)\.)",
        r"\1, ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"(\d)(?=(?:лит|к|стр|вл|влд|соор)\.)", r"\1 ", s, flags=re.IGNORECASE)
    s = re.sub(r",\s*", ", ", s)
    s = re.sub(
        r"\b(г|ул|д|п|с|х|пер|ш|б-р|стр|к|корп|пос|просп|пр-кт|пр-д|пл|наб|мкр|кв-л|дер|ст-ца|зд|влд|вл|соор|кв|ком|комн|пом|оф|эт)\.(?=[А-ЯЁа-яё0-9])",
        r"\1. ",
        s,
        flags=re.IGNORECASE,
    )
    # Сокращения субъектов, муниципалитетов и адресных элементов перед запросом в ФИАС
    replacements = [
        (r"(?<![а-яё])ЛО(?![а-яё])", "Ленинградская область"),
        (r"(?<![а-яё])МО(?![а-яё])", "Московская область"),
        (r"(?<![а-яё])(?:С-?Пб|СПБ|Спб)(?![а-яё])", "г. Санкт-Петербург"),
        (r"(?<![а-яё])(?:г\.?\s*)?Мск(?![а-яё])", "г. Москва"),
        (r"(?<![а-яё])Санкт[-\s]+Петербург(?![а-яё])", "г. Санкт-Петербург"),
        (r"(?<![а-яё])(?:ПГТ|п\.?\s*г\.?\s*т\.?)(?![а-яё])", "пгт"),
        (r"\bдп\.?(?=\s+[А-ЯЁа-яё])", "дачный посёлок"),
        (r"\bн\.?\s*п\.?(?=\s+[А-ЯЁа-яё])", "нп"),
        (r"\bст-?ца\.?(?=\s+[А-ЯЁа-яё])", "ст-ца"),
        (r"\bг\.?\s*о\.?(?=\s+[А-ЯЁа-яё])", "городской округ"),
        (r"\bм\.?\s*р-?н\.?(?=\s+[А-ЯЁа-яё])", "муниципальный район"),
        (r"\bм\.?\s*о\.?(?=\s+[А-ЯЁа-яё])", "муниципальный округ"),
        (r"\bмун\.?\s*окр\.?(?=\s+[А-ЯЁа-яё])", "муниципальный округ"),
        (r"\bвн\.?\s*тер\.?\s*г\.?(?=\s+)", "внутригородская территория"),
        (r"\bвн\.?\s*тер\.?(?=\s+)", "внутригородская территория"),
        (r"\bвн\.?\s*р-?н\.?(?=\s+)", "внутригородской район"),
        (r"\bг\.?\s*п\.?(?=\s+[А-ЯЁа-яё])", "городское поселение"),
        (r"\bг\s*/\s*п\b", "городское поселение"),
        (r"\bс\.?\s*п\.?(?=\s+[А-ЯЁа-яё])", "сельское поселение"),
        (r"\bс\s*/\s*п\b", "сельское поселение"),
        (r"\bмеж\.?\s*тер\.?(?=\s+)", "межселенная территория"),
        (r"(?<![а-яё])обл\.?(?=\s|,|$)", "область"),
        (r"(?<![а-яё])р-н(?=\s|,|$)", "район"),
        (r"\bпос\.(?=\s+[А-ЯЁа-яё])", "п."),
        (r"\bпросп\.?(?=\s+[А-ЯЁа-яё])", "пр-кт"),
        (r"\bкорп\.?(?=\s*[0-9А-ЯЁа-яё])", "к."),
        (r"\bдом\.?\s*№?\s*", "д. "),
        (r"\bУлица\b", "ул."),
        (r"\bПроезд\b", "пр-д"),
    ]
    for pat, repl in replacements:
        s = re.sub(pat, repl, s, flags=re.IGNORECASE if pat.startswith("\\b") else 0)
    # Восстанавливаем двойные "г. г." и дубль города подряд ("г. Москва Москва" -> "г. Москва")
    s = re.sub(r"\bг\.\s*г\.\s*", "г. ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(г\.\s*([А-ЯЁA-Z][А-ЯЁа-яё\-]{2,}))(?:\s*,\s*|\s+)(?:г\.\s*)?\2\b", r"\1", s, flags=re.IGNORECASE)
    # Нормализуем регистр "почтовая улица" -> "ул. Почтовая"
    s = re.sub(r",\s*([А-ЯЁа-яё\-]+)\s+улица(?=\s*(?:,|$))", r", ул. \1", s, flags=re.IGNORECASE)

    # Переворачиваем инвертированные 1С-суффиксы: "Харовск г" -> "г. Харовск", "Кущёвская ст-ца" -> "ст-ца Кущёвская"
    def _flip(m: re.Match[str]) -> str:
        name_part = m.group(1).strip()
        tp = m.group(2).strip().lower().rstrip(".")
        if tp in ("область", "обл"):
            return f"{name_part} область"
        if tp in ("район", "р-н"):
            return f"{name_part} район"
        if tp == "край":
            return f"{name_part} край"
        canon = _FLIP_TYPE_CANON.get(tp, tp)
        # Порядковые названия ("12-я линия", "3-й мкр.") не переворачиваем в префикс
        if canon in ("линия", "мкр.", "кв-л") and re.match(r"^\d", name_part):
            return f"{name_part} {canon}"
        return f"{canon} {name_part}"

    s = INVERTED_TYPE_RE.sub(_flip, s)
    # Склеиваем пробел между номером дома и литерой ("18 А" -> "18А")
    s = re.sub(r"\b(\d+)\s+([А-ЯЁA-Z])(?=\s*(?:,|$))", r"\1\2", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*,\s*", ", ", s).strip(" ,;")
    return s


def _extract_landmark(text: str) -> tuple[str, str | None]:
    landmarks: list[str] = []
    working = text
    for m in FACILITY_MARKER_RE.finditer(text):
        frag = m.group(1).strip(" ,;.")
        # Не трогаем, если это часть улицы ("Улица Складская")
        if re.search(r"складск", frag, re.IGNORECASE):
            continue
        landmarks.append(frag)
    if landmarks:
        for frag in landmarks:
            working = re.sub(rf"[,;\s]*{re.escape(frag)}", " ", working, count=1, flags=re.IGNORECASE)
        working = re.sub(r"\s+", " ", working)
        working = re.sub(r"\s*,\s*", ", ", working).strip(" ,;")
    return working, ("; ".join(dict.fromkeys(landmarks)) or None)


def _infer_city_from_context(context_hints: dict[str, Any] | None) -> str | None:
    if not context_hints:
        return None
    for key in ("default_city_hint",):
        v = str(context_hints.get(key) or "").strip()
        if v:
            return v
    blob = " ".join(
        str(context_hints.get(k) or "")
        for k in ("filename", "subject", "sender_email")
    )
    if blob.strip():
        for pat, city_label in CONTEXT_CITY_TOKENS:
            if pat.search(blob):
                return city_label
    return None


def _build_fias_queries(cleaned: str) -> list[str]:
    """Строит упорядоченный список поисковых строк для ФИАС ГАР от точной к общей."""
    queries: list[str] = []

    def _add(q: str) -> None:
        qn = re.sub(r"\s*,\s*,+", ", ", q)
        qn = re.sub(r"\s+", " ", qn).strip(" ,;")
        if qn and qn not in queries:
            queries.append(qn)

    _add(cleaned)
    # Вариант без индекса
    no_zip = re.sub(r"^\s*\d{6}\s*,?\s*", "", cleaned).strip()
    _add(no_zip)

    # Вариант с удалением района / устаревшего сельского/городского поселения и приведения пгт
    no_district = re.sub(
        r"(?:,\s*|\b)(?:[А-ЯЁа-яё\-]+\s+(?:район|р-н|м\.?\s*р-н|м\.?\s*о\.?|г\.?\s*о\.?)|(?:(?:сельское|городское)\s+)?поселение\s+[А-ЯЁа-яё\-]+)(?=\s*(?:,|$))",
        "",
        no_zip,
        flags=re.IGNORECASE,
    )
    no_district = re.sub(r"\bпгт\b", "", no_district, flags=re.IGNORECASE)
    _add(no_district)

    # Вариант только до номера дома (без стр./к./лит./комн./эт. и дополнительного влд. после д.)
    _subhouse_pat = (
        r",?\s*\b(?:(?:стр\.?|строение|соор\.?|сооружение|к\.|корп\.?|корпус|с\.|оф\.?|кв\.?|пом\.?|комн\.?|ком\.|комната|эт\.?|этаж)\s*[0-9]+[А-Яа-яA-Za-z/-]*|"
        r"(?:к|с)\s+[0-9]+[А-Яа-яA-Za-z]*|(?:лит\.|литера)\s*[А-ЯЁA-Za-z0-9]{1,5}|лит\s+[А-ЯЁA-Za-z0-9]{1,5})(?=\s*(?:[,;.]|$))"
    )
    _vl_after_house_pat = (
        r"(\b(?:д|зд)\.\s*[0-9]+[А-Яа-яA-Za-z/-]*)\s*,?\s*\bвл(?:д)?\.?\s*[0-9]+[А-Яа-яA-Za-z/-]*(?=\s*(?:[,;.]|$))"
    )
    no_subhouse = re.sub(_vl_after_house_pat, r"\1", re.sub(_subhouse_pat, "", no_zip, flags=re.IGNORECASE), flags=re.IGNORECASE)
    _add(no_subhouse)
    no_district_subhouse = re.sub(
        _vl_after_house_pat, r"\1", re.sub(_subhouse_pat, "", no_district, flags=re.IGNORECASE), flags=re.IGNORECASE
    )
    _add(no_district_subhouse)

    # Вариант только до улицы (без номера дома — для поиска street GUID и сверки дочерних домов)
    no_house = re.sub(
        r",?\s*\b(?:д\.?|дом(?:\s*№)?|влд\.?|владение|зд\.?|уч\.?|соор\.?|сооружение)\s*[0-9]+[А-Яа-яA-Za-z]?(?:[/-][0-9]+[А-Яа-яA-Za-z]?)?.*$",
        "",
        no_district,
        flags=re.IGNORECASE,
    )
    no_house = re.sub(r",\s*[0-9]+[А-Яа-яA-Za-z]?\s*$", "", no_house).strip()
    _add(no_house)

    # Короткий запрос "<город>, <улица>" без области и префиксов (спасает сложные муниципальные округа ГАР)
    bare_city_street = re.sub(
        r"(?:^|,\s*)(?:[А-ЯЁа-яё\-]+\s+(?:область|край)|республика\s+[А-ЯЁа-яё\-]+)\s*,?",
        "",
        no_house,
        flags=re.IGNORECASE,
    )
    bare_city_street = re.sub(
        r"\b(?:(?:г|ул|просп|ш|пер|наб|пл|мкр|п|г\.п|с\.п|х|с|д)\.|(?:пр-кт|пр-д|б-р|кв-л|линия|пгт|дп|нп|ст-ца)(?=\s|$))\s*",
        "",
        bare_city_street,
        flags=re.IGNORECASE,
    )
    _add(bare_city_street)
    return queries


def enrich_address_text(
    raw: str | None,
    *,
    context_hints: dict[str, Any] | None = None,
    default_city_hint: str = "",
    default_region_hint: str = "",
    auto_enrich_city: bool = True,
    rc_aliases: list[dict[str, Any]] | None = None,
) -> EnrichmentResult:
    raw_str = (raw or "").strip()
    if not raw_str:
        return EnrichmentResult(raw="", enriched_text="", fias_search_queries=[])

    # Удаляем телефоны, email, ФИО и контактные примечания по 152-ФЗ ДО обогащения и отправки в ФИАС
    pre_pii = preprocess_address(raw_str)
    working = _normalize_spacing_and_abbrev(pre_pii.cleaned_full or raw_str)
    notes: list[str] = []

    # Раскрываем краткие названия известных РЦ ("Перекрёсток Литвиново", "РЦ Шушары" и т.п.)
    rc_match = resolve_rc_alias(raw_str, aliases=rc_aliases) or resolve_rc_alias(working, aliases=rc_aliases)
    if rc_match:
        working, rc_label = rc_match
        notes.append(f"Раскрыт алиас РЦ: {rc_label}")

    working, landmark = _extract_landmark(working)
    low = working.lower()

    inferred_region: str | None = None
    inferred_city: str | None = None
    city_enriched = False
    region_enriched = False

    if auto_enrich_city:
        # Спец-случай: "д. Федоровское, ул. Почтовая" -> ЛО, Тосненский район, г.п. Фёдоровское
        if "федоровск" in low or "фёдоровск" in low:
            if not REGION_INDICATOR_RE.search(working) and (
                "почтов" in low or "тоснен" in low or "ленинград" in low
            ):
                working = re.sub(
                    r"(?:\bгородск(?:ое|ого)\s+поселени[ея]\s+|\bг\.?\s*п\.\s*|\b(?:гп|пгт|д|п)\.?\s*)?Ф[её]доровское",
                    "г.п. Фёдоровское",
                    working,
                    count=1,
                    flags=re.IGNORECASE,
                )
                if "тосненск" not in working.lower():
                    working = f"Тосненский район, {working}"
                working = f"Ленинградская область, {working}"
                inferred_region = "Ленинградская область"
                inferred_city = "г.п. Фёдоровское"
                region_enriched = True
                notes.append("Дополнен регион и район для н.п. Фёдоровское")

        low = working.lower()
        # Проверяем словарь городов/посёлков
        if not REGION_INDICATOR_RE.search(working):
            for key, (parent_reg, canon_city) in LOCALITY_PARENT_MAP.items():
                if re.search(rf"(?<![а-яё]){re.escape(key)}(?![а-яё])", low):
                    # Убираем дубль названия без типа, если вставляем префикс
                    has_type = bool(
                        re.search(
                            rf"\b(?:г|п|пос|г\.п|пгт)\.?\s+{re.escape(key)}\b",
                            low,
                        )
                    )
                    if parent_reg.lower() not in low:
                        working = f"{parent_reg}, {working}" if has_type else f"{parent_reg}, {canon_city}, {re.sub(rf'(?<![а-яё]){re.escape(key)}(?![а-яё])\s*,?\s*', '', working, count=1, flags=re.IGNORECASE)}"
                        inferred_region = parent_reg
                        region_enriched = True
                        if not has_type:
                            inferred_city = canon_city
                            city_enriched = True
                        notes.append(f"Дополнен регион: {parent_reg}")
                    break

        low = working.lower()
        # Если в адресе вообще нет ни города/н.п., ни области/района/индекса -> пробуем контекст (Мск/СПб из имени файла/темы или настройки)
        if not CITY_INDICATOR_RE.search(working) and not REGION_INDICATOR_RE.search(working) and not GEO_ANCHOR_RE.search(working):
            ctx_merged = dict(context_hints or {})
            if default_city_hint and not ctx_merged.get("default_city_hint"):
                ctx_merged["default_city_hint"] = default_city_hint
            hinted_city = _infer_city_from_context(ctx_merged)
            if hinted_city:
                # Аккуратно вставляем после индекса, если индекс есть в начале
                zip_m = re.match(r"^(\d{6})\s*,\s*(.+)$", working)
                if zip_m:
                    working = f"{zip_m.group(1)}, {hinted_city}, {zip_m.group(2)}"
                else:
                    working = f"{hinted_city}, {working}"
                inferred_city = hinted_city
                city_enriched = True
                notes.append(f"Город '{hinted_city}' дополнен по контексту — проверьте")
        elif default_region_hint and not REGION_INDICATOR_RE.search(working):
            working = f"{default_region_hint}, {working}"
            inferred_region = default_region_hint
            region_enriched = True
            notes.append(f"Регион '{default_region_hint}' дополнен по настройке — проверьте")

    working = re.sub(r",\s*,+", ", ", working)
    working = re.sub(r"\s+", " ", working).strip(" ,;")

    return EnrichmentResult(
        raw=raw_str,
        enriched_text=working,
        fias_search_queries=_build_fias_queries(working),
        extracted_landmark=landmark,
        inferred_city=inferred_city,
        inferred_region=inferred_region,
        city_enriched=city_enriched,
        region_enriched=region_enriched,
        notes=notes,
    )


def validate_address_completeness(
    *,
    raw_address: str | None,
    normalized_address: str | None,
    house_num: str,
    postal_code: str | None,
    fias_id: str | None,
    fias_details: dict[str, Any] | None,
    enrichment_notes: list[str] | None = None,
) -> list[str]:
    """Проверяет полноту и валидность адресных реквизитов и возвращает список замечаний."""
    issues: list[str] = []
    text_val = (normalized_address or raw_address or "").strip()
    if not text_val:
        return ["Адрес не заполнен"]

    details = fias_details or {}
    has_city = bool(
        details.get("city")
        or details.get("settlement")
        or CITY_INDICATOR_RE.search(text_val)
    )
    if not has_city:
        issues.append("Не указан город или населённый пункт")

    has_region = bool(
        details.get("region")
        or REGION_INDICATOR_RE.search(text_val)
    )
    if not has_region:
        issues.append("Не указан регион / субъект РФ")

    has_house_or_building = bool(
        house_num
        or details.get("house")
        or details.get("building")
        or re.search(r"\b(?:стр|соор|влд|зд)\.?\s*\d+", text_val, re.IGNORECASE)
    )
    if not has_house_or_building:
        issues.append("Не распознан номер дома")

    if not (postal_code or details.get("postal_code")):
        issues.append("Отсутствует почтовый индекс")

    if not fias_id:
        issues.append("Нет привязки к ФИАС/ГАР")
    elif (house_num or details.get("house")) and not details.get("house_fias_id"):
        issues.append("Найден до улицы/НП — дом не подтверждён в ГАР")

    for note in enrichment_notes or []:
        if note not in issues:
            issues.append(note)

    return issues


def resolve_stored_issues(
    *,
    raw_address: str | None,
    normalized_address: str | None,
    postal_code: str | None,
    fias_id: str | None,
    fias_details: dict[str, Any] | None,
    details_key: str = "validation_issues",
    house_fallback: str = "",
) -> list[str]:
    details = fias_details or {}
    stored = details.get(details_key)
    if isinstance(stored, list):
        return [str(x) for x in stored if x]
    return validate_address_completeness(
        raw_address=raw_address,
        normalized_address=normalized_address,
        house_num=house_fallback or str(details.get("house") or ""),
        postal_code=postal_code,
        fias_id=fias_id,
        fias_details=details,
    )
