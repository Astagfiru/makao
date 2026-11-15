"""Куда и как сохраняются файлы, загруженные через админку."""
import datetime as dt
import logging
import secrets
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from PIL import Image, UnidentifiedImageError

from core.text import translit_slug

from .images import to_webp

logger = logging.getLogger(__name__)

EDITOR_DIR = "editor"
COVERS_DIR = "covers"
AUDIO_DIR = "audio"


def safe_stem(filename: str) -> str:
    """Имя файла латиницей без пробелов + случайный хвост, чтобы имена не совпадали."""
    return f"{translit_slug(Path(filename).stem, 50)}-{secrets.token_hex(3)}"


def _dated(folder: str, filename: str) -> str:
    return f"{folder}/{dt.date.today():%Y/%m}/{filename}"


def cover_path(instance: object, filename: str) -> str:
    return _dated(COVERS_DIR, f"{safe_stem(filename)}{Path(filename).suffix.lower()}")


def audio_path(instance: object, filename: str) -> str:
    return _dated(AUDIO_DIR, f"{safe_stem(filename)}{Path(filename).suffix.lower()}")


def optimized_image(upload, filename: str) -> ContentFile | None:
    """Уменьшенная WebP-копия загруженной картинки или None, если файл — не картинка."""
    try:
        data, _size = to_webp(upload)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        logger.warning("Файл %s не удалось обработать как картинку: %s", filename, error)
        return None
    return ContentFile(data, name=f"{safe_stem(filename)}.webp")


class EditorImageStorage(FileSystemStorage):
    """Картинки, вставленные в текст статьи: фото с телефона на 6 МБ превращается в WebP на ~200 КБ."""

    def _save(self, name: str, content) -> str:
        optimized = optimized_image(content, name)
        if optimized is None:
            return super()._save(_dated(EDITOR_DIR, f"{safe_stem(name)}{Path(name).suffix.lower()}"), content)
        return super()._save(_dated(EDITOR_DIR, optimized.name), optimized)
