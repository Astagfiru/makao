"""Всё для поисковиков (Яндекс, Google): заголовки, описания, ключевые слова и структурированные данные.

Название «Талбан» везде стоит рядом со словами «якутский язык» и «саха тыла» — так поисковик понимает,
о чём сайт, и не путает его с похожими по звучанию словами. Запросов на русском больше, поэтому
русские слова идут первыми; якутские добавлены для тех, кто ищет сахалыы.
"""
import json
import re

from django.conf import settings
from django.utils.safestring import SafeString, mark_safe

BRAND = "Талбан"
BRAND_LATIN = "Talban"

HOME_TITLE = "Талбан — якутский язык, литература и культура Якутии · Саха тыла"
HOME_DESCRIPTION = (
    "Талбан (Talban) — сайт о якутском языке (саха тыла), якутской литературе и культуре народов Якутии: "
    "статьи на якутском и русском языках, олонхо, сказки, стихи, аудиозаписи и видео. "
    "Сахалыы саҥарабыт, суруйабыт."
)
TITLE_SUFFIX = "Талбан — якутский язык и культура"

KEYWORDS_RU = (
    "Талбан", "Talban", "якутский язык", "саха тыла", "Якутия", "Республика Саха (Якутия)",
    "якутская литература", "якутская культура", "якутские писатели", "якутские поэты", "олонхо", "ысыах",
    "якутские сказки", "якутские стихи", "якутские слова", "учить якутский язык", "родной язык",
    "народы Севера", "эвенский язык", "эвенкийский язык", "юкагирский язык", "долганы",
    "якутские обычаи", "история Якутии", "Саха этигэн тыла",
)
KEYWORDS_SAH = (
    "сахалыы", "саха литературата", "олоҥхо", "ыһыах", "остуоруйа", "ийэ тыл", "төрөөбүт тыл",
    "саха суруйааччылара", "хоһоон",
)
KEYWORDS = ", ".join(KEYWORDS_RU + KEYWORDS_SAH)

SAKHA_LETTERS = frozenset("ҕҥөһүҔҤӨҺҮ")
# Сколько якутских букв должно встретиться на каждые 1000 знаков, чтобы считать текст якутским
SAKHA_LETTERS_PER_1000 = 4
LANG_SAH = "sah"
LANG_RU = "ru"


def text_language(text: str) -> str:
    """«sah», если в тексте заметно много якутских букв, иначе «ru». Нужно для атрибута lang у статьи."""
    if not text:
        return LANG_RU
    sakha = sum(1 for char in text if char in SAKHA_LETTERS)
    return LANG_SAH if sakha * 1000 >= SAKHA_LETTERS_PER_1000 * len(text) else LANG_RU


def ld_json(data: dict) -> SafeString:
    """Структурированные данные schema.org для поисковиков. Символы < > & экранируются, чтобы не закрыть тег."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    escaped = raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return mark_safe(f'<script type="application/ld+json">{escaped}</script>')


def absolute(path: str) -> str:
    return path if re.match(r"^https?://", path) else f"{settings.SITE_URL}{path}"


def publisher(site_name: str, logo_url: str) -> dict:
    return {"@type": "Organization", "name": site_name, "alternateName": BRAND_LATIN,
            "url": f"{settings.SITE_URL}/", "logo": {"@type": "ImageObject", "url": logo_url}}


def website_data(site_name: str, logo_url: str, same_as: list[str]) -> dict:
    """Описание сайта целиком: название, латинское написание, поиск по сайту, связанные каналы."""
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite", "name": site_name, "alternateName": [BRAND_LATIN, "Талбан — саха тыла"],
                "url": f"{settings.SITE_URL}/", "inLanguage": ["ru", LANG_SAH],
                "description": HOME_DESCRIPTION,
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": f"{settings.SITE_URL}/poisk/?q={{search_term_string}}",
                    "query-input": "required name=search_term_string",
                },
            },
            {**publisher(site_name, logo_url), "sameAs": same_as},
        ],
    }


def breadcrumbs(items: list[tuple[str, str]]) -> dict:
    return {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [{"@type": "ListItem", "position": number, "name": name, "item": absolute(url)}
                            for number, (name, url) in enumerate(items, start=1)],
    }


def article_data(article, image_url: str, site_name: str, logo_url: str) -> dict:
    data = {
        "@context": "https://schema.org", "@type": "Article",
        "headline": article.title[:110], "description": article.excerpt,
        "inLanguage": article.content_lang,
        "datePublished": article.published_at.isoformat(), "dateModified": article.updated_at.isoformat(),
        "mainEntityOfPage": absolute(article.get_absolute_url()),
        "publisher": publisher(site_name, logo_url),
        "about": ["якутский язык", "культура Якутии"],
    }
    if image_url:
        data["image"] = [absolute(image_url)]
    if article.author_name:
        data["author"] = {"@type": "Person", "name": article.author_name}
    else:
        data["author"] = publisher(site_name, logo_url)
    return data
