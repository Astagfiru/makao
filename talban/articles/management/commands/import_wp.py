"""python manage.py import_wp <папка export_for_migration> — перенос статей со старого сайта."""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError, CommandParser

from articles.wp_import import POSTS_FILE, PostImporter

SHOWN_PROBLEMS = 20


class Command(BaseCommand):
    help = "Переносит статьи, фото и аудио из выгрузки старого сайта. Можно запускать повторно."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("export_dir", type=Path, help="Папка с posts.json и media/")
        parser.add_argument("--limit", type=int, default=None, help="Перенести только первые N записей (для пробы)")

    def handle(self, *args, **options) -> None:
        export_dir: Path = options["export_dir"]
        if not (export_dir / POSTS_FILE).is_file():
            raise CommandError(f"В папке {export_dir} нет файла {POSTS_FILE}.")
        self.stdout.write("Переношу статьи и файлы — на 1,2 ГБ фото уходит несколько минут…")
        report = PostImporter(export_dir).run(limit=options["limit"])
        self.stdout.write(self.style.SUCCESS(report.summary()))
        for label, items in (("Не найден файл", report.missing_files), ("Испорченная картинка", report.bad_images)):
            for item in items[:SHOWN_PROBLEMS]:
                self.stdout.write(f"  {label}: {item}")
