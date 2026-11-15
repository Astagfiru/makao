"""Картинки: уменьшение больших фото, перевод в лёгкий формат WebP и миниатюры для карточек."""
import logging
import os
import warnings
from io import BytesIO
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

THUMBS_DIR = "thumbs"
THUMB_QUALITY = 78
# Защита от «бомб» — крошечных файлов, которые в памяти разворачиваются в сотни мегабайт и роняют сервер.
# 50 млн точек хватает на фото с любого телефона; всё, что больше, отклоняется сразу, а не «с предупреждением».
Image.MAX_IMAGE_PIXELS = 50_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)

# Всё, что может пойти не так при чтении чужой картинки.
IMAGE_ERRORS = (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning)


def _fit(image: Image.Image, max_side: int) -> Image.Image:
    """Поворачивает фото так, как его сняли, и уменьшает до max_side по длинной стороне."""
    upright = ImageOps.exif_transpose(image)
    if upright.mode not in {"RGB", "RGBA"}:
        has_alpha = "A" in upright.getbands() or "transparency" in upright.info
        upright = upright.convert("RGBA" if has_alpha else "RGB")
    if max(upright.size) > max_side:
        upright.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return upright


def to_webp(source, max_side: int | None = None, quality: int | None = None) -> tuple[bytes, tuple[int, int]]:
    """Читает картинку (путь или открытый файл) и возвращает её в WebP вместе с размерами."""
    with Image.open(source) as image:
        fitted = _fit(image, max_side or settings.IMAGE_MAX_SIDE)
        buffer = BytesIO()
        fitted.save(buffer, "WEBP", quality=quality or settings.IMAGE_WEBP_QUALITY, method=4)
        return buffer.getvalue(), fitted.size


def write_atomically(target: Path, data: bytes) -> None:
    """Пишет файл так, чтобы никто не увидел его недописанным: сначала во временный, потом переименование."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def thumb_url(name: str, width: int) -> str:
    """Адрес миниатюры для файла из MEDIA_ROOT. Миниатюра создаётся при первом обращении.

    Если исходник не найден или не читается, возвращается адрес исходника — страница не ломается.
    """
    if not name:
        return ""
    original_url = f"{settings.MEDIA_URL}{name}"
    media_root = Path(settings.MEDIA_ROOT)
    source = media_root / name
    relative = Path(THUMBS_DIR) / str(width) / Path(name).with_suffix(".webp")
    target = media_root / relative
    if not target.exists():
        if not source.is_file():
            return original_url
        try:
            data, _size = to_webp(source, max_side=width, quality=THUMB_QUALITY)
            write_atomically(target, data)
        except IMAGE_ERRORS as error:
            logger.warning("Не удалось сделать миниатюру для %s: %s", name, error)
            return original_url
    return f"{settings.MEDIA_URL}{relative.as_posix()}"
