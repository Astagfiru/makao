"""Background single-item processor for paid article submissions."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .deepseek import DeepSeekTransientError, local_fallback_format, structure_and_moderate
from .extractors import ExtractionError, extract_document
from .models import ArticleSubmission
from .moderation import run_algorithmic_moderation

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 4


def _notify_author_ready(submission: ArticleSubmission) -> None:
    if not settings.EMAIL_ENABLED or not submission.author_email:
        return
    try:
        send_mail(
            subject=f"Черновик статьи готов к проверке — {submission.public_number}",
            message=(
                f"Здравствуйте, {submission.author_full_name}!\n\n"
                f"Ваш материал по заявке {submission.public_number} обработан и готов к предпросмотру.\n"
                f"Откройте ваш личный кабинет по сохранённой ссылке (Magic Link) на {settings.SITE_URL}, "
                f"проверьте оформление и нажмите «Опубликовать на сайте».\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[submission.author_email],
            fail_silently=True,
        )
    except Exception:
        logger.warning("Could not send ready notification for %s", submission.public_number)


def _notify_admin_manual_review(submission: ArticleSubmission) -> None:
    if not settings.EMAIL_ENABLED or not settings.ADMIN_EMAIL:
        return
    try:
        send_mail(
            subject=f"Требуется модерация платной статьи — {submission.public_number}",
            message=(
                f"Заявка {submission.public_number} от {submission.author_full_name} отправлена на ручную модерацию.\n"
                f"Причина: {submission.moderation_summary or 'требуется проверка редактора'}.\n"
                f"Админка: {settings.SITE_URL}/admin/publications/articlesubmission/{submission.pk}/change/\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[settings.ADMIN_EMAIL],
            fail_silently=True,
        )
    except Exception:
        logger.warning("Could not notify admin for %s", submission.public_number)


def process_one_submission(submission_id: int | None = None) -> bool:
    """Claim and process at most one queued paid submission."""
    now = timezone.now()
    with transaction.atomic():
        qs = ArticleSubmission.objects.select_for_update().select_related("rubric").filter(
            payment_status=ArticleSubmission.PAYMENT_PAID,
            status=ArticleSubmission.STATUS_QUEUED,
        )
        if submission_id is not None:
            qs = qs.filter(pk=submission_id)
        else:
            qs = qs.filter(processing_retry_at__isnull=True) | qs.filter(processing_retry_at__lte=now)
            qs = qs.order_by("created_at")
        submission = qs.first()
        if submission is None:
            return False

        submission.status = ArticleSubmission.STATUS_PROCESSING
        submission.processing_started_at = now
        submission.processing_attempts += 1
        submission.processing_error = ""
        submission.save(
            update_fields=["status", "processing_started_at", "processing_attempts", "processing_error"]
        )
        attempt = submission.processing_attempts
        ai_calls_used = submission.ai_calls_count
        rubric_name = submission.rubric.name

    try:
        if submission.source_file:
            extracted = extract_document(submission.source_file.path)
            raw_text = extracted.text
            title_hint = submission.draft_title.strip() or extracted.title_guess
            images = extracted.images
        else:
            raw_text = submission.draft_html or ""
            title_hint = submission.draft_title.strip()
            images = submission.extracted_images or []
        placeholders = [img["placeholder"] for img in images if isinstance(img, dict) and "placeholder" in img]

        alg_result = run_algorithmic_moderation(title_hint, raw_text)
        if alg_result.status == "reject":
            with transaction.atomic():
                saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
                saved.status = ArticleSubmission.STATUS_REJECTED_AUTO
                saved.moderation_status = ArticleSubmission.MODERATION_REJECT
                saved.moderation_flags = alg_result.flags
                saved.moderation_summary = alg_result.reason
                saved.extracted_images = images
                saved.save(
                    update_fields=[
                        "status",
                        "moderation_status",
                        "moderation_flags",
                        "moderation_summary",
                        "extracted_images",
                    ]
                )
            return True

        if ai_calls_used < settings.PUBLICATION_MAX_AI_CALLS:
            ds_result = structure_and_moderate(
                raw_text=raw_text,
                title_hint=title_hint,
                rubric_name=rubric_name,
                placeholders=placeholders,
                images=images,
            )
            used_ai_call = 1 if settings.DEEPSEEK_ENABLED else 0
        else:
            ds_result = local_fallback_format(
                raw_text=raw_text,
                title_hint=title_hint,
                placeholders=placeholders,
                images=images,
                moderation_status="review",
                moderation_reason="Превышен лимит ИИ-проверок; заявка передана редактору.",
            )
            used_ai_call = 0

    except ExtractionError as exc:
        with transaction.atomic():
            saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
            saved.status = ArticleSubmission.STATUS_REJECTED_AUTO
            saved.processing_error = str(exc)
            saved.moderation_summary = str(exc)
            saved.save(update_fields=["status", "processing_error", "moderation_summary"])
        return True

    except DeepSeekTransientError as exc:
        with transaction.atomic():
            saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
            if attempt >= MAX_ATTEMPTS:
                # Graceful fallback so paid author is never stuck forever
                fallback = local_fallback_format(
                    raw_text=raw_text,
                    title_hint=title_hint,
                    placeholders=placeholders,
                    images=images,
                    moderation_status="review",
                    moderation_reason="Сервис ИИ временно недоступен; материал передан на проверку редактору.",
                )
                saved.draft_title = fallback.title
                saved.draft_lead = fallback.lead
                saved.draft_html = fallback.html
                saved.extracted_images = images
                saved.status = ArticleSubmission.STATUS_MANUAL_REVIEW
                saved.moderation_status = ArticleSubmission.MODERATION_REVIEW
                saved.moderation_summary = fallback.moderation_reason
                saved.processing_retry_at = None
                saved.save(
                    update_fields=[
                        "draft_title",
                        "draft_lead",
                        "draft_html",
                        "extracted_images",
                        "status",
                        "moderation_status",
                        "moderation_summary",
                        "processing_retry_at",
                    ]
                )
                _notify_admin_manual_review(saved)
            else:
                saved.status = ArticleSubmission.STATUS_QUEUED
                saved.processing_retry_at = timezone.now() + timedelta(minutes=min(15, 2**attempt))
                saved.processing_error = str(exc)[:400]
                saved.save(update_fields=["status", "processing_retry_at", "processing_error"])
        return False

    except Exception:
        logger.exception("Unexpected error processing submission %s", submission.public_number)
        with transaction.atomic():
            saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
            saved.status = ArticleSubmission.STATUS_MANUAL_REVIEW
            saved.moderation_status = ArticleSubmission.MODERATION_REVIEW
            saved.moderation_summary = "Произошла техническая ошибка при разборе файла; заявка передана редактору."
            saved.save(update_fields=["status", "moderation_status", "moderation_summary"])
        return False

    with transaction.atomic():
        saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
        saved.draft_title = ds_result.title
        saved.draft_lead = ds_result.lead
        saved.draft_html = ds_result.html
        saved.extracted_images = images
        saved.ai_tokens_used += ds_result.tokens_used
        saved.ai_calls_count += used_ai_call
        saved.processing_retry_at = None
        saved.processing_error = ""

        if ds_result.moderation_status == "reject":
            saved.status = ArticleSubmission.STATUS_REJECTED_AUTO
            saved.moderation_status = ArticleSubmission.MODERATION_REJECT
            saved.moderation_summary = ds_result.moderation_reason or "Материал не прошёл автоматическую модерацию."
        elif ds_result.moderation_status == "review":
            saved.status = ArticleSubmission.STATUS_MANUAL_REVIEW
            saved.moderation_status = ArticleSubmission.MODERATION_REVIEW
            saved.moderation_summary = ds_result.moderation_reason or "Материал направлен на проверку редактору."
        else:
            saved.status = ArticleSubmission.STATUS_NEEDS_EDIT
            saved.moderation_status = ArticleSubmission.MODERATION_OK
            saved.moderation_summary = ""

        saved.save(
            update_fields=[
                "draft_title",
                "draft_lead",
                "draft_html",
                "extracted_images",
                "ai_tokens_used",
                "ai_calls_count",
                "processing_retry_at",
                "processing_error",
                "status",
                "moderation_status",
                "moderation_summary",
            ]
        )

    if saved.status == ArticleSubmission.STATUS_NEEDS_EDIT:
        _notify_author_ready(saved)
    elif saved.status == ArticleSubmission.STATUS_MANUAL_REVIEW:
        _notify_admin_manual_review(saved)
    return True
