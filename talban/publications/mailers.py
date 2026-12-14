"""Branded HTML+TXT email messages for paid article publications (matching contests/mailers.py)."""
from __future__ import annotations

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.templatetags.static import static

from core.models import SiteSettings

from .models import ArticleSubmission, PublicationCertificate


def _base_context() -> dict[str, str]:
    site_settings = SiteSettings.load()
    site_url = settings.SITE_URL.rstrip("/")
    return {
        "brand_name": site_settings.site_name,
        "brand_tagline": site_settings.tagline("ru"),
        "site_url": site_url,
        "logo_url": f"{site_url}{static('img/favicon.svg')}",
    }


def send_magic_link_email(
    submission: ArticleSubmission,
    magic_url: str,
    *,
    payment_confirmed: bool = False,
) -> bool:
    if not settings.EMAIL_ENABLED or not submission.author_email:
        return False
    context = {
        **_base_context(),
        "submission": submission,
        "magic_url": magic_url,
        "payment_confirmed": payment_confirmed,
    }
    subject = (
        f"Оплата подтверждена — доступ к публикации {submission.public_number} — Талбан"
        if payment_confirmed
        else f"Доступ к публикации {submission.public_number} — Талбан"
    )
    text = render_to_string("publications/emails/magic_link.txt", context)
    html = render_to_string("publications/emails/magic_link.html", context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [submission.author_email])
    message.attach_alternative(html, "text/html")
    return bool(message.send(fail_silently=False))


def send_draft_ready_email(submission: ArticleSubmission) -> bool:
    if not settings.EMAIL_ENABLED or not submission.author_email:
        return False
    context = {
        **_base_context(),
        "submission": submission,
    }
    subject = f"Статья готова к предпросмотру — {submission.public_number} — Талбан"
    text = render_to_string("publications/emails/draft_ready.txt", context)
    html = render_to_string("publications/emails/draft_ready.html", context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [submission.author_email])
    message.attach_alternative(html, "text/html")
    return bool(message.send(fail_silently=False))


def send_published_email(
    submission: ArticleSubmission,
    certificate: PublicationCertificate,
    jpg_bytes: bytes,
) -> bool:
    if not settings.EMAIL_ENABLED or not submission.author_email:
        return False
    context = {
        **_base_context(),
        "submission": submission,
        "certificate": certificate,
    }
    subject = f"Статья опубликована — сертификат {certificate.registration_number} — Талбан"
    text = render_to_string("publications/emails/published.txt", context)
    html = render_to_string("publications/emails/published.html", context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [submission.author_email])
    message.attach_alternative(html, "text/html")
    message.attach(f"certificate_{certificate.registration_number}.jpg", jpg_bytes, "image/jpeg")
    return bool(message.send(fail_silently=False))


def send_submission_receipt_email(submission: ArticleSubmission) -> bool:
    if not settings.EMAIL_ENABLED or not submission.author_email or not submission.moy_nalog_receipt_url:
        return False
    context = {
        **_base_context(),
        "submission": submission,
        "receipt_url": submission.moy_nalog_receipt_url,
    }
    subject = f"Чек по публикации {submission.public_number} — Талбан"
    text = render_to_string("publications/emails/receipt.txt", context)
    html = render_to_string("publications/emails/receipt.html", context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [submission.author_email])
    message.attach_alternative(html, "text/html")
    return bool(message.send(fail_silently=False))
