import json

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe

from . import ai, i18n
from .models import SiteSettings


@require_safe
def about(request: HttpRequest) -> HttpResponse:
    return render(request, "core/about.html", {"about_html": SiteSettings.load().about(request.ui_lang)})


@require_safe
def contacts(request: HttpRequest) -> HttpResponse:
    return render(request, "core/contacts.html")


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
    lines = [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /lang/",
        "Disallow: /poisk/",
        "Disallow: /ai/",
        "Disallow: /konkursy/oplata/",
        "Disallow: /konkursy/zayavka-prinyata/",
        "Disallow: /konkursy/payanyway/",
        "Disallow: /draft/",
        "Disallow: /publikaciya/yookassa/",
        f"Sitemap: {settings.SITE_URL}/sitemap.xml",
        "",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


MAX_AI_BODY = 5000  # байт: 800 знаков кириллицы — около 1600 байт, с запасом
AI_ERROR_STATUS = {"busy": 503, "day_limit": 429, "failed": 502, "not_sakha": 502}


def _from_this_site(request: HttpRequest) -> bool:
    """Запрос пришёл со страницы нашего сайта, а не с чужого (защита от расхода лимита чужими сайтами)."""
    origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
    allowed = {settings.SITE_URL, f"{request.scheme}://{request.get_host()}"}
    return any(origin == site or origin.startswith(f"{site}/") for site in allowed)


@csrf_exempt  # вход и сеанс не нужны, ничего не сохраняется; защита — проверка источника и лимиты
@never_cache
@require_POST
def ai_greeting(request: HttpRequest) -> JsonResponse:
    """Один ответ помощника на якутском по выбранному сценарию. Ничего не хранит."""
    if not settings.AI_ENABLED:
        return JsonResponse({"ok": False, "error": "off"}, status=404)
    if not _from_this_site(request) or len(request.body) > MAX_AI_BODY:
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    try:
        payload = json.loads(request.body or b"{}")
        text = ai.clean_request(str(payload.get("text", "")))
        mode = str(payload.get("mode", ai.DEFAULT_MODE))
    except (ValueError, AttributeError):
        return JsonResponse({"ok": False, "error": "bad"}, status=400)
    if len(text) < 3 or mode not in ai.MODES:
        return JsonResponse({"ok": False, "error": "bad"}, status=400)
    if ai.is_jailbreak(text, mode):  # попытка обойти правила — отказ сразу, без модели и без расхода лимитов
        return JsonResponse({"ok": True, "text": ai.REFUSAL})
    if ai.is_paused():  # лимит всех сервисов на сегодня исчерпан — даже не расходуем счётчики посетителя
        return JsonResponse({"ok": False, "error": "day_limit"}, status=429)
    if not ai.take_quota(request):
        return JsonResponse({"ok": False, "error": "limit"}, status=429)
    try:
        answer = ai.generate(text, mode)
    except ai.AiError as error:
        return JsonResponse({"ok": False, "error": error.code}, status=AI_ERROR_STATUS.get(error.code, 502))
    return JsonResponse({"ok": True, "text": answer})


def page_not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return render(request, "404.html", status=404)
