"""Теги шаблонов для двуязычного интерфейса: {% t "nav.home" %}, {% ui_date дата %}, {% ui_count 5 "count.materials" %}."""
import datetime as dt

from django import template
from django.utils import timezone

from core import i18n

register = template.Library()


def _lang(context: template.Context) -> str:
    return context.get("ui_lang", i18n.DEFAULT_LANG)


@register.simple_tag(takes_context=True)
def t(context: template.Context, key: str) -> str:
    return i18n.translate(key, _lang(context))


@register.simple_tag(takes_context=True)
def ui_date(context: template.Context, value: dt.date | None) -> str:
    if not value:
        return ""
    # В базе время хранится по Гринвичу; без перевода в якутское утренние материалы получали бы вчерашнюю дату.
    if isinstance(value, dt.datetime) and timezone.is_aware(value):
        value = timezone.localtime(value)
    return i18n.format_date(value, _lang(context))


@register.simple_tag(takes_context=True)
def ui_count(context: template.Context, number: int, key: str) -> str:
    return i18n.count_label(number or 0, key, _lang(context))


@register.simple_tag(takes_context=True)
def by_lang(context: template.Context, ru: str, sah: str) -> str:
    """Выбирает один из двух текстов по языку интерфейса; пустой якутский заменяется русским."""
    return (sah if _lang(context) == i18n.LANG_SAH else "") or ru
