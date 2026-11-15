import datetime as dt

from django.conf import settings
from django.http import HttpRequest

from . import i18n
from .channels import load_channels
from .models import SiteSettings


def site(request: HttpRequest) -> dict[str, object]:
    """Данные, которые нужны каждой странице: настройки, язык, рубрики для шапки, каналы для боковой колонки."""
    from articles.models import SAKHA_LETTERS, menu_rubrics  # импорт здесь, чтобы core не зависел от articles при загрузке

    lang = getattr(request, "ui_lang", i18n.DEFAULT_LANG)
    site_settings = SiteSettings.load()
    telegram_url = site_settings.telegram_url or settings.TELEGRAM_CHANNEL
    return {
        "site": site_settings,
        "site_tagline": site_settings.tagline(lang),
        "site_url": settings.SITE_URL,
        "ui_lang": lang,
        "menu_rubrics": menu_rubrics(),
        "channels": load_channels(),
        "telegram_url": telegram_url,
        "telegram_handle": telegram_url.rstrip("/").rsplit("/", 1)[-1],
        "sakha_letters": SAKHA_LETTERS,
        "current_year": dt.date.today().year,
        "csp_nonce": getattr(request, "csp_nonce", ""),
    }
