"""Branded email messages for contest applicants."""
from __future__ import annotations

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.templatetags.static import static
from django.template.loader import render_to_string

from core.models import SiteSettings

from .models import ContestApplication


def send_application_confirmation(application: ContestApplication, *, payment_confirmed: bool = False) -> bool:
    if not settings.EMAIL_ENABLED or not application.applicant_email:
        return False
    site_settings = SiteSettings.load()
    context = {
        "application": application,
        "contest_title": application.contest.title("ru"),
        "nomination_title": application.nomination.name("ru") if application.nomination else "Не указана",
        "applicant_type": application.get_applicant_type_display(),
        "payment_confirmed": payment_confirmed,
        "brand_name": site_settings.site_name,
        "brand_tagline": site_settings.tagline("ru"),
        "site_url": settings.SITE_URL.rstrip("/"),
        "logo_url": f"{settings.SITE_URL.rstrip('/')}{static('img/favicon.svg')}",
    }
    if payment_confirmed:
        status_text = "Оплата получена"
    elif application.fee_amount > 0:
        status_text = "Заявка принята; оплата ожидает подтверждения"
    else:
        status_text = "Заявка принята"
    context["payment_status_text"] = status_text
    subject = f"Заявка {application.public_number} принята — Талбан"
    text = render_to_string("contests/emails/application_confirmation.txt", context)
    html = render_to_string("contests/emails/application_confirmation.html", context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [application.applicant_email])
    message.attach_alternative(html, "text/html")
    return bool(message.send(fail_silently=False))


def send_receipt_email(application: ContestApplication) -> bool:
    if not settings.EMAIL_ENABLED or not application.applicant_email or not application.moy_nalog_receipt_url:
        return False
    site_settings = SiteSettings.load()
    context = {
        "application": application,
        "receipt_url": application.moy_nalog_receipt_url,
        "brand_name": site_settings.site_name,
        "brand_tagline": site_settings.tagline("ru"),
        "site_url": settings.SITE_URL.rstrip("/"),
        "logo_url": f"{settings.SITE_URL.rstrip('/')}{static('img/favicon.svg')}",
    }
    subject = f"Чек по заявке {application.public_number} — Талбан"
    text = render_to_string("contests/emails/receipt.txt", context)
    html = render_to_string("contests/emails/receipt.html", context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [application.applicant_email])
    message.attach_alternative(html, "text/html")
    return bool(message.send(fail_silently=False))
