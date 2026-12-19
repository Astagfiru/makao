"""Private local storages for course videos and course certificates (outside MEDIA_ROOT)."""
from __future__ import annotations

import datetime as dt
import secrets
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible

from core.text import translit_slug


@deconstructible
class PrivateCourseVideoStorage(FileSystemStorage):
    """Stores private course videos on local disk outside MEDIA_ROOT."""

    def __init__(self) -> None:
        super().__init__(location=str(settings.CONTEST_UPLOADS_ROOT / "course-videos"))


@deconstructible
class PrivateCourseCertStorage(FileSystemStorage):
    """Stores course certificates outside MEDIA_ROOT."""

    def __init__(self) -> None:
        super().__init__(location=str(settings.CONTEST_UPLOADS_ROOT))


private_course_video_storage = PrivateCourseVideoStorage()
private_course_cert_storage = PrivateCourseCertStorage()


def course_video_upload_path(instance: object, filename: str) -> str:
    course = getattr(instance, "course", None)
    course_slug = getattr(course, "slug", "course")
    ext = Path(filename).suffix.lower()[:10] or ".mp4"
    stem = translit_slug(Path(filename).stem, 40) or "lesson"
    return f"{course_slug}/{stem}{ext}"


def course_cert_upload_path(instance: object, filename: str) -> str:
    reg = getattr(instance, "registration_number", "") or secrets.token_hex(6)
    safe_reg = translit_slug(reg, 40)
    return f"course_certificates/{dt.date.today():%Y/%m}/{safe_reg}.jpg"
