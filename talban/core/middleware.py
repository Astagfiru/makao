import secrets

from django.http import HttpRequest, HttpResponse

from . import i18n

# С чужих сайтов встраивается только видеоплеер — и только после нажатия посетителя.
FRAME_HOSTS = "https://www.youtube-nocookie.com https://rutube.ru https://vk.com https://vkvideo.ru"
CSP_TEMPLATE = (
    "default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self'; img-src 'self' data:; "
    "media-src 'self'; font-src 'self'; connect-src 'self' https://api.yookassa.ru https://*.yookassa.ru https://yookassa.ru https://*.yoomoney.ru https://yoomoney.ru; frame-src " + FRAME_HOSTS + "; "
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
