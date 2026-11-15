"""Защита от забытого пароля по умолчанию: на сервере сайт не запускается, пока у администратора пароль «admin»."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError


def admins_with_default_password() -> list[str]:
    """Логины активных сотрудников сайта, у которых пароль всё ещё стандартный."""
    user_model = get_user_model()
    try:
        staff = list(user_model.objects.filter(is_staff=True, is_active=True))
    except DatabaseError:  # база ещё не создана (до первой миграции)
        return []
    return [user.get_username() for user in staff if user.check_password(settings.DEFAULT_ADMIN_PASSWORD)]


def default_password_message(usernames: list[str]) -> str:
    return (f"DEBUG=False, а у пользователя ({', '.join(usernames)}) пароль по умолчанию. Сайт не запущен. "
            f"Смените пароль: python manage.py changepassword {usernames[0]}")


def assert_admin_password_changed() -> None:
    """Вызывается при старте сервера (wsgi.py)."""
    if settings.DEBUG:
        return
    weak = admins_with_default_password()
    if weak:
        raise ImproperlyConfigured(default_password_message(weak))
