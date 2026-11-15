"""python manage.py add_editor <логин> — учётная запись редактора (может всё про материалы, но не видит пользователей)."""
import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError, CommandParser

from core.management.commands.setup import EDITOR_GROUP

PASSWORD_BYTES = 12


class Command(BaseCommand):
    help = "Создаёт редактора сайта и один раз показывает его пароль."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("username", help="Логин латиницей, например angelina")

    def handle(self, *args, **options) -> None:
        user_model = get_user_model()
        username: str = options["username"]
        if user_model.objects.filter(username=username).exists():
            raise CommandError(f"Пользователь «{username}» уже есть. Сменить пароль: manage.py changepassword {username}")
        group = Group.objects.filter(name=EDITOR_GROUP).first()
        if group is None:
            raise CommandError("Сначала выполните: python manage.py setup")
        password = secrets.token_urlsafe(PASSWORD_BYTES)
        editor = user_model.objects.create_user(username, password=password, is_staff=True)
        editor.groups.add(group)
        self.stdout.write(self.style.SUCCESS(f"Редактор «{username}» создан."))
        self.stdout.write(f"Пароль (показывается один раз, сохраните): {password}")
