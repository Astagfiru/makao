"""Publishing an approved ArticleSubmission to Article + JPEG certificate + email."""
from __future__ import annotations

import logging
import secrets
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.mail import EmailMessage
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from articles.models import Article
from core.html import clean_html
from core.models import SiteSettings

from .certificates import CertificateData, render_publication_certificate_jpg
from .mailers import send_published_email
from .models import ArticleSubmission, PublicationCertificate

logger = logging.getLogger(__name__)


def _generate_registration_number() -> str:
    year = timezone.localdate().year
    for _ in range(16):
        num = secrets.randbelow(900_000) + 100_000
        candidate = f"TLB-{year}-{num}"
        if not PublicationCertificate.objects.filter(registration_number=candidate).exists():
            return candidate
    return f"TLB-{year}-{secrets.token_hex(4).upper()}"


def _send_published_email(
    submission: ArticleSubmission,
    certificate: PublicationCertificate,
    jpg_bytes: bytes,
) -> None:
    if not settings.EMAIL_ENABLED or not submission.author_email:
        return
    subject = f"Статья опубликована на «Талбан» — сертификат {certificate.registration_number}"
    lines = [
        f"Здравствуйте, {submission.author_full_name}!",
        "",
        f"Ваш материал «{submission.draft_title}» успешно опубликован на образовательном портале «Талбан».",
        f"Ссылка на публикацию: {certificate.article_url}",
        f"Регистрационный номер сертификата: {certificate.registration_number}",
        "",
        "Именной сертификат о публикации прикреплён к этому письму в формате JPG.",
        "С уважением, редакция портала «Талбан» (https://talban.ru/)",
    ]
    message = EmailMessage(
        subject=subject,
        body="\n".join(lines),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[submission.author_email],
    )
    message.attach(f"certificate_{certificate.registration_number}.jpg", jpg_bytes, "image/jpeg")
    message.send(fail_silently=False)


def _get_readers_rubric():
    from articles.models import Rubric

    rubric, _ = Rubric.objects.get_or_create(
        slug="stati-nashih-chitatelej",
        defaults={
            "name": "Статьи наших читателей",
            "description_ru": "Авторские материалы, методические разработки и статьи читателей портала «Талбан».",
            "description_sah": "«Талбан» портал ааҕааччыларын ааптарскай матырыйааллара уонна ыстатыйалара.",
            "show_in_menu": True,
            "order": 90,
        },
    )
    return rubric


def publish_submission(submission_id: int, *, force_by_staff: bool = False) -> Article:
    """Create Article(is_paid_priority=True) and PublicationCertificate (JPG) atomically."""
    jpg_bytes: bytes = b""
    with transaction.atomic():
        submission = ArticleSubmission.objects.select_for_update().select_related("rubric", "article").get(
            pk=submission_id
        )
        if submission.payment_status != ArticleSubmission.PAYMENT_PAID:
            raise RuntimeError("Нельзя опубликовать неоплаченную заявку.")
        if submission.article is not None and submission.status == ArticleSubmission.STATUS_PUBLISHED:
            return submission.article
        if not force_by_staff and submission.status not in {
            ArticleSubmission.STATUS_NEEDS_EDIT,
            ArticleSubmission.STATUS_MANUAL_REVIEW,
        }:
            raise RuntimeError("Заявка ещё не готова к публикации.")

        title = (submission.draft_title or "").strip()
        body_html = clean_html(submission.draft_html)
        if not title or not body_html:
            raise RuntimeError("Заполните заголовок и текст статьи перед публикацией.")

        now = timezone.now()
        article = Article(
            title=title[:300],
            author_name=submission.author_signature[:150],
            lead=(submission.draft_lead or "").strip()[:400],
            body=body_html,
            published_at=now,
            is_published=True,
            is_paid_priority=True,
        )
        # Prefer explicitly uploaded cover_image; fallback to first extracted DOCX image
        if submission.cover_image:
            with submission.cover_image.open("rb") as img_fp:
                article.cover.save(Path(submission.cover_image.name).name, ContentFile(img_fp.read()), save=False)
            article.cover_alt = title[:200]
        else:
            images = submission.extracted_images or []
            if images and isinstance(images[0], dict):
                rel_path = str(images[0].get("path") or "").lstrip("/")
                if rel_path:
                    full_path = Path(settings.MEDIA_ROOT) / rel_path
                    if full_path.is_file():
                        with full_path.open("rb") as img_fp:
                            article.cover.save(full_path.name, ContentFile(img_fp.read()), save=False)
                        article.cover_alt = title[:200]

        article.save()
        readers_rubric = _get_readers_rubric()
        if submission.rubric is None:
            submission.rubric = readers_rubric
            submission.save(update_fields=["rubric"])
        if submission.rubric:
            article.rubrics.add(submission.rubric)
        article.rubrics.add(readers_rubric)

        article_url = f"{settings.SITE_URL.rstrip('/')}{article.get_absolute_url()}"
        reg_number = _generate_registration_number()
        verify_url = f"{settings.SITE_URL.rstrip('/')}{reverse('publications:verify_certificate', args=[reg_number])}"
        details = ", ".join(
            p.strip() for p in (submission.author_position, submission.author_institution) if p and p.strip()
        )
        op = SiteSettings.load().operator_info()
        op_parts = [op.get("name") or "ИП Кузьмина А.А."]
        if op.get("inn"):
            op_parts.append(f"ИНН {op['inn']}")
        if op.get("ogrnip"):
            op_parts.append(f"ОГРНИП {op['ogrnip']}")
        op_parts.append("talban.ru")
        cert_data = CertificateData(
            registration_number=reg_number,
            author_name=submission.author_full_name.strip(),
            author_details=details,
            article_title=article.title,
            rubric_name=submission.rubric.name,
            published_date=timezone.localdate(now).strftime("%d.%m.%Y"),
            article_url=article_url,
            verify_url=verify_url,
            location_year=f"г. Якутск, {timezone.localdate(now).year} г.",
            operator_footer="  •  ".join(op_parts),
        )
        jpg_bytes = render_publication_certificate_jpg(cert_data)
        certificate = PublicationCertificate(
            submission=submission,
            article=article,
            registration_number=reg_number,
            issued_at=now,
            article_url=article_url,
        )
        certificate.certificate_file.save(f"{reg_number}.jpg", ContentFile(jpg_bytes), save=True)

        submission.article = article
        submission.status = ArticleSubmission.STATUS_PUBLISHED
        submission.published_at = now
        submission.save(update_fields=["article", "status", "published_at"])

    try:
        send_published_email(submission, certificate, jpg_bytes)
    except Exception:
        logger.exception("Failed to send publication email for %s", submission.public_number)

    logger.info("Published submission %s as article %s (%s)", submission.public_number, article.pk, reg_number)
    return article
