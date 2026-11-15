"""Язык интерфейса: русский (основной) и саха. Переводятся только надписи сайта, не статьи.

Выбор посетителя хранится в cookie. Надписи берутся из админки (модель UiString),
а если там пусто — из запасного набора в ui_strings.py.
"""
import datetime as dt

from django.core.cache import cache
from django.db import DatabaseError

from .ui_strings import UI_STRINGS

LANG_RU = "ru"
LANG_SAH = "sah"
LANGS = (LANG_RU, LANG_SAH)
DEFAULT_LANG = LANG_RU
LANG_COOKIE = "talban_lang"
LANG_COOKIE_AGE = 365 * 24 * 60 * 60

STRINGS_CACHE_KEY = "ui-strings"
# Сайт обслуживают несколько процессов, у каждого свой кэш: правка из админки дойдёт до всех за это время.
STRINGS_CACHE_SECONDS = 30

MONTHS_RU = ("января", "февраля", "марта", "апреля", "мая", "июня",
             "июля", "августа", "сентября", "октября", "ноября", "декабря")
# В якутском дата читается как «ыам ыйын 4 күнэ» — месяц уже стоит в нужной форме.
MONTHS_SAH = ("тохсунньу", "олунньу", "кулун тутар", "муус устар", "ыам ыйын", "бэс ыйын",
              "от ыйын", "атырдьах ыйын", "балаҕан ыйын", "алтынньы", "сэтинньи", "ахсынньы")


def normalize_lang(value: str | None) -> str:
    return value if value in LANGS else DEFAULT_LANG


def _load_strings() -> dict[str, dict[str, str]]:
    strings = {key: {LANG_RU: ru, LANG_SAH: sah} for key, (ru, sah) in UI_STRINGS.items()}
    from .models import UiString  # импорт здесь: модуль нужен и до готовности моделей

    try:
        rows = list(UiString.objects.values_list("key", "ru", "sah"))
    except DatabaseError:  # таблицы ещё нет (первый запуск до миграций) — работаем на запасном наборе
        return strings
    for key, ru, sah in rows:
        fallback = strings.get(key, {LANG_RU: key, LANG_SAH: key})
        strings[key] = {LANG_RU: ru or fallback[LANG_RU], LANG_SAH: sah or fallback[LANG_SAH]}
    return strings


def get_strings() -> dict[str, dict[str, str]]:
    return cache.get_or_set(STRINGS_CACHE_KEY, _load_strings, STRINGS_CACHE_SECONDS)


def clear_strings_cache() -> None:
    cache.delete(STRINGS_CACHE_KEY)


def translate(key: str, lang: str) -> str:
    """Надпись по ключу. Неизвестный ключ возвращается как есть — так ошибку сразу видно на странице."""
    entry = get_strings().get(key)
    if entry is None:
        return key
    return entry[normalize_lang(lang)]


def plural_form(number: int) -> str:
    """Русское склонение после числа: 1 материал, 2 материала, 5 материалов."""
    tail, tens = abs(number) % 10, abs(number) % 100
    if tail == 1 and tens != 11:
        return "one"
    if 2 <= tail <= 4 and not 12 <= tens <= 14:
        return "few"
    return "many"


def count_label(number: int, key: str, lang: str) -> str:
    """«123 материала» / «123 матырыйаал»."""
    return f"{number} {translate(f'{key}.{plural_form(number)}', lang)}"


def format_date(value: dt.date, lang: str) -> str:
    """«4 мая 2026» по-русски, «2026 с. ыам ыйын 4 күнэ» сахалыы."""
    if normalize_lang(lang) == LANG_SAH:
        return f"{value.year} с. {MONTHS_SAH[value.month - 1]} {value.day} күнэ"
    return f"{value.day} {MONTHS_RU[value.month - 1]} {value.year}"
