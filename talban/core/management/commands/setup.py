"""python manage.py setup — готовит сайт к работе: база, администратор, рубрики, надписи интерфейса."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandParser

from articles.rubrics_seed import ensure_rubrics
from core.i18n import clear_strings_cache
from core.models import SiteSettings, UiString
from core.ui_strings import UI_STRINGS

EDITOR_GROUP = "Редактор"
# Что может редактор (мама): материалы, рубрики, настройки сайта и надписи. Пользователей не видит.
EDITOR_PERMISSIONS = (
    "add_article", "change_article", "delete_article", "view_article",
    "add_rubric", "change_rubric", "view_rubric",
    "change_sitesettings", "view_sitesettings",
    "change_uistring", "view_uistring",
    "add_publication", "change_publication", "delete_publication", "view_publication",
    "change_editorprofile", "view_editorprofile",
    "add_contest", "change_contest", "view_contest",
    "add_nomination", "change_nomination", "delete_nomination", "view_nomination",
    "change_contestapplication", "delete_contestapplication", "view_contestapplication",
    "view_consentlog",
    "view_articlesubmission", "change_articlesubmission", "view_publicationcertificate",
)


class Command(BaseCommand):
    help = "Создаёт базу, администратора, рубрики и надписи интерфейса. Повторный запуск безопасен."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--reset-admin-password", action="store_true",
                            help="Заново установить пароль администратора из файла .env")

    def handle(self, *args, **options) -> None:
        call_command("migrate", interactive=False, verbosity=0)
        self._ensure_admin(reset_password=options["reset_admin_password"])
        self._ensure_editor_group()
        SiteSettings.load()
        ensure_rubrics()
        created = self._sync_ui_strings()
        self.stdout.write(self.style.SUCCESS(f"Готово. Новых надписей интерфейса: {created}."))

    def _ensure_admin(self, reset_password: bool) -> None:
        user_model = get_user_model()
        admin = user_model.objects.filter(username=settings.ADMIN_USERNAME).first()
        if admin is None:
            user_model.objects.create_superuser(
                settings.ADMIN_USERNAME, settings.ADMIN_EMAIL, settings.ADMIN_PASSWORD)
            self.stdout.write(f"Создан администратор «{settings.ADMIN_USERNAME}».")
        elif reset_password or self._has_default_password_on_server(admin):
            admin.set_password(settings.ADMIN_PASSWORD)
            admin.save(update_fields=["password"])
            self.stdout.write("Пароль администратора обновлён из .env.")

    @staticmethod
    def _has_default_password_on_server(admin) -> bool:
        """База приехала с компьютера разработчика, где пароль был «admin»: на сервере его надо заменить."""
        return not settings.DEBUG and admin.check_password(settings.DEFAULT_ADMIN_PASSWORD)

    def _ensure_editor_group(self) -> None:
        group, _created = Group.objects.get_or_create(name=EDITOR_GROUP)
        group.permissions.set(Permission.objects.filter(codename__in=EDITOR_PERMISSIONS))

    def _sync_ui_strings(self) -> int:
        """Добавляет в базу надписи, которых там ещё нет. Существующие (возможно, исправленные) не трогает."""
        existing = set(UiString.objects.values_list("key", flat=True))
        missing = [UiString(key=key, ru=ru, sah=sah) for key, (ru, sah) in UI_STRINGS.items()
                   if key not in existing]
        UiString.objects.bulk_create(missing)
        # Надписи, которых больше нет в шаблонах, убираем, чтобы не путали редактора в админке.
        UiString.objects.exclude(key__in=list(UI_STRINGS)).delete()
        clear_strings_cache()
        return len(missing)
