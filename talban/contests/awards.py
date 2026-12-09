"""Генератор наградных документов (JPG), предпросмотр DOCX и отправка грамот на e-mail."""
from __future__ import annotations

import datetime as dt
import io
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

# A4 портрет при 150 DPI: чёткий текст и лёгкий файл (~150-250 КБ)
PAGE_W = 1240
PAGE_H = 1754

BG_COLOR = (251, 248, 241)         # слоновая кость
TERRACOTTA = (122, 46, 34)         # фирменный акцент «Талбан»
GOLD = (184, 147, 74)              # золотая рамка
INK = (34, 30, 27)                 # основной текст
MUTED = (102, 92, 82)              # подписи

DOC_TITLES = {
    "diploma": "ДИПЛОМ",
    "certificate": "СЕРТИФИКАТ",
    "thanks": "БЛАГОДАРСТВЕННОЕ ПИСЬМО",
}

FONT_CANDIDATES = {
    "serif_bold": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
        "C:/Windows/Fonts/timesbd.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ),
    "serif": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "C:/Windows/Fonts/georgia.ttf",
        "C:/Windows/Fonts/times.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ),
    "sans_bold": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ),
    "sans": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ),
}


def _load_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES.get(kind, ()):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in (text or "").splitlines():
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            trial = f"{current} {word}"
            bbox = draw.textbbox((0, 0), trial, font=font)
            if bbox[2] - bbox[0] <= max_width:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _draw_centered_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    y: int,
    font,
    fill: tuple[int, int, int],
    max_width: int = 980,
    line_gap: int = 12,
) -> int:
    for line in _wrap_text(draw, text, font, max_width):
        if not line:
            y += 18
            continue
        bbox = draw.textbbox((0, 0), line, font=font)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        x = (PAGE_W - w) // 2
        draw.text((x, y), line, font=font, fill=fill)
        y += h + line_gap
    return y


def default_recipient_name(application, doc_kind: str = "diploma") -> str:
    if doc_kind == "thanks":
        return (application.supervisor_name or "").strip() or (
            (application.participant_full_name or "").strip() or application.applicant_full_name.strip()
        )
    return (application.participant_full_name or "").strip() or application.applicant_full_name.strip()


def render_award_jpg(
    application,
    *,
    doc_kind: str = "diploma",
    recipient_name: str = "",
    result_text: str = "",
    extra_note: str = "",
    award_date: dt.date | None = None,
) -> bytes:
    """Формирует готовый наградной документ A4 в формате JPG (байты)."""
    kind = doc_kind if doc_kind in DOC_TITLES else "diploma"
    title = DOC_TITLES[kind]
    recipient = (recipient_name or default_recipient_name(application, kind)).strip()
    result = (result_text or application.evaluation_result or ("Участник" if kind != "thanks" else "")).strip()
    date_val = award_date or timezone.localdate()

    img = Image.new("RGB", (PAGE_W, PAGE_H), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Двойная декоративная рамка и уголки
    draw.rectangle((48, 48, PAGE_W - 48, PAGE_H - 48), outline=TERRACOTTA, width=5)
    draw.rectangle((66, 66, PAGE_W - 66, PAGE_H - 66), outline=GOLD, width=2)
    corner = 26
    for cx, cy in ((66, 66), (PAGE_W - 66 - corner, 66), (66, PAGE_H - 66 - corner), (PAGE_W - 66 - corner, PAGE_H - 66 - corner)):
        draw.rectangle((cx, cy, cx + corner, cy + corner), outline=TERRACOTTA, width=2)

    f_kicker = _load_font("sans_bold", 22)
    f_title = _load_font("serif_bold", 78 if kind != "thanks" else 56)
    f_result = _load_font("serif_bold", 42)
    f_lead = _load_font("sans", 26)
    f_name = _load_font("serif_bold", 48)
    f_body = _load_font("sans", 26)
    f_body_bold = _load_font("sans_bold", 28)
    f_small = _load_font("sans", 21)

    y = 135
    y = _draw_centered_lines(draw, "ОБРАЗОВАТЕЛЬНЫЙ ПОРТАЛ «ТАЛБАН» · TALBAN.RU", y, f_kicker, MUTED, line_gap=8)
    y += 12
    draw.line((360, y, PAGE_W - 360, y), fill=GOLD, width=2)
    y += 55

    y = _draw_centered_lines(draw, title, y, f_title, TERRACOTTA, max_width=1020, line_gap=14)
    y += 18

    if kind != "thanks" and result:
        y = _draw_centered_lines(draw, result.upper(), y, f_result, GOLD, line_gap=10)
        y += 26
    else:
        y += 20

    lead = "выражается" if kind == "thanks" else "награждается"
    y = _draw_centered_lines(draw, lead, y, f_lead, MUTED, line_gap=10)
    y += 16

    y = _draw_centered_lines(draw, recipient, y, f_name, INK, max_width=980, line_gap=14)
    y += 10
    draw.line((220, y, PAGE_W - 220, y), fill=GOLD, width=2)
    y += 38

    meta_parts = []
    if application.locality:
        meta_parts.append(application.locality.strip())
    if application.study_or_work_place and kind != "thanks":
        meta_parts.append(application.study_or_work_place.strip())
    if meta_parts:
        y = _draw_centered_lines(draw, ", ".join(meta_parts), y, f_body, MUTED, max_width=940, line_gap=10)
        y += 22

    if kind == "thanks":
        participant = (application.participant_full_name or application.applicant_full_name).strip()
        intro = (
            f"за подготовку участника ({participant}) и вклад в развитие "
            "творческого потенциала в рамках дистанционного конкурса"
        )
    else:
        intro = "за участие в дистанционном творческом конкурсе"
    y = _draw_centered_lines(draw, intro, y, f_body, INK, max_width=940, line_gap=10)
    y += 14

    contest_title = f"«{application.contest.title_ru}»"
    y = _draw_centered_lines(draw, contest_title, y, f_body_bold, TERRACOTTA, max_width=960, line_gap=10)
    y = _draw_centered_lines(
        draw,
        "(посвящён Году культуры в Республике Саха (Якутия))",
        y,
        f_small,
        MUTED,
        max_width=960,
        line_gap=10,
    )
    y += 24

    if application.nomination:
        y = _draw_centered_lines(
            draw,
            f"Номинация: «{application.nomination.name_ru}»",
            y,
            f_body_bold,
            INK,
            max_width=940,
            line_gap=10,
        )
    if application.work_title:
        y = _draw_centered_lines(
            draw,
            f"Конкурсная работа: «{application.work_title}»",
            y,
            f_body,
            INK,
            max_width=940,
            line_gap=10,
        )
    if kind != "thanks" and application.supervisor_name:
        y += 12
        y = _draw_centered_lines(
            draw,
            f"Руководитель: {application.supervisor_name.strip()}",
            y,
            f_small,
            MUTED,
            max_width=940,
            line_gap=8,
        )
    if extra_note.strip():
        y += 16
        y = _draw_centered_lines(draw, extra_note.strip(), y, f_small, MUTED, max_width=920, line_gap=8)

    # Нижняя строка: дата, номер, организатор
    footer_y = PAGE_H - 220
    draw.line((130, footer_y, PAGE_W - 130, footer_y), fill=GOLD, width=1)
    footer_y += 28
    date_str = date_val.strftime("%d.%m.%Y")
    draw.text((130, footer_y), f"г. Якутск · {date_str}", font=f_small, fill=MUTED)
    draw.text((130, footer_y + 34), f"Рег. № {application.public_number}", font=f_small, fill=MUTED)

    right_text = "Организатор: ИП Кузьмина А. А."
    bbox = draw.textbbox((0, 0), right_text, font=f_small)
    draw.text((PAGE_W - 130 - (bbox[2] - bbox[0]), footer_y), right_text, font=f_small, fill=INK)
    right_sub = "Образовательный портал talban.ru"
    bbox2 = draw.textbbox((0, 0), right_sub, font=f_small)
    draw.text((PAGE_W - 130 - (bbox2[2] - bbox2[0]), footer_y + 34), right_sub, font=f_small, fill=MUTED)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90, optimize=True)
    return out.getvalue()


def extract_docx_preview(file_obj, max_chars: int = 8000) -> str:
    """Извлекает текст абзацев из .docx без сторонних зависимостей для быстрого чтения в админке."""
    raw = file_obj.read()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if "word/document.xml" not in archive.namelist():
            return ""
        xml_bytes = archive.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    total = 0
    for elem in root.iter():
        if elem.tag.endswith("}p"):
            texts = [t.text for t in elem.iter() if t.tag.endswith("}t") and t.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
                total += len(line) + 1
                if total >= max_chars:
                    paragraphs.append("… (показан фрагмент документа)")
                    break
    return "\n\n".join(paragraphs)


def send_award_email(
    application,
    jpg_bytes: bytes,
    *,
    doc_kind: str = "diploma",
    recipient_name: str = "",
    result_text: str = "",
) -> None:
    """Отправляет готовый JPG наградного документа на e-mail заявителя."""
    if not settings.EMAIL_ENABLED:
        raise RuntimeError("SMTP-почта не настроена в .env.")
    if not application.applicant_email:
        raise RuntimeError("У заявки не указан адрес электронной почты.")

    kind = doc_kind if doc_kind in DOC_TITLES else "diploma"
    title = DOC_TITLES[kind].capitalize()
    recipient = (recipient_name or default_recipient_name(application, kind)).strip()
    result = (result_text or application.evaluation_result or "").strip()

    subject = f"{title} конкурса «{application.contest.title_ru}» — заявка {application.public_number}"
    lines = [
        "Здравствуйте!",
        "",
        f"Направляем вам наградной документ ({title.lower()}) по итогам конкурса «{application.contest.title_ru}».",
        f"Получатель: {recipient}",
    ]
    if result and kind != "thanks":
        lines.append(f"Результат: {result}")
    if application.nomination:
        lines.append(f"Номинация: {application.nomination.name_ru}")
    if application.work_title:
        lines.append(f"Работа: {application.work_title}")
    lines.extend([
        "",
        "Документ прикреплён к письму в формате JPG.",
        "С уважением, образовательный портал «Талбан» (https://talban.ru/)",
    ])

    filename = f"{kind}_{application.public_number}.jpg"
    message = EmailMessage(
        subject=subject,
        body="\n".join(lines),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[application.applicant_email],
    )
    message.attach(filename, jpg_bytes, "image/jpeg")
    message.send(fail_silently=False)

    application.award_sent_at = timezone.now()
    application.save(update_fields=["award_sent_at"])
