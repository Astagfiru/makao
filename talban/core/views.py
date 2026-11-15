from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_safe

from . import i18n
from .models import SiteSettings


@require_safe
def about(request: HttpRequest) -> HttpResponse:
    return render(request, "core/about.html", {"about_html": SiteSettings.load().about(request.ui_lang)})


@require_safe
def privacy(request: HttpRequest) -> HttpResponse:
    return render(request, "core/privacy.html")


@require_safe
def set_language(request: HttpRequest, code: str) -> HttpResponse:
    """Запоминает язык интерфейса в cookie и возвращает посетителя на ту же страницу."""
    target = request.GET.get("next", "/")
    is_safe = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    response = HttpResponseRedirect(target if is_safe else "/")
    response.set_cookie(
        i18n.LANG_COOKIE, i18n.normalize_lang(code), max_age=i18n.LANG_COOKIE_AGE,
        samesite="Lax", secure=not settings.DEBUG, httponly=True)
    return response


@require_safe
def robots_txt(request: HttpRequest) -> HttpResponse:
    lines = ["User-agent: *", "Disallow: /admin/", "Disallow: /lang/", "Disallow: /poisk/",
             f"Sitemap: {settings.SITE_URL}/sitemap.xml", ""]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def page_not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return render(request, "404.html", status=404)
