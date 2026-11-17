"""python manage.py seed_column --pdf-dir ПАПКА — заполняет колонку редактора списком публикаций.

Повторный запуск безопасен: уже созданные публикации не трогаются (с --update — перезаписываются данными
из column/seed_data.py). PDF берутся из папки по имени файла и загружаются, только если у работы ещё нет файла.
"""
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction

from articles.models import Article
from column.models import EditorProfile, Publication
from column.seed_data import COLUMN_ARTICLE_SLUGS, PUBLICATIONS


class Command(BaseCommand):
    help = "Заполняет колонку редактора: публикации, PDF и отметки на заметках редактора."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--pdf-dir", type=Path, help="Папка с PDF (имена — как в seed_data.py)")
        parser.add_argument("--update", action="store_true", help="Перезаписать уже созданные публикации")

    @transaction.atomic
    def handle(self, *args, pdf_dir: Path | None, update: bool, **options) -> None:
        profile = EditorProfile.load()
        created = updated = files = 0
        for raw in PUBLICATIONS:
            data = dict(raw)
            pdf_name = data.pop("pdf", "")
            publication = Publication.objects.filter(slug=data["slug"]).first()
            if publication is None:
                publication = Publication(**data)
                created += 1
            elif update:
                for field, value in data.items():
                    setattr(publication, field, value)
                updated += 1
            if pdf_name and pdf_dir and not publication.pdf:
                path = pdf_dir / pdf_name
                if path.is_file():
                    with path.open("rb") as handle:
                        publication.pdf.save(pdf_name, File(handle), save=False)
                    files += 1
                else:
                    self.stderr.write(f"Нет файла {path}")
            publication.save()
        marked = self._mark_articles(profile.short_name)
        self.stdout.write(self.style.SUCCESS(
            f"Публикаций: новых {created}, обновлено {updated}, загружено PDF {files}. "
            f"Заметок редактора отмечено: {marked}."))

    @staticmethod
    def _mark_articles(author: str) -> int:
        """Заметки редактора на сайте: галочка «Колонка редактора» и подпись, если её не было."""
        marked = 0
        for article in Article.objects.filter(slug__in=COLUMN_ARTICLE_SLUGS):
            article.editor_column = True
            article.author_name = article.author_name or author
            article.save()
            marked += 1
        return marked
