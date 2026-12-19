import datetime as dt

from django.conf import settings
from django.http import HttpRequest

from . import i18n
from .channels import load_channels
from . import seo
from .models import SiteSettings


def site(request: HttpRequest) -> dict[str, object]:
    """Данные, которые нужны каждой странице: настройки, язык, рубрики для шапки, каналы для боковой колонки."""
    from articles.models import SAKHA_LETTERS, menu_rubrics  # импорт здесь, чтобы core не зависел от articles при загрузке
    from contests.models import Contest
    from courses.models import Course

    lang = getattr(request, "ui_lang", i18n.DEFAULT_LANG)
    site_settings = SiteSettings.load()
    telegram_url = site_settings.telegram_url or settings.TELEGRAM_CHANNEL
    from .models import PageView

    active_contest = Contest.objects.published().first()
    featured_course = Course.objects.filter(is_published=True).order_by("-is_featured", "order", "pk").first()
    return {
        "site": site_settings,
        "site_tagline": site_settings.tagline(lang),
        "site_url": settings.SITE_URL,
        "ui_lang": lang,
        "menu_rubrics": menu_rubrics(),
        "active_contest": active_contest,
        "featured_course": featured_course,
        "page_views": PageView.get_views(request.path or "/"),
        "channels": load_channels(),
        "telegram_url": telegram_url,
        "telegram_handle": telegram_url.rstrip("/").rsplit("/", 1)[-1],
        "sakha_letters": SAKHA_LETTERS,
        "current_year": dt.date.today().year,
        "csp_nonce": getattr(request, "csp_nonce", ""),
        "ai_enabled": settings.AI_ENABLED,
        "ai_service_name": settings.AI_SERVICE_NAME,
        "operator": site_settings.operator_info(),
        "policy_version": settings.CONTEST_POLICY_VERSION,
        "policy_date": settings.CONTEST_POLICY_DATE,
        "seo_keywords": seo.KEYWORDS,
        "seo_home_title": seo.HOME_TITLE,
        "seo_home_description": seo.HOME_DESCRIPTION,
        "seo_title_suffix": seo.TITLE_SUFFIX,
        "logo_url": f"{settings.SITE_URL}/static/img/favicon.svg",
    }
