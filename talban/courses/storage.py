"""Private storages for course videos (S3 or local) and course certificates."""
from __future__ import annotations

import datetime as dt
import secrets
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible

from core.text import translit_slug

if settings.CONTEST_S3_ENABLED:
    from storages.backends.s3boto3 import S3Boto3Storage

    @deconstructible
    class PrivateCourseVideoStorage(S3Boto3Storage):
        """Stores private course videos in S3 with signed 2-hour URLs."""

        location = "course-videos"
        default_acl = "private"
        file_overwrite = False
        querystring_auth = True
        querystring_expire = 7200
else:

    @deconstructible
    class PrivateCourseVideoStorage(FileSystemStorage):
        """Local fallback storage outside MEDIA_ROOT for course videos."""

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
