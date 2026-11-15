from django import template

from articles.images import thumb_url

register = template.Library()


@register.filter
def thumb(image, width: int) -> str:
    """{{ article.cover|thumb:480 }} — адрес уменьшенной WebP-копии обложки."""
    return thumb_url(getattr(image, "name", "") or "", int(width))
