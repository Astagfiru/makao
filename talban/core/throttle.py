"""Защита входа в админку от подбора пароля: не больше нескольких неудачных попыток с одного адреса.

Адрес посетителя нигде не сохраняется — в кэше лежит только его хэш и счётчик, и то недолго.
"""
import hashlib
import ipaddress

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse

LOGIN_PATH = "/admin/login/"
TOO_MANY_ATTEMPTS = "Слишком много неудачных попыток входа. Подождите и попробуйте снова."
HTTP_TOO_MANY_REQUESTS = 429
IPV6_NETWORK_PREFIX = 64


def client_ip(request: HttpRequest) -> str:
    if settings.BEHIND_PROXY:  # за Caddy настоящий адрес посетителя — последний в X-Forwarded-For
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")


def client_network(request: HttpRequest) -> str:
    """Адрес для счётчика. У IPv6 одному абоненту выдают целую сеть /64 — считаем её одним посетителем."""
    raw = client_ip(request)
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/{IPV6_NETWORK_PREFIX}", strict=False).network_address)
    return str(address)


def _key(request: HttpRequest) -> str:
    digest = hashlib.sha256((settings.SECRET_KEY + client_network(request)).encode()).hexdigest()[:32]
    return f"login-attempts:{digest}"


def is_limited(request: HttpRequest) -> bool:
    return cache.get(_key(request), 0) >= settings.LOGIN_ATTEMPT_LIMIT


def register_failure(request: HttpRequest) -> None:
    """Каждая неудача заново отсчитывает паузу. set() вместо incr(): у файлового кэша incr сбрасывает срок хранения."""
    key = _key(request)
    cache.set(key, cache.get(key, 0) + 1, timeout=settings.LOGIN_ATTEMPT_WINDOW)


class LoginThrottleMiddleware:
    """Считает неудачные входы в админку и на время закрывает форму входа для слишком настойчивых."""

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        is_login_attempt = request.method == "POST" and request.path == LOGIN_PATH
        if is_login_attempt and is_limited(request):
            return HttpResponse(TOO_MANY_ATTEMPTS, status=HTTP_TOO_MANY_REQUESTS,
                                content_type="text/plain; charset=utf-8")
        response = self.get_response(request)
        # Удачный вход — это перенаправление; страница с формой снова — значит, пароль не подошёл.
        if is_login_attempt and response.status_code == 200:
            register_failure(request)
        return response
