"""python manage.py fetch_channels — обновляет последние видео YouTube-каналов для боковой колонки."""
from django.core.management.base import BaseCommand

from core.channels import fetch_channels


class Command(BaseCommand):
    help = "Скачивает список последних видео и превью YouTube-каналов (на сервере запускается раз в 6 часов)."

    def handle(self, *args, **options) -> None:
        for line in fetch_channels():
            self.stdout.write(line)
