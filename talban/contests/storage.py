"""Локальное приватное хранилище конкурсных работ на сервере в РФ (вне публичного /media/)."""
import datetime as dt
import os
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateContestStorage(FileSystemStorage):
    """Хранит загруженные работы в приватном каталоге на сервере, недоступном напрямую по URL."""

    @property
    def base_location(self) -> str:
        return os.fspath(settings.CONTEST_UPLOADS_ROOT)

    @property
    def location(self) -> str:
        return os.path.abspath(self.base_location)

    def deconstruct(self) -> tuple[str, list, dict]:
        return ("contests.storage.PrivateContestStorage", [], {})


def contest_work_path(_instance: object, filename: str) -> str:
    """Случайное имя файла без ФИО и прочих персональных данных в файловой системе."""
    ext = Path(filename).suffix.lower()
    return f"works/{dt.date.today():%Y/%m}/{uuid.uuid4().hex}{ext}"
