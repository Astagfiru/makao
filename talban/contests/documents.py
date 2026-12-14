import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


BASE_IMAGE = Path(__file__).parent / "static" / "contests" / "award_base.jpg"
SERIF_FONT_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
    Path("C:/Windows/Fonts/georgia.ttf"),
    Path("C:/Windows/Fonts/times.ttf"),
)
SERIF_BOLD_FONT_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"),
    Path("C:/Windows/Fonts/georgiab.ttf"),
    Path("C:/Windows/Fonts/timesbd.ttf"),
)
SLIDE_WIDTH_EMU = 6_858_000
SLIDE_HEIGHT_EMU = 9_906_000

BOXES = {
    "heading": (849_078, 3_099_331, 5_159_829, 707_886),
    "subheading": (849_078, 3_764_174, 5_159_829, 307_777),
    "recipient": (378_823, 4_086_252, 6_113_416, 369_332),
    "details": (849_074, 4_392_922, 5_159_829, 1_477_328),
    "place": (849_075, 5_822_785, 5_159_828, 523_220),
    "contest": (620_490, 6_326_439, 5_630_082, 923_330),
    "editor_label": (620_490, 7_978_378, 1_763_475, 307_777),
    "editor_name": (3_693_517, 7_978_378, 1_534_888, 307_777),
    "location_year": (2_526_027, 8_835_925, 1_805_937, 338_554),
}

DOCUMENT_TYPES = {
    "diploma": {
        "heading_lines": ("ДИПЛОМ",),
        "subheading": "НАГРАЖДАЕТСЯ",
    },
    "certificate": {
        "heading_lines": ("СЕРТИФИКАТ",),
        "subheading": "ОБ УЧАСТИИ",
    },
    "thanks": {
        "heading_lines": ("БЛАГОДАРСТВЕННОЕ", "ПИСЬМО РУКОВОДИТЕЛЮ"),
        "subheading": "",
    },
}


def _scaled_box(box, image):
    x, y, width, height = box
    scale_x = image.width / SLIDE_WIDTH_EMU
    scale_y = image.height / SLIDE_HEIGHT_EMU
    return (
        round(x * scale_x),
        round(y * scale_y),
        round(width * scale_x),
        round(height * scale_y),
    )


def _font(size, bold=False):
    candidates = SERIF_BOLD_FONT_CANDIDATES if bold else SERIF_FONT_CANDIDATES
    for font_path in candidates:
        if font_path.is_file():
            return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default()


def _line_width(draw, words, fonts, space_width):
    width = 0
    for index, (word, bold) in enumerate(words):
        if index:
            width += space_width
        width += draw.textlength(word, font=fonts[bold])
    return width


def _wrap_runs(draw, runs, fonts, max_width):
    words = [
        (word, bold)
        for text, bold in runs
        for word in text.split()
    ]
    space_width = draw.textlength(" ", font=fonts[False])
    lines = []
    current = []
    for word in words:
        candidate = current + [word]
        if current and _line_width(draw, candidate, fonts, space_width) > max_width:
            lines.append(current)
            current = [word]
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines, space_width


def _draw_rich_block(draw, image, box, runs, size_pt, min_size_pt=11, max_lines=6):
    x, y, width, height = _scaled_box(box, image)
    max_width = width * 0.96
    scale = image.width / SLIDE_WIDTH_EMU

    for size_pt_candidate in range(size_pt, min_size_pt - 1, -1):
        pixel_size = max(1, round(size_pt_candidate * 12_700 * scale))
        fonts = {
            False: _font(pixel_size),
            True: _font(pixel_size, bold=True),
        }
        lines, space_width = _wrap_runs(draw, runs, fonts, max_width)
        line_height = round(pixel_size * 1.22)
        line_spacing = round(pixel_size * 0.12)
        total_height = len(lines) * line_height + max(0, len(lines) - 1) * line_spacing
        if len(lines) <= max_lines and total_height <= height * 0.94:
            top = y + (height - total_height) // 2
            for line in lines:
                line_width = _line_width(draw, line, fonts, space_width)
                cursor_x = x + (width - line_width) / 2
                for index, (word, bold) in enumerate(line):
                    draw.text((cursor_x, top), word, font=fonts[bold], fill="black")
                    cursor_x += draw.textlength(word, font=fonts[bold])
                    if index < len(line) - 1:
                        cursor_x += space_width
                top += line_height + line_spacing
            return
    raise ValueError("Text does not fit in the award template.")


def _draw_centered_lines(draw, image, box, lines, size_pt, bold=False, min_size_pt=11):
    x, y, width, height = _scaled_box(box, image)
    scale = image.width / SLIDE_WIDTH_EMU

    for size_pt_candidate in range(size_pt, min_size_pt - 1, -1):
        pixel_size = max(1, round(size_pt_candidate * 12_700 * scale))
        font = _font(pixel_size, bold=bold)
        boxes = [draw.textbbox((0, 0), line, font=font) for line in lines]
        line_heights = [max(1, bounds[3] - bounds[1]) for bounds in boxes]
        spacing = round(pixel_size * 0.12)
        total_height = sum(line_heights) + max(0, len(lines) - 1) * spacing
        if (
            max((bounds[2] - bounds[0] for bounds in boxes), default=0) <= width * 0.96
            and total_height <= height * 0.94
        ):
            top = y + (height - total_height) // 2
            for line, bounds, line_height in zip(lines, boxes, line_heights):
                line_width = bounds[2] - bounds[0]
                draw.text(
                    (x + (width - line_width) / 2 - bounds[0], top - bounds[1]),
                    line,
                    font=font,
                    fill="black",
                )
                top += line_height + spacing
            return
    raise ValueError("Text does not fit in the award template.")


def _draw_contest_lines(draw, image, lines):
    x, y, width, height = _scaled_box(BOXES["contest"], image)
    scale = image.width / SLIDE_WIDTH_EMU
    for size_pt in range(18, 11, -1):
        pixel_size = round(size_pt * 12_700 * scale)
        regular = _font(pixel_size)
        bold = _font(pixel_size, bold=True)
        fonts = {False: regular, True: bold}
        wrapped_lines = []
        for index, text in enumerate(lines):
            use_bold = index == 1
            wrapped, _ = _wrap_runs(
                draw,
                [(text, use_bold)],
                fonts,
                width * 0.96,
            )
            wrapped_lines.extend(
                (" ".join(word for word, _ in line), fonts[use_bold])
                for line in wrapped
            )
            if not wrapped:
                wrapped_lines.append(("", fonts[use_bold]))
        widths = [
            draw.textlength(text, font=font) for text, font in wrapped_lines
        ]
        line_height = round(pixel_size * 1.22)
        line_spacing = round(pixel_size * 0.08)
        total_height = (
            line_height * len(wrapped_lines)
            + max(0, len(wrapped_lines) - 1) * line_spacing
        )
        if max(widths, default=0) <= width * 0.96 and total_height <= height * 0.94:
            top = y + (height - total_height) // 2
            for (text, font), text_width in zip(wrapped_lines, widths):
                draw.text(
                    (x + (width - text_width) / 2, top),
                    text,
                    font=font,
                    fill="black",
                )
                top += line_height + line_spacing
            return
    raise ValueError("Contest text does not fit in the award template.")


def _clean_filename_part(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", value)
    return re.sub(r"\s+", "_", value.strip()).strip(" ._")


def build_award_filename(values):
    parts = [_clean_filename_part(values["recipient_name"])]
    if values["recipient_age"]:
        parts.extend(_clean_filename_part(values["recipient_age"]).split("_"))
    if values["document_type"] == "diploma":
        result = values["award_result"].strip()
        match = re.fullmatch(r"(\d+)\s*(?:-?е)?\s*(?:место)?", result, re.IGNORECASE)
        parts.extend((match.group(1), "место") if match else [result])
    elif values["document_type"] == "certificate":
        parts.extend(("сертификат", "участия"))
    else:
        parts.extend(("благодарность", "руководителю"))
    filename = "_".join(part for part in parts if part)
    if not filename:
        raise ValueError("Не удалось сформировать имя файла.")
    return filename + ".jpg"


def render_award_jpeg(values):
    document_type = values["document_type"]
    if document_type not in DOCUMENT_TYPES:
        raise ValueError("Неизвестный тип документа.")

    with Image.open(BASE_IMAGE) as background:
        image = background.convert("RGB")
    draw = ImageDraw.Draw(image)
    settings = DOCUMENT_TYPES[document_type]
    title_size = 40 if document_type != "thanks" else 25
    _draw_centered_lines(
        draw,
        image,
        BOXES["heading"],
        settings["heading_lines"],
        title_size,
        bold=True,
        min_size_pt=18,
    )
    if settings["subheading"]:
        _draw_rich_block(
            draw,
            image,
            BOXES["subheading"],
            [(settings["subheading"], True)],
            14,
        )

    recipient = values["recipient_name"].strip()
    if values["recipient_age"].strip():
        recipient += ", " + values["recipient_age"].strip()
    _draw_rich_block(draw, image, BOXES["recipient"], [(recipient, True)], 22)

    if document_type == "diploma":
        result = values["award_result"].strip()
        if result:
            match = re.fullmatch(r"(\d+)\s*(?:-?е)?\s*(?:место)?", result, re.IGNORECASE)
            result_text = (
                f"ЗАНЯВШИЙ(-АЯ) {match.group(1)} МЕСТО"
                if match
                else f"ЗАНЯВШИЙ(-АЯ) {result.upper()}"
            )
            _draw_rich_block(
                draw,
                image,
                BOXES["place"],
                [(result_text, True)],
                28,
                min_size_pt=17,
                max_lines=2,
            )

    details_x, details_y, details_width, details_height = BOXES["details"]
    detail_line_height = details_height // 3
    detail_boxes = (
        (
            details_x,
            details_y,
            details_width,
            detail_line_height,
        ),
        (
            details_x,
            details_y + detail_line_height,
            details_width,
            detail_line_height,
        ),
        (
            details_x,
            details_y + 2 * detail_line_height,
            details_width,
            details_height - 2 * detail_line_height,
        ),
    )
    detail_rows = []
    if values["institution"].strip():
        detail_rows.append([(values["institution"], False)])
    if values["leaders"].strip():
        detail_rows.append([(values["leaders_label"], True), (values["leaders"], False)])
    if values["work"].strip():
        detail_rows.append([(values["work_label"], True), (values["work"], False)])

    for box, runs in zip(detail_boxes, detail_rows):
        # Organization names and locality can form a long detail line. Give
        # that row room to wrap instead of leaving a paid participant without
        # documents when the text exceeds the original two-line layout.
        _draw_rich_block(draw, image, box, runs, 20, min_size_pt=8, max_lines=3)

    _draw_contest_lines(draw, image, (
        values["contest_line_1"],
        values["contest_line_2"],
        values["contest_line_3"],
    ))
    _draw_rich_block(
        draw, image, BOXES["editor_label"], [(values["editor_label"], False)], 14)
    _draw_rich_block(
        draw, image, BOXES["editor_name"], [(values["editor_name"], False)], 14)
    _draw_rich_block(
        draw, image, BOXES["location_year"], [(values["location_year"], False)], 16)

    output = io.BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True, progressive=True)
    return output.getvalue()
