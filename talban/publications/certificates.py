"""High-status JPEG publication certificate rendered on the pptx-derived official blank."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageDraw, ImageFilter
import segno

from contests.documents import _font

BASE_IMAGE = Path(settings.BASE_DIR) / "publications" / "static" / "publications" / "publication_cert_base.jpg"
FALLBACK_BASE_IMAGE = Path(settings.BASE_DIR) / "contests" / "static" / "contests" / "award_base.jpg"

INK_PRIMARY = (22, 31, 29)
INK_BODY = (46, 56, 53)
INK_MUTED = (82, 94, 90)
INK_CRIMSON = (145, 34, 30)
INK_LINK = (23, 91, 112)
GOLD_LINE = (182, 141, 64)

# Exact measured safe pixel coordinates on 1800x2600 publication_cert_base.jpg:
# Red logo ends at y=785; round blue stamp is x=652..1022, y=1951..2321; signature is x=1363..1619, y=2078..2213.
NBSP = "\u00a0"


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
    verify_url: str = ""
    operator_footer: str = "ИП Кузьмина А.А.  •  ИНН 141002587200  •  ОГРНИП 326140000073542  •  talban.ru"


def _apply_ru_nbsp(text: str) -> str:
    """Prevent awkward line breaks after short Russian prefixes/symbols (№, г., с., МБОУ, etc.)."""
    s = " ".join((text or "").split())
    s = re.sub(r"(?<=№)\s+", NBSP, s)
    s = re.sub(r"\s+(?=№)", NBSP, s)
    s = re.sub(r"\b(г\.|с\.|п\.|д\.|к\.|ул\.|им\.|от|в|на|и|к|по|о|об|из|за|до|при|для)\s+", rf"\1{NBSP}", s)
    s = re.sub(r"\s+(г\.|р\.|к\.)\b", rf"{NBSP}\1", s)
    return s


def _open_base_canvas() -> Image.Image:
    for candidate in (BASE_IMAGE, FALLBACK_BASE_IMAGE):
        if candidate.is_file():
            with Image.open(candidate) as background:
                return background.convert("RGB")
    img = Image.new("RGB", (1800, 2600), (252, 249, 242))
    draw = ImageDraw.Draw(img)
    draw.rectangle((60, 60, 1740, 2540), outline=GOLD_LINE, width=8)
    return img


def _line_width(draw: ImageDraw.ImageDraw, tokens: list[tuple[str, bool]], fonts: dict[bool, object], space_w: float) -> float:
    total = 0.0
    for idx, (word, bold) in enumerate(tokens):
        if idx:
            total += space_w
        total += draw.textlength(word, font=fonts[bold])
    return total


def _wrap_rich_runs(
    draw: ImageDraw.ImageDraw,
    runs: list[tuple[str, bool]],
    fonts: dict[bool, object],
    max_width: float,
) -> tuple[list[list[tuple[str, bool]]], float]:
    # Split ONLY on regular ASCII spaces so NBSP keeps indivisible groups together
    tokens: list[tuple[str, bool]] = []
    for text, bold in runs:
        for chunk in text.split(" "):
            if chunk:
                tokens.append((chunk, bold))
    space_w = draw.textlength(" ", font=fonts[False])
    lines: list[list[tuple[str, bool]]] = []
    current: list[tuple[str, bool]] = []
    for tok in tokens:
        candidate = current + [tok]
        if current and _line_width(draw, candidate, fonts, space_w) > max_width:
            lines.append(current)
            current = [tok]
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines, space_w


def _draw_box_runs(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    runs: list[tuple[str, bool]],
    *,
    start_px: int,
    min_px: int = 18,
    max_lines: int = 3,
    color: tuple[int, int, int] = INK_PRIMARY,
    line_mult: float = 1.28,
    valign: str = "center",
) -> None:
    """Draw centered rich text inside pixel box (x, y, w, h) with automatic font sizing."""
    x, y, w, h = box
    max_w = w * 0.96

    chosen = None
    for px in range(start_px, min_px - 1, -2):
        fonts = {False: _font(px, bold=False), True: _font(px, bold=True)}
        lines, space_w = _wrap_rich_runs(draw, runs, fonts, max_w)
        line_h = round(px * line_mult)
        total_h = len(lines) * line_h
        widest = max((_line_width(draw, ln, fonts, space_w) for ln in lines), default=0)
        if len(lines) <= max_lines and total_h <= h and widest <= max_w:
            chosen = (px, fonts, lines, space_w, line_h, total_h)
            break

    if chosen is None:
        px = min_px
        fonts = {False: _font(px, bold=False), True: _font(px, bold=True)}
        lines, space_w = _wrap_rich_runs(draw, runs, fonts, max_w)
        lines = lines[:max_lines]
        line_h = round(px * line_mult)
        total_h = len(lines) * line_h
        chosen = (px, fonts, lines, space_w, line_h, total_h)

    px, fonts, lines, space_w, line_h, total_h = chosen
    if valign == "top":
        top = y
    elif valign == "bottom":
        top = y + h - total_h
    else:
        top = y + (h - total_h) // 2

    for line in lines:
        lw = _line_width(draw, line, fonts, space_w)
        cursor_x = x + (w - lw) / 2
        for idx, (word, bold) in enumerate(line):
            draw.text((cursor_x, top), word, font=fonts[bold], fill=color)
            cursor_x += draw.textlength(word, font=fonts[bold])
            if idx < len(line) - 1:
                cursor_x += space_w
        top += line_h


def _draw_divider(draw: ImageDraw.ImageDraw, cx: int, y: int, half_len: int = 380) -> None:
    draw.line((cx - half_len, y, cx - 18, y), fill=GOLD_LINE, width=2)
    draw.line((cx + 18, y, cx + half_len, y), fill=GOLD_LINE, width=2)
    draw.polygon([(cx, y - 6), (cx + 6, y), (cx, y + 6), (cx - 6, y)], fill=INK_CRIMSON)


def _apply_soft_text_backdrop(image: Image.Image) -> Image.Image:
    """Apply a soft, halo-free luminous white veil behind the central text block for crisp print contrast."""
    rgba = image.convert("RGBA")
    # IMPORTANT: initialize transparent pixels with WHITE RGB (255,255,255,0) so GaussianBlur never creates a grey halo.
    veil = Image.new("RGBA", rgba.size, (255, 255, 255, 0))
    vdraw = ImageDraw.Draw(veil)
    vdraw.rounded_rectangle((190, 815, 1610, 1885), radius=56, fill=(255, 255, 255, 185))
    veil = veil.filter(ImageFilter.GaussianBlur(radius=42))
    return Image.alpha_composite(rgba, veil).convert("RGB")


def _draw_verification_qr(image: Image.Image, url: str) -> None:
    """Render a crisp verification QR code in the open bottom-right corner below the signature."""
    if not url:
        return
    qr = segno.make(url, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=5, border=2, dark="#161f1d", light="#ffffff")
    buf.seek(0)
    with Image.open(buf) as qr_src:
        qr_img = qr_src.convert("RGB").resize((152, 152), Image.Resampling.NEAREST)

    box_x, box_y = 1456, 2236
    pad = 6
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (box_x - pad, box_y - pad, box_x + 152 + pad, box_y + 152 + pad),
        radius=8,
        fill=(255, 255, 255),
        outline=(205, 210, 208),
        width=2,
    )
    image.paste(qr_img, (box_x, box_y))
    cap_font = _font(16, bold=False)
    cap = "Проверка"
    cap_w = draw.textlength(cap, font=cap_font)
    draw.text((box_x + (152 - cap_w) / 2, box_y + 152 + pad + 4), cap, font=cap_font, fill=INK_MUTED)


def render_publication_certificate_jpg(data: CertificateData) -> bytes:
    """Render an 1800x2600 official JPEG certificate on the pptx-derived Talban blank."""
    image = _apply_soft_text_backdrop(_open_base_canvas())
    draw = ImageDraw.Draw(image)
    w, h = image.size  # 1800 x 2600
    cx = w // 2
    mx = 190
    cw = w - 2 * mx  # 1420 px clean inner column

    # 1. Title & Subheading
    _draw_box_runs(
        draw,
        (mx, 815, cw, 118),
        [("СЕРТИФИКАТ", True)],
        start_px=96,
        min_px=64,
        max_lines=1,
        color=INK_PRIMARY,
    )
    _draw_box_runs(
        draw,
        (mx, 932, cw, 56),
        [("О ПУБЛИКАЦИИ АВТОРСКОГО МАТЕРИАЛА", True)],
        start_px=34,
        min_px=24,
        max_lines=1,
        color=INK_CRIMSON,
    )
    _draw_divider(draw, cx, 1002, half_len=400)

    # 2. Registration number & Date on ONE clean unbreakable line
    reg_group = f"Регистрационный{NBSP}№{NBSP}{data.registration_number.strip()}"
    date_group = f"Дата{NBSP}публикации:{NBSP}{data.published_date.strip()}{NBSP}г."
    _draw_box_runs(
        draw,
        (mx, 1020, cw, 56),
        [(reg_group, True), (f"   •   ", False), (date_group, False)],
        start_px=29,
        min_px=20,
        max_lines=1,
        color=INK_BODY,
    )

    # 3. Author attribution block
    _draw_box_runs(
        draw,
        (mx, 1094, cw, 46),
        [("Настоящий сертификат подтверждает, что", False)],
        start_px=28,
        min_px=22,
        max_lines=1,
        color=INK_MUTED,
    )
    _draw_box_runs(
        draw,
        (mx, 1144, cw, 112),
        [(_apply_ru_nbsp(data.author_name), True)],
        start_px=52,
        min_px=32,
        max_lines=2,
        color=INK_PRIMARY,
    )
    if data.author_details.strip():
        _draw_box_runs(
            draw,
            (mx + 30, 1256, cw - 60, 96),
            [(_apply_ru_nbsp(data.author_details), False)],
            start_px=31,
            min_px=20,
            max_lines=2,
            color=INK_BODY,
        )

    # 4. Editorial review statement & Article title
    _draw_box_runs(
        draw,
        (mx + 20, 1368, cw - 40, 82),
        [
            (
                _apply_ru_nbsp(
                    "опубликовал(а) на культурно-образовательном портале «Талбан» авторский материал, прошедший редакционную проверку:"
                ),
                False,
            )
        ],
        start_px=27,
        min_px=20,
        max_lines=2,
        color=INK_MUTED,
    )
    _draw_box_runs(
        draw,
        (mx + 20, 1460, cw - 40, 210),
        [(f"«{_apply_ru_nbsp(data.article_title)}»", True)],
        start_px=42,
        min_px=24,
        max_lines=4,
        color=INK_PRIMARY,
    )

    # 5. Dedicated Rubric line & Permanent verification URL line (never combined, never mid-word split)
    _draw_box_runs(
        draw,
        (mx + 20, 1686, cw - 40, 66),
        [(f"Раздел{NBSP}(рубрика):", True), (_apply_ru_nbsp(data.rubric_name), False)],
        start_px=29,
        min_px=20,
        max_lines=2,
        color=INK_BODY,
    )
    display_url = (data.verify_url or data.article_url).strip()
    _draw_box_runs(
        draw,
        (mx + 20, 1764, cw - 40, 90),
        [(f"Постоянный{NBSP}адрес{NBSP}и{NBSP}проверка{NBSP}подлинности:", False)],
        start_px=24,
        min_px=18,
        max_lines=1,
        color=INK_MUTED,
        valign="top",
    )
    _draw_box_runs(
        draw,
        (mx + 20, 1802, cw - 40, 64),
        [(display_url, True)],
        start_px=26,
        min_px=16,
        max_lines=1,
        color=INK_LINK,
        valign="top",
    )

    # 6. Bottom official block strictly aligned with pptx stamp (x=652..1022) & signature (x=1363..1619)
    _draw_box_runs(
        draw,
        (175, 2080, 445, 110),
        [(f"Главный{NBSP}редактор,", False), (f"канд.{NBSP}филол.{NBSP}наук:", False)],
        start_px=28,
        min_px=22,
        max_lines=2,
        color=INK_PRIMARY,
    )
    _draw_box_runs(
        draw,
        (1048, 2100, 295, 76),
        [(f"А.А.{NBSP}Кузьмина", True)],
        start_px=30,
        min_px=22,
        max_lines=1,
        color=INK_PRIMARY,
    )
    _draw_box_runs(
        draw,
        (mx, 2328, cw, 52),
        [(_apply_ru_nbsp(data.location_year), False)],
        start_px=30,
        min_px=22,
        max_lines=1,
        color=INK_PRIMARY,
    )
    if data.operator_footer.strip():
        _draw_box_runs(
            draw,
            (220, 2394, 1180, 40),
            [(data.operator_footer.strip(), False)],
            start_px=19,
            min_px=14,
            max_lines=1,
            color=INK_MUTED,
        )

    _draw_verification_qr(image, display_url)

    output = io.BytesIO()
    image.save(output, format="JPEG", quality=92, optimize=True, progressive=True)
    return output.getvalue()
