import datetime as dt

from django.conf import settings
from django.http import HttpRequest

from . import i18n
from .models import SiteSettings


def site(request: HttpRequest) -> dict[str, object]:
    """Данные, которые нужны каждой странице: настройки сайта, язык интерфейса, меню рубрик."""
    from articles.models import menu_rubrics  # импорт здесь, чтобы core не зависел от articles при загрузке

    lang = getattr(request, "ui_lang", i18n.DEFAULT_LANG)
    site_settings = SiteSettings.load()
    return {
        "site": site_settings,
        "site_tagline": site_settings.tagline(lang),
        "site_url": settings.SITE_URL,
        "ui_lang": lang,
        "ui_langs": i18n.LANGS,
        "menu_rubrics": menu_rubrics(),
        "current_year": dt.date.today().year,
        "csp_nonce": getattr(request, "csp_nonce", ""),
    }
