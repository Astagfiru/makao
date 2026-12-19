"""Course completion JPEG certificate generation on the official Talban blank."""
from __future__ import annotations

import io
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image, ImageDraw

from core.models import SiteSettings
from publications.certificates import (
    INK_BODY,
    INK_LINK,
    INK_MUTED,
    INK_PRIMARY,
    NBSP,
    _apply_ru_nbsp,
    _apply_soft_text_backdrop,
    _draw_box_runs,
    _draw_verification_qr,
    _open_base_canvas,
)

from .mailers import send_course_certificate_email
from .models import CourseCertificate, CourseEnrollment


def render_course_certificate_jpg(certificate: CourseCertificate) -> bytes:
    enrollment = certificate.enrollment
    course = enrollment.course
    site = SiteSettings.load()
    op = site.operator_info()

    image = _open_base_canvas()
    image = _apply_soft_text_backdrop(image)
    draw = ImageDraw.Draw(image)

    mx = 160
    cw = 1800 - mx * 2

    # 1. Header
    _draw_box_runs(
        draw,
        (mx, 836, cw, 110),
        [("СЕРТИФИКАТ", True)],
        start_px=76,
        min_px=52,
        max_lines=1,
        color=INK_PRIMARY,
    )
    _draw_box_runs(
        draw,
        (mx, 944, cw, 58),
        [("ОБ УСПЕШНОМ ПРОХОЖДЕНИИ АВТОРСКОГО КУРСА", True)],
        start_px=31,
        min_px=20,
        max_lines=1,
        color=INK_MUTED,
    )

    # 2. Registration number & issue date
    issued_str = timezone.localtime(certificate.issued_at).strftime("%d.%m.%Y")
    reg_group = f"Регистрационный{NBSP}№{NBSP}{certificate.registration_number.strip()}"
    date_group = f"Дата{NBSP}выдачи:{NBSP}{issued_str}{NBSP}г."
    _draw_box_runs(
        draw,
        (mx, 1020, cw, 56),
        [(reg_group, True), ("   •   ", False), (date_group, False)],
        start_px=29,
        min_px=20,
        max_lines=1,
        color=INK_BODY,
    )

    # 3. Student block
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
        [(_apply_ru_nbsp(enrollment.student_full_name), True)],
        start_px=52,
        min_px=32,
        max_lines=2,
        color=INK_PRIMARY,
    )
    details = ", ".join(p for p in (enrollment.student_position.strip(), enrollment.student_institution.strip()) if p)
    if details:
        _draw_box_runs(
            draw,
            (mx + 30, 1256, cw - 60, 96),
            [(_apply_ru_nbsp(details), False)],
            start_px=31,
            min_px=20,
            max_lines=2,
            color=INK_BODY,
        )

    # 4. Course completion statement
    lessons_count = course.lessons.count()
    _draw_box_runs(
        draw,
        (mx + 20, 1368, cw - 40, 82),
        [
            (
                _apply_ru_nbsp(
                    f"успешно завершил(а) авторский онлайн-курс ({lessons_count} видеоуроков и практическое задание) на портале «Талбан»:"
                ),
                False,
            )
        ],
        start_px=27,
        min_px=20,
        max_lines=2,
        color=INK_MUTED,
    )
    cert_course_title = course.certificate_title("ru")
    _draw_box_runs(
        draw,
        (mx + 20, 1460, cw - 40, 210),
        [(f"«{_apply_ru_nbsp(cert_course_title)}»", True)],
        start_px=42,
        min_px=24,
        max_lines=4,
        color=INK_PRIMARY,
    )

    # 5. Author & Verification URL
    _draw_box_runs(
        draw,
        (mx + 20, 1686, cw - 40, 66),
        [(f"Автор{NBSP}курса:", True), (_apply_ru_nbsp(course.author_name_ru), False)],
        start_px=29,
        min_px=20,
        max_lines=2,
        color=INK_BODY,
    )
    verify_url = certificate.get_verify_url()
    _draw_box_runs(
        draw,
        (mx + 20, 1764, cw - 40, 90),
        [(f"Проверка{NBSP}подлинности{NBSP}сертификата:", False)],
        start_px=24,
        min_px=18,
        max_lines=1,
        color=INK_MUTED,
        valign="top",
    )
    _draw_box_runs(
        draw,
        (mx + 20, 1802, cw - 40, 64),
        [(verify_url, True)],
        start_px=26,
        min_px=16,
        max_lines=1,
        color=INK_LINK,
        valign="top",
    )

    # 6. Official footer aligned with base blank stamp & signature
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
    year_str = timezone.localtime(certificate.issued_at).strftime("%Y")
    _draw_box_runs(
        draw,
        (mx, 2328, cw, 52),
        [(f"г.{NBSP}Якутск, {year_str}{NBSP}г.", False)],
        start_px=30,
        min_px=22,
        max_lines=1,
        color=INK_PRIMARY,
    )
    op_parts = [op.get("name", ""), f"ИНН {op['inn']}" if op.get("inn") else "", f"ОГРНИП {op['ogrnip']}" if op.get("ogrnip") else "", "talban.ru"]
    op_line = f"  •  ".join(p for p in op_parts if p)
    _draw_box_runs(
        draw,
        (220, 2394, 1180, 40),
        [(op_line, False)],
        start_px=19,
        min_px=14,
        max_lines=1,
        color=INK_MUTED,
    )

    _draw_verification_qr(image, verify_url)

    output = io.BytesIO()
    image.save(output, format="JPEG", quality=92, optimize=True, progressive=True)
    return output.getvalue()


def issue_course_certificate(enrollment: CourseEnrollment, send_email: bool = True) -> CourseCertificate:
    cert, _ = CourseCertificate.objects.get_or_create(enrollment=enrollment)
    if not cert.certificate_file:
        jpg_bytes = render_course_certificate_jpg(cert)
        cert.certificate_file.save(f"{cert.registration_number}.jpg", ContentFile(jpg_bytes), save=True)
    if enrollment.status != CourseEnrollment.STATUS_COMPLETED:
        enrollment.status = CourseEnrollment.STATUS_COMPLETED
        enrollment.save(update_fields=["status"])
    if send_email and not cert.email_sent_at:
        if send_course_certificate_email(cert):
            cert.email_sent_at = timezone.now()
            cert.save(update_fields=["email_sent_at"])
    return cert
