"""Работа с текстом: адреса страниц латиницей, краткое содержание, время чтения."""
import html
import re

from django.utils.html import strip_tags

# Русские и якутские буквы → латиница. Нужны, чтобы адреса страниц и имена файлов были без кириллицы.
TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ҕ": "gh", "ҥ": "ng", "ө": "o", "һ": "h", "ү": "u",
    # Те же якутские буквы, набранные похожими латинскими и казахскими знаками (встречается в старых статьях).
    "ɵ": "o", "ң": "ng", "ҧ": "p",
}
WORDS_PER_MINUTE = 160
DEFAULT_SLUG = "material"


def translit_slug(text: str, max_length: int = 80) -> str:
    """Превращает «Саха тыла» в «sakha-tyla»: только латинские буквы, цифры и дефисы."""
    latin = "".join(TRANSLIT.get(char, char) for char in text.lower())
    slug = re.sub(r"[^a-z0-9]+", "-", latin).strip("-")
    return slug[:max_length].strip("-") or DEFAULT_SLUG


def plain_text(markup: str) -> str:
    """HTML → обычный текст одной строкой (для поиска и краткого содержания)."""
    spaced = re.sub(r"<(br|/p|/div|/li|/h[1-6]|/td|/figcaption)\b[^>]*>", " ", markup, flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(strip_tags(spaced))).strip()


def shorten(text: str, limit: int) -> str:
    """Обрезает текст по границе слова и добавляет многоточие."""
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:—-«(")
    return f"{cut}…"


def reading_minutes(text: str) -> int:
    """Сколько минут читать текст (минимум одна)."""
    words = len(text.split())
    return max(1, round(words / WORDS_PER_MINUTE))
