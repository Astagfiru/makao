"""Lightweight JPEG publication certificate generator using the exact award_base.jpg layout."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageDraw

from contests.documents import (
    BOXES,
    _draw_centered_lines,
    _draw_rich_block,
    _font,
    _scaled_box,
)

BASE_IMAGE = Path(settings.BASE_DIR) / "publications" / "static" / "publications" / "publication_cert_base.jpg"
FALLBACK_BASE_IMAGE = Path(settings.BASE_DIR) / "contests" / "static" / "contests" / "award_base.jpg"

# Safe boxes inside award_base.jpg (EMU coordinates on 6_858_000 x 9_906_000 slide):
# Top logos end around Y=3_050_000; bottom round stamp & signature start around Y=7_500_000.
CERT_BOXES = {
    "details": (620_490, 4_460_000, 5_617_020, 540_000),
    "article": (620_490, 5_020_000, 5_617_020, 980_000),
    "rubric_date": (620_490, 6_040_000, 5_617_020, 460_000),
    "reg_number": (620_490, 6_520_000, 5_617_020, 380_000),
    "article_url": (620_490, 6_920_000, 5_617_020, 380_000),
}


@dataclass
class CertificateData:
    registration_number: str
    author_name: str
    author_details: str
    article_title: str
    rubric_name: str
    published_date: str
    article_url: str
    location_year: str


def _open_base_canvas() -> Image.Image:
    for candidate in (BASE_IMAGE, FALLBACK_BASE_IMAGE):
        if candidate.is_file():
            with Image.open(candidate) as background:
                return background.convert("RGB")
    img = Image.new("RGB", (1800, 2600), (252, 249, 242))
    draw = ImageDraw.Draw(img)
    draw.rectangle((60, 60, 1740, 2540), outline=(176, 138, 66), width=8)
    return img


def _draw_url_block(draw: ImageDraw.ImageDraw, image: Image.Image, box: tuple[int, int, int, int], url: str) -> None:
    """Wrap a long URL without spaces so it never overflows the certificate border."""
    x, y, width, height = _scaled_box(box, image)
    scale = image.width / 6_858_000
    max_width = width * 0.94
    for size_pt in range(12, 7, -1):
        pixel_size = max(1, round(size_pt * 12_700 * scale))
        font = _font(pixel_size)
        lines: list[str] = []
        current = ""
        for ch in url.strip():
            candidate = current + ch
            if current and draw.textlength(candidate, font=font) > max_width:
                lines.append(current)
                current = ch
            else:
                current = candidate
        if current:
            lines.append(current)
        line_h = round(pixel_size * 1.25)
        if len(lines) <= 2 and len(lines) * line_h <= height:
            top = y + (height - len(lines) * line_h) // 2
            for line in lines:
                line_w = draw.textlength(line, font=font)
                draw.text((x + (width - line_w) / 2, top), line, font=font, fill="black")
                top += line_h
            return
    # Fallback: truncate cleanly if still too long
    font = _font(max(1, round(8 * 12_700 * scale)))
    truncated = url.strip()[:65] + "…"
    line_w = draw.textlength(truncated, font=font)
    draw.text((x + (width - line_w) / 2, y), truncated, font=font, fill="black")


def render_publication_certificate_jpg(data: CertificateData) -> bytes:
    """Render an 1800x2600 JPEG certificate on the official stamped award_base.jpg."""
    image = _open_base_canvas()
    draw = ImageDraw.Draw(image)

    _draw_centered_lines(
        draw,
        image,
        BOXES["heading"],
        ("СЕРТИФИКАТ",),
        40,
        bold=True,
        min_size_pt=18,
    )
    _draw_rich_block(
        draw,
        image,
        BOXES["subheading"],
        [("О ПУБЛИКАЦИИ АВТОРСКОГО МАТЕРИАЛА", True)],
        14,
        min_size_pt=10,
        max_lines=2,
    )
    _draw_rich_block(
        draw,
        image,
        BOXES["recipient"],
        [(data.author_name.strip(), True)],
        22,
        min_size_pt=12,
        max_lines=2,
    )

    if data.author_details.strip():
        _draw_rich_block(
            draw,
            image,
            CERT_BOXES["details"],
            [(data.author_details.strip(), False)],
            15,
            min_size_pt=9,
            max_lines=2,
        )

    _draw_rich_block(
        draw,
        image,
        CERT_BOXES["article"],
        [("Материал: ", True), (f"«{data.article_title.strip()}»", False)],
        18,
        min_size_pt=10,
        max_lines=4,
    )
    _draw_rich_block(
        draw,
        image,
        CERT_BOXES["rubric_date"],
        [
            ("Рубрика: ", True),
            (data.rubric_name.strip(), False),
            ("   •   Дата публикации: ", True),
            (data.published_date.strip(), False),
        ],
        15,
        min_size_pt=10,
        max_lines=2,
    )
    _draw_rich_block(
        draw,
        image,
        CERT_BOXES["reg_number"],
        [("Регистрационный № ", True), (data.registration_number.strip(), False)],
        14,
        min_size_pt=10,
        max_lines=1,
    )
    _draw_url_block(draw, image, CERT_BOXES["article_url"], data.article_url)

    _draw_rich_block(draw, image, BOXES["editor_label"], [("Главный редактор:", False)], 14)
    _draw_rich_block(draw, image, BOXES["editor_name"], [("А.А. Кузьмина", False)], 14)
    _draw_rich_block(draw, image, BOXES["location_year"], [(data.location_year.strip(), False)], 16)

    output = io.BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True, progressive=True)
    return output.getvalue()
