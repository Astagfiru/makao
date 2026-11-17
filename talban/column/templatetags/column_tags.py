"""Колонка редактора в других шаблонах: блок на главной, подпись под заметкой, поиск, schema.org."""
from django import template
from django.conf import settings
from django.utils.safestring import SafeString

from core import seo

from ..models import EditorProfile, Publication

register = template.Library()

TEASER_WORKS = 3
SEARCH_LIMIT = 6


@register.inclusion_tag("column/partials/teaser.html", takes_context=True)
def column_teaser(context: template.Context) -> dict:
    """Блок «Колонка редактора» на главной — выше блоков рубрик."""
    works = list(Publication.objects.published().with_page()
                 .exclude(category=Publication.Category.BOOK)[:TEASER_WORKS])
    return {"profile": EditorProfile.load(), "works": works, "ui_lang": context.get("ui_lang"),
            "request": context.get("request")}


@register.inclusion_tag("column/partials/byline.html", takes_context=True)
def editor_byline(context: template.Context) -> dict:
    """«Об авторе» под заметкой редактора."""
    return {"profile": EditorProfile.load(), "ui_lang": context.get("ui_lang"), "request": context.get("request")}


@register.simple_tag
def editor_profile() -> EditorProfile:
    return EditorProfile.load()


@register.simple_tag
def publication_matches(query: str) -> list[Publication]:
    """Научные работы, где встречаются все слова запроса (название, описание, аннотация, ключевые слова)."""
    words = query.lower().split()
    if not words:
        return []
    # SQLite не умеет искать кириллицу без учёта регистра, а работ немного — проверяем их здесь.
    found = []
    for item in Publication.objects.published().with_page():
        text = " ".join((item.title, item.citation, item.annotation, item.keywords, item.contents)).lower()
        if all(word in text for word in words):
            found.append(item)
    return found[:SEARCH_LIMIT]


def _person(profile: EditorProfile, url: str) -> dict:
    return {"@type": "Person", "name": profile.name, "alternateName": profile.short_name,
            "jobTitle": profile.regalia.split(",")[0], "url": url,
            "knowsAbout": [part.strip(" .") for part in profile.interests.split(";") if part.strip(" .")]}


@register.simple_tag
def profile_ld(profile: EditorProfile, page_url: str) -> SafeString:
    url = seo.absolute(page_url)
    return seo.ld_json({"@context": "https://schema.org", "@type": "ProfilePage", "url": url,
                        "mainEntity": _person(profile, url)})


@register.simple_tag
def publication_ld(publication: Publication, profile: EditorProfile, column_url: str) -> SafeString:
    is_book = publication.category == Publication.Category.BOOK
    data = {
        "@context": "https://schema.org", "@type": "Book" if is_book else "ScholarlyArticle",
        "name": publication.title, "headline": publication.title[:110],
        "author": _person(profile, seo.absolute(column_url)),
        "datePublished": str(publication.year), "inLanguage": publication.lang,
        "url": seo.absolute(publication.get_absolute_url()),
    }
    if publication.venue:
        data["publisher" if is_book else "isPartOf"] = {
            "@type": "Organization" if is_book else "Periodical", "name": publication.venue}
    if publication.annotation:
        data["abstract"] = publication.annotation_paragraphs[0][:1000]
    if publication.keywords:
        data["keywords"] = publication.keywords
    if publication.doi:
        data["sameAs"] = publication.doi_url
    if publication.pdf:
        data["encoding"] = {"@type": "MediaObject", "encodingFormat": "application/pdf",
                            "contentUrl": f"{settings.SITE_URL}{publication.pdf.url}"}
    return seo.ld_json(data)
