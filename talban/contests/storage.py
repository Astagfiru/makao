"""Приватное S3-хранилище конкурсных работ с локальным fallback для разработки."""
import datetime as dt
import os
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.exceptions import ImproperlyConfigured
from django.utils.deconstruct import deconstructible

if settings.CONTEST_S3_ENABLED:
    try:
        from storages.backends.s3 import S3Storage
    except ImportError as exc:
        raise ImproperlyConfigured("Для S3-хранилища установите django-storages[s3].") from exc

    StorageBackend = S3Storage
else:
    StorageBackend = FileSystemStorage


@deconstructible
class PrivateContestStorage(StorageBackend):
    """Хранит работы приватно в S3 или в каталоге вне публичного /media/."""

    def __init__(self) -> None:
        if settings.CONTEST_S3_ENABLED:
            super().__init__(
                location="contest-works",
                default_acl="private",
                querystring_auth=True,
                file_overwrite=False,
            )
        else:
            super().__init__(location=os.path.abspath(os.fspath(settings.CONTEST_UPLOADS_ROOT)))

    def deconstruct(self) -> tuple[str, list, dict]:
        return ("contests.storage.PrivateContestStorage", [], {})


def contest_work_path(_instance: object, filename: str) -> str:
    """Случайное имя файла без ФИО и прочих персональных данных в файловой системе."""
    ext = Path(filename).suffix.lower()
    return f"works/{dt.date.today():%Y/%m}/{uuid.uuid4().hex}{ext}"
