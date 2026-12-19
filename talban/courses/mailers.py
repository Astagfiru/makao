"""Branded HTML+TXT email messages for paid courses (matching publications/mailers.py)."""
from __future__ import annotations

import logging
import uuid

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse

from core.models import SiteSettings

logger = logging.getLogger(__name__)


def _base_context() -> dict[str, str]:
    site_settings = SiteSettings.load()
    site_url = settings.SITE_URL.rstrip("/")
    return {
        "brand_name": site_settings.site_name,
        "brand_tagline": site_settings.tagline("ru"),
        "site_url": site_url,
        "logo_url": f"{site_url}{static('img/favicon.svg')}",
    }


def send_course_access_email(enrollment, raw_token: str) -> bool:
    if not settings.EMAIL_ENABLED or not enrollment.student_email:
        return False
    base = settings.SITE_URL.rstrip("/")
    context = {
        **_base_context(),
        "enrollment": enrollment,
        "entry_url": f"{base}{reverse('courses:token_entry', kwargs={'token': raw_token})}",
        "lk_login_url": f"{base}{reverse('courses:lk_login')}",
    }
    subject = f"Доступ к курсу «{enrollment.course.title_ru}» ({enrollment.public_number}) — Талбан"
    text = render_to_string("courses/emails/access.txt", context)
    html = render_to_string("courses/emails/access.html", context)
    message = EmailMultiAlternatives(
        subject,
        text,
        settings.DEFAULT_FROM_EMAIL,
        [enrollment.student_email],
        headers={"X-Entity-Ref-ID": uuid.uuid4().hex},
    )
    message.attach_alternative(html, "text/html")
    try:
        return bool(message.send(fail_silently=False))
    except Exception:
        logger.exception("Course access email failed to %s", enrollment.student_email)
        return False


def send_course_recovery_email(to_email: str, items: list[tuple[str, str]]) -> bool:
    if not settings.EMAIL_ENABLED or not to_email or not items:
        return False
    context = {
        **_base_context(),
        "items": items,
    }
    subject = "Вход в личный кабинет курсов — Талбан"
    text = render_to_string("courses/emails/recovery.txt", context)
    html = render_to_string("courses/emails/recovery.html", context)
    message = EmailMultiAlternatives(
        subject,
        text,
        settings.DEFAULT_FROM_EMAIL,
        [to_email],
        headers={"X-Entity-Ref-ID": uuid.uuid4().hex},
    )
    message.attach_alternative(html, "text/html")
    try:
        return bool(message.send(fail_silently=False))
    except Exception:
        logger.exception("Course recovery email failed to %s", to_email)
        return False


def send_course_certificate_email(certificate) -> bool:
    enrollment = certificate.enrollment
    if not settings.EMAIL_ENABLED or not enrollment.student_email:
        return False
    verify_url = certificate.get_verify_url()
    context = {
        **_base_context(),
        "enrollment": enrollment,
        "certificate": certificate,
        "verify_url": verify_url,
    }
    subject = f"Сертификат об окончании курса {certificate.registration_number} — Талбан"
    text = render_to_string("courses/emails/certificate.txt", context)
    html = render_to_string("courses/emails/certificate.html", context)
    message = EmailMultiAlternatives(
        subject,
        text,
        settings.DEFAULT_FROM_EMAIL,
        [enrollment.student_email],
        headers={"X-Entity-Ref-ID": uuid.uuid4().hex},
    )
    message.attach_alternative(html, "text/html")
    if certificate.certificate_file:
        try:
            with certificate.certificate_file.open("rb") as fh:
                message.attach(f"certificate_{certificate.registration_number}.jpg", fh.read(), "image/jpeg")
        except Exception:
            logger.exception("Could not attach certificate %s", certificate.registration_number)
    try:
        return bool(message.send(fail_silently=False))
    except Exception:
        logger.exception("Course certificate email failed to %s", enrollment.student_email)
        return False


def send_enrollment_receipt_email(enrollment) -> bool:
    if not settings.EMAIL_ENABLED or not enrollment.student_email:
        return False
    context = {
        **_base_context(),
        "enrollment": enrollment,
        "receipt_url": enrollment.moy_nalog_receipt_url or "",
    }
    subject = f"Электронный чек по заказу {enrollment.public_number} — Талбан"
    text = render_to_string("courses/emails/receipt.txt", context)
    html = render_to_string("courses/emails/receipt.html", context)
    message = EmailMultiAlternatives(
        subject,
        text,
        settings.DEFAULT_FROM_EMAIL,
        [enrollment.student_email],
        headers={"X-Entity-Ref-ID": uuid.uuid4().hex},
    )
    message.attach_alternative(html, "text/html")
    try:
        return bool(message.send(fail_silently=False))
    except Exception:
        logger.exception("Course receipt email failed to %s", enrollment.student_email)
        return False
