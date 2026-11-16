"""Структурированные данные schema.org в шаблонах: {% website_ld %}, {% article_ld article %}, {% breadcrumbs_ld … %}."""
from django import template
from django.utils.safestring import SafeString

from articles.images import thumb_url
from core import seo

register = template.Library()


@register.simple_tag(takes_context=True)
def website_ld(context: template.Context) -> SafeString:
    site = context["site"]
    same_as = [channel["url"] for channel in context.get("channels", [])]
    same_as += [url for url in (context.get("telegram_url"), site.vk_url) if url]
    return seo.ld_json(seo.website_data(site.site_name, context["logo_url"], same_as))


@register.simple_tag(takes_context=True)
def article_ld(context: template.Context, article) -> SafeString:
    image = thumb_url(article.cover.name, 960) if article.cover else ""
    return seo.ld_json(seo.article_data(article, image, context["site"].site_name, context["logo_url"]))


@register.simple_tag
def breadcrumbs_ld(*names_and_urls: str) -> SafeString:
    """Пары «название, адрес»: {% breadcrumbs_ld "Главная" "/" rubric.name rubric.get_absolute_url %}."""
    pairs = list(zip(names_and_urls[::2], names_and_urls[1::2]))
    return seo.ld_json(seo.breadcrumbs(pairs))
