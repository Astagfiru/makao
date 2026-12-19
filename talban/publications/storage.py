"""Private file storage for paid article submissions and certificates."""
from __future__ import annotations

import datetime as dt
import secrets
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible

from core.text import translit_slug


@deconstructible
class PrivateSubmissionStorage(FileSystemStorage):
    """Stores uploaded source documents and certificates outside MEDIA_ROOT."""

    def __init__(self) -> None:
        super().__init__(location=str(settings.CONTEST_UPLOADS_ROOT))


private_submission_storage = PrivateSubmissionStorage()


def _safe_stem(filename: str) -> str:
    return f"{translit_slug(Path(filename).stem, 48)}-{secrets.token_hex(3)}"


def submission_upload_path(instance: object, filename: str) -> str:
    ext = Path(filename).suffix.lower()[:10]
    return f"submissions/{dt.date.today():%Y/%m}/{_safe_stem(filename)}{ext}"


def submission_cover_path(instance: object, filename: str) -> str:
    ext = Path(filename).suffix.lower()[:10] or ".jpg"
    return f"submissions/covers/{dt.date.today():%Y/%m}/{_safe_stem(filename)}{ext}"


def certificate_upload_path(instance: object, filename: str) -> str:
    reg = getattr(instance, "registration_number", "") or secrets.token_hex(6)
    safe_reg = translit_slug(reg, 40)
    return f"certificates/{dt.date.today():%Y/%m}/{safe_reg}.jpg"
