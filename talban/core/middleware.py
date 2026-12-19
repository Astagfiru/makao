import secrets
from urllib.parse import urlparse

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from . import i18n

# С чужих сайтов встраивается только видеоплеер — и только после нажатия посетителя.
FRAME_HOSTS = "https://www.youtube-nocookie.com https://rutube.ru https://vk.com https://vkvideo.ru"
_S3_MEDIA_ORIGIN = ""
if getattr(settings, "CONTEST_S3_ENABLED", False) and getattr(settings, "AWS_S3_ENDPOINT_URL", None):
    _parsed_s3 = urlparse(settings.AWS_S3_ENDPOINT_URL)
    if _parsed_s3.scheme and _parsed_s3.netloc:
        _S3_MEDIA_ORIGIN = f" {_parsed_s3.scheme}://{_parsed_s3.netloc} https://*.{_parsed_s3.netloc}"

CSP_TEMPLATE = (
    "default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self'; img-src 'self' data:; "
    f"media-src 'self'{_S3_MEDIA_ORIGIN}; font-src 'self'; connect-src 'self' https://api.yookassa.ru https://*.yookassa.ru https://yookassa.ru https://*.yoomoney.ru https://yoomoney.ru; frame-src " + FRAME_HOSTS + "; "
    "form-action 'self' https://*.yookassa.ru https://yookassa.ru https://*.yoomoney.ru https://yoomoney.ru; base-uri 'self'; frame-ancestors 'none'; object-src 'none'"
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
ADMIN_PREFIXES = ("/admin/", "/ckeditor5/")


class UiLanguageMiddleware:
    """Определяет язык интерфейса посетителя по cookie (русский, если выбора не было)."""

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request.ui_lang = i18n.normalize_lang(request.COOKIES.get(i18n.LANG_COOKIE))
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Content-Security-Policy и Permissions-Policy для страниц сайта.

    Админку не трогаем: у Django admin и редактора статей свои скрипты и стили.
    """

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        is_html = response.get("Content-Type", "").startswith("text/html")
        if is_html and not request.path.startswith(ADMIN_PREFIXES):
            policy = CSP_TEMPLATE.format(nonce=request.csp_nonce)
            if request.GET.get("embedded") == "1" and request.path.startswith("/konkursy/payanyway/"):
                policy = policy.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
            response.setdefault("Content-Security-Policy", policy)
        return response


class PageViewMiddleware:
    """Лёгкий счётчик просмотров HTML-страниц без ПДн и без cookie."""

    SKIP_PREFIXES = (
        "/admin/",
        "/ckeditor5/",
        "/static/",
        "/media/",
        "/api/",
        "/draft/",
        "/kursy/kabinet/",
        "/kursy/yookassa/",
        "/publikaciya/yookassa/",
    )
    BOT_MARKERS = ("bot", "spider", "crawl", "curl", "wget", "python", "headless", "slurp")

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if request.method != "GET" or response.status_code != 200:
            return response
        if not response.get("Content-Type", "").startswith("text/html"):
            return response
        path = request.path or "/"
        if path.startswith(self.SKIP_PREFIXES) or len(path) > 255:
            return response
        ua = (request.META.get("HTTP_USER_AGENT") or "").lower()
        if any(m in ua for m in self.BOT_MARKERS):
            return response

        import datetime as dt
        import hashlib
        from .models import PageView

        ip = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")
        raw_fp = f"{dt.date.today().isoformat()}|{ip}|{ua[:80]}|{path}"
        dedup_key = "pv:" + hashlib.sha256(raw_fp.encode("utf-8")).hexdigest()[:24]
        try:
            PageView.record_visit(path, dedup_key)
        except Exception:
            pass
        return response
