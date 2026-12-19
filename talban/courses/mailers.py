"""Transactional emails for paid courses (access links, recovery, certificates, receipts)."""
from __future__ import annotations

import logging
from email.mime.image import MIMEImage

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.utils.html import escape

from core.models import SiteSettings

logger = logging.getLogger(__name__)


def _send_email(
    *,
    subject: str,
    to_email: str,
    text_body: str,
    html_body: str,
    attachment_bytes: bytes | None = None,
    attachment_name: str = "",
) -> bool:
    if not settings.EMAIL_ENABLED or not to_email:
        return False
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to_email],
    )
    msg.attach_alternative(html_body, "text/html")
    if attachment_bytes and attachment_name:
        part = MIMEImage(attachment_bytes, _subtype="jpeg")
        part.add_header("Content-Disposition", "attachment", filename=attachment_name)
        msg.attach(part)
    try:
        msg.send(fail_silently=False)
        return True
    except Exception:
        logger.exception("Course email failed to %s (%s)", to_email, subject)
        return False


def send_course_access_email(enrollment, raw_token: str) -> bool:
    base = settings.SITE_URL.rstrip("/")
    entry_url = f"{base}{reverse('courses:token_entry', kwargs={'token': raw_token})}"
    lk_login_url = f"{base}{reverse('courses:lk_login')}"
    site = SiteSettings.load()
    course_title = enrollment.course.title_ru

    subject = f"Доступ к курсу «{course_title}» ({enrollment.public_number}) — {site.site_name}"
    text_body = (
        f"Здравствуйте, {enrollment.student_full_name}!\n\n"
        f"Оплата заказа {enrollment.public_number} подтверждена. Доступ к курсу «{course_title}» открыт.\n\n"
        f"Перейти в личный кабинет курса:\n{entry_url}\n\n"
        f"Сохраните это письмо. Если откроете сайт с другого устройства, запросите повторную ссылку на странице:\n{lk_login_url}\n\n"
        f"С уважением,\n{site.site_name} ({base})\n"
    )
    html_body = (
        f"<p>Здравствуйте, <strong>{escape(enrollment.student_full_name)}</strong>!</p>"
        f"<p>Оплата заказа <strong>{escape(enrollment.public_number)}</strong> подтверждена. "
        f"Доступ к курсу «{escape(course_title)}» открыт.</p>"
        f'<p><a href="{escape(entry_url)}">Открыть личный кабинет курса →</a></p>'
        f"<p>Сохраните это письмо. Восстановить вход с другого устройства можно на странице "
        f'<a href="{escape(lk_login_url)}">{escape(lk_login_url)}</a>.</p>'
        f"<p>С уважением,<br>{escape(site.site_name)}</p>"
    )
    return _send_email(subject=subject, to_email=enrollment.student_email, text_body=text_body, html_body=html_body)


def send_course_recovery_email(to_email: str, items: list[tuple[str, str]]) -> bool:
    """items: list of (course_title, entry_url)."""
    if not items:
        return False
    base = settings.SITE_URL.rstrip("/")
    site = SiteSettings.load()
    subject = f"Вход в личный кабинет курсов — {site.site_name}"
    lines = ["Здравствуйте!", "", "Ваши ссылки для входа в личный кабинет оплаченных курсов:"]
    html_items = []
    for title, url in items:
        lines.append(f"- {title}: {url}")
        html_items.append(f'<li><strong>{escape(title)}</strong>: <a href="{escape(url)}">Войти в кабинет →</a></li>')
    lines.extend(["", f"С уважением, {site.site_name} ({base})"])
    text_body = "\n".join(lines)
    html_body = (
        "<p>Здравствуйте!</p>"
        "<p>Ваши ссылки для входа в личный кабинет оплаченных курсов:</p>"
        f"<ul>{''.join(html_items)}</ul>"
        f"<p>С уважением,<br>{escape(site.site_name)}</p>"
    )
    return _send_email(subject=subject, to_email=to_email, text_body=text_body, html_body=html_body)


def send_course_certificate_email(certificate) -> bool:
    enrollment = certificate.enrollment
    base = settings.SITE_URL.rstrip("/")
    verify_url = certificate.get_verify_url()
    site = SiteSettings.load()
    cert_bytes = None
    if certificate.certificate_file:
        try:
            with certificate.certificate_file.open("rb") as fh:
                cert_bytes = fh.read()
        except Exception:
            cert_bytes = None

    subject = f"Сертификат об окончании курса {certificate.registration_number} — {site.site_name}"
    text_body = (
        f"Здравствуйте, {enrollment.student_full_name}!\n\n"
        f"Поздравляем с завершением курса «{enrollment.course.title_ru}».\n"
        f"Регистрационный номер сертификата: {certificate.registration_number}\n"
        f"Страница проверки подлинности: {verify_url}\n\n"
        f"Сертификат прикреплён к этому письму.\n\n"
        f"С уважением,\n{site.site_name} ({base})\n"
    )
    html_body = (
        f"<p>Здравствуйте, <strong>{escape(enrollment.student_full_name)}</strong>!</p>"
        f"<p>Поздравляем с завершением курса «{escape(enrollment.course.title_ru)}».</p>"
        f"<p>Регистрационный номер сертификата: <strong>{escape(certificate.registration_number)}</strong><br>"
        f'Проверка подлинности: <a href="{escape(verify_url)}">{escape(verify_url)}</a></p>'
        f"<p>Изображение сертификата прикреплено к этому письму.</p>"
        f"<p>С уважением,<br>{escape(site.site_name)}</p>"
    )
    return _send_email(
        subject=subject,
        to_email=enrollment.student_email,
        text_body=text_body,
        html_body=html_body,
        attachment_bytes=cert_bytes,
        attachment_name=f"{certificate.registration_number}.jpg",
    )


def send_enrollment_receipt_email(enrollment) -> bool:
    base = settings.SITE_URL.rstrip("/")
    site = SiteSettings.load()
    subject = f"Электронный чек по заказу {enrollment.public_number} — {site.site_name}"
    receipt_line = enrollment.moy_nalog_receipt_url or ""
    text_body = (
        f"Здравствуйте, {enrollment.student_full_name}!\n\n"
        f"Сформирован электронный чек по оплате курса «{enrollment.course.title_ru}» ({enrollment.fee_amount} руб.).\n"
        + (f"Ссылка на чек: {receipt_line}\n\n" if receipt_line else "\n")
        + f"С уважением,\n{site.site_name} ({base})\n"
    )
    html_body = (
        f"<p>Здравствуйте, <strong>{escape(enrollment.student_full_name)}</strong>!</p>"
        f"<p>Сформирован электронный чек по оплате курса «{escape(enrollment.course.title_ru)}» "
        f"({enrollment.fee_amount} руб.).</p>"
        + (f'<p><a href="{escape(receipt_line)}">Открыть электронный чек →</a></p>' if receipt_line else "")
        + f"<p>С уважением,<br>{escape(site.site_name)}</p>"
    )
    return _send_email(subject=subject, to_email=enrollment.student_email, text_body=text_body, html_body=html_body)
