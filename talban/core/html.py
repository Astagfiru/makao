"""Очистка HTML статей: остаются только безопасные теги, свои картинки и свои аудио/видеофайлы.

Через эту очистку проходит всё, что сохраняется из редактора админки и что приходит при импорте.
"""
import re

import nh3
from django.conf import settings

ALLOWED_TAGS = frozenset({
    "p", "br", "hr", "strong", "b", "em", "i", "u", "s", "sub", "sup", "span", "div",
    "h2", "h3", "h4", "h5", "blockquote", "pre", "ul", "ol", "li", "a",
    "figure", "figcaption", "img", "audio", "video",
    "table", "thead", "tbody", "tr", "th", "td",
})
ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title", "width", "height"},
    "audio": {"src", "controls"},
    "video": {"src", "controls", "width", "height"},
    "ol": {"start"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}
# Классы, которые ставит редактор админки: по ним оформляются картинки и таблицы.
ALLOWED_CLASSES = {"figure": {"image", "table", "media"}}
URL_SCHEMES = frozenset({"http", "https", "mailto"})
LOCAL_FILE_TAGS = frozenset({"img", "audio", "video"})
FORCED_ATTRIBUTES = {
    "img": {"loading": "lazy", "decoding": "async"},
    "audio": {"preload": "none"},
    "video": {"preload": "metadata"},
}

# Пустой блок, в том числе с классом (<figure class="image"></figure> после удалённой картинки).
# Знак «>» внутри атрибутов очиститель nh3 всегда заменяет на &gt;, поэтому [^>]* не выйдет за пределы тега.
EMPTY_BLOCK = re.compile(r"<(p|div|figure|h[2-5]|li|span)(?:\s[^>]*)?>(?:\s|&nbsp;|<br\s*/?>)*</\1>", re.I)
TOP_HEADING = re.compile(r"<(/?)h1\b", re.I)
# Путь к своему файлу: только латиница, цифры, точка, дефис, подчёркивание и «/». Так не пройдут ни «..»,
# ни её зашифрованный вид «%2e%2e», ни параметры после «?».
LOCAL_FILE_PATH = re.compile(r"[A-Za-z0-9._/-]+")


def is_local_file(url: str) -> bool:
    prefix = settings.MEDIA_URL
    return url.startswith(prefix) and ".." not in url and LOCAL_FILE_PATH.fullmatch(url[len(prefix):]) is not None


def _keep_local_files(tag: str, attribute: str, value: str) -> str | None:
    """Картинки, аудио и видео — только из своей папки /media/: чужие адреса выбрасываются."""
    if tag in LOCAL_FILE_TAGS and attribute == "src":
        return value if is_local_file(value) else None
    return value


def clean_html(markup: str) -> str:
    """Возвращает безопасный HTML. Заголовок первого уровня остаётся только у самой статьи."""
    demoted = TOP_HEADING.sub(r"<\1h2", markup or "")
    cleaned = nh3.clean(
        demoted,
        tags=set(ALLOWED_TAGS),
        clean_content_tags={"script", "style", "iframe", "object", "embed", "noscript"},
        attributes={tag: set(names) for tag, names in ALLOWED_ATTRIBUTES.items()},
        allowed_classes={tag: set(names) for tag, names in ALLOWED_CLASSES.items()},
        attribute_filter=_keep_local_files,
        set_tag_attribute_values={tag: dict(values) for tag, values in FORCED_ATTRIBUTES.items()},
        url_schemes=set(URL_SCHEMES),
        link_rel="noopener noreferrer",
        strip_comments=True,
    )
    return _drop_empty_blocks(_drop_broken_media(cleaned)).strip()


def _drop_broken_media(markup: str) -> str:
    """Убирает картинки и плееры, у которых после очистки не осталось адреса файла."""
    without_images = re.sub(r"<img\b(?![^>]*\ssrc=)[^>]*>", "", markup, flags=re.I)
    return re.sub(r"<(audio|video)\b(?![^>]*\ssrc=)[^>]*>\s*</\1>", "", without_images, flags=re.I)


def _drop_empty_blocks(markup: str) -> str:
    previous = None
    while previous != markup:  # пустой абзац внутри пустого блока убирается за несколько проходов
        previous, markup = markup, EMPTY_BLOCK.sub("", markup)
    return re.sub(r"\n{3,}", "\n\n", markup)
