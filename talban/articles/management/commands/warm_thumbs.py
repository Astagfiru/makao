"""python manage.py warm_thumbs — заранее готовит уменьшенные обложки, чтобы первый посетитель не ждал."""
from django.core.management.base import BaseCommand

from articles.images import thumb_url
from articles.models import Article

# Ширины, которые просят шаблоны: 480 — списки и боковые карточки, 960 — крупные карточки и страница материала.
THUMB_WIDTHS = (480, 960)


class Command(BaseCommand):
    help = "Создаёт недостающие миниатюры обложек. Уже готовые не трогает."

    def handle(self, *args, **options) -> None:
        names = Article.objects.exclude(cover="").values_list("cover", flat=True)
        ready = sum(1 for name in names for width in THUMB_WIDTHS if "/thumbs/" in thumb_url(name, width))
        self.stdout.write(self.style.SUCCESS(f"Миниатюр готово: {ready}."))
