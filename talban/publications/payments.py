"""YooKassa payment lifecycle for paid article publications."""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.yookassa import YooKassaClient, YooKassaError, extract_confirmation_url

from .models import ArticleSubmission

logger = logging.getLogger(__name__)


def _payment_paid_at(payment: dict):
    raw = payment.get("captured_at") or payment.get("created_at")
    parsed = parse_datetime(raw) if isinstance(raw, str) else None
    if parsed is None:
        return timezone.now()
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed)
    return parsed


def create_or_reuse_submission_payment(submission_id: int) -> tuple[ArticleSubmission, str]:
    """Create or reuse one pending YooKassa redirect payment for an ArticleSubmission."""
    with transaction.atomic():
        submission = ArticleSubmission.objects.select_for_update().get(pk=submission_id)
        if submission.payment_status != ArticleSubmission.PAYMENT_PENDING or submission.fee_amount <= 0:
            raise YooKassaError("Заявка не ожидает оплаты.")

        client = YooKassaClient(user_agent="TalbanPublication/1.0")
        if submission.yookassa_payment_id:
            current = client.get_payment(submission.yookassa_payment_id)
            submission.yookassa_payment_status = str(current.get("status", ""))[:32]
            if current.get("status") == "pending":
                confirmation = current.get("confirmation") or {}
                confirmation_url = confirmation.get("confirmation_url")
                if confirmation_url:
                    submission.save(update_fields=["yookassa_payment_status"])
                    return submission, confirmation_url
            if current.get("status") == "succeeded" and current.get("paid") is True:
                submission.save(update_fields=["yookassa_payment_status"])
                raise YooKassaError("Оплата уже прошла, обновляем статус заявки.")
            if current.get("status") != "canceled":
                submission.save(update_fields=["yookassa_payment_status"])
                raise YooKassaError("Платёж ещё обрабатывается.")
            submission.yookassa_payment_id = ""
            submission.yookassa_idempotence_key = ""

        if not submission.yookassa_idempotence_key:
            submission.yookassa_idempotence_key = str(uuid.uuid4())
            submission.save(
                update_fields=["yookassa_payment_id", "yookassa_idempotence_key", "yookassa_payment_status"]
            )
        idempotence_key = submission.yookassa_idempotence_key
        public_number = submission.public_number
        fee_amount = submission.fee_amount

    return_url = settings.YOOKASSA_PUBLICATION_RETURN_URL
    separator = "&" if "?" in return_url else "?"
    return_url += separator + "submission=" + quote(public_number, safe="")
    description = f"Публикация статьи на портале «Талбан», заявка {public_number}"[:128]
    data = YooKassaClient(user_agent="TalbanPublication/1.0").create_payment_raw(
        amount=Decimal(fee_amount),
        description=description,
        return_url=return_url,
        metadata={
            "kind": "article_publication",
            "submission_id": str(submission_id),
            "public_number": public_number,
        },
        idempotence_key=idempotence_key,
    )
    payment_id, confirmation_url = extract_confirmation_url(data)

    with transaction.atomic():
        saved = ArticleSubmission.objects.select_for_update().get(pk=submission_id)
        if saved.yookassa_idempotence_key != idempotence_key:
            raise YooKassaError("Параметры платежа изменились; повторите попытку.")
        saved.yookassa_payment_id = payment_id
        saved.yookassa_payment_status = str(data.get("status", ""))[:32]
        saved.save(update_fields=["yookassa_payment_id", "yookassa_payment_status"])
        return saved, confirmation_url


def _validate_submission_payment(payment: dict) -> ArticleSubmission:
    metadata = payment.get("metadata") or {}
    if metadata.get("kind") != "article_publication":
        raise YooKassaError("Payment metadata kind mismatch.")
    sub_id = metadata.get("submission_id")
    public_number = metadata.get("public_number")
    if not str(sub_id or "").isdigit() or not public_number:
        raise YooKassaError("Payment metadata is missing.")
    submission = ArticleSubmission.objects.select_related("rubric").filter(
        pk=int(sub_id), public_number=str(public_number)
    ).first()
    if submission is None:
        raise YooKassaError("The payment does not match a publication submission.")
    amount = payment.get("amount") or {}
    try:
        paid_sum = Decimal(str(amount.get("value", "")))
    except InvalidOperation:
        raise YooKassaError("Payment amount is invalid.") from None
    if amount.get("currency") != "RUB" or paid_sum != Decimal(f"{submission.fee_amount:.2f}"):
        raise YooKassaError("Payment amount does not match the submission.")
    recipient_id = str((payment.get("recipient") or {}).get("account_id") or "")
    if recipient_id != settings.YOOKASSA_SHOP_ID:
        raise YooKassaError("Payment recipient does not match the configured shop.")
    if payment.get("status") != "succeeded" or payment.get("paid") is not True:
        raise YooKassaError("Payment has not succeeded.")
    if submission.yookassa_payment_id and payment.get("id") != submission.yookassa_payment_id:
        raise YooKassaError("Payment ID does not match the submission.")
    return submission


def verify_and_mark_submission_payment(payment_id: str) -> ArticleSubmission:
    if not payment_id or len(payment_id) > 64:
        raise YooKassaError("Payment ID is invalid.")
    payment = YooKassaClient(user_agent="TalbanPublication/1.0").get_payment(payment_id)
    submission = _validate_submission_payment(payment)
    with transaction.atomic():
        saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
        if saved.payment_status == ArticleSubmission.PAYMENT_REFUNDED:
            raise YooKassaError("The submission payment has already been refunded.")
        if saved.payment_status == ArticleSubmission.PAYMENT_PENDING:
            saved.payment_status = ArticleSubmission.PAYMENT_PAID
            saved.paid_at = _payment_paid_at(payment)
            if saved.status == ArticleSubmission.STATUS_AWAITING_PAYMENT:
                saved.status = ArticleSubmission.STATUS_READY_FOR_UPLOAD
        saved.yookassa_payment_status = "succeeded"
        saved.save(update_fields=["payment_status", "paid_at", "status", "yookassa_payment_status"])
    logger.info("YooKassa payment verified for publication submission %s", submission.public_number)
    return saved


def record_submission_non_success_event(event: str, obj: dict) -> None:
    """Record refund/cancel/waiting notifications after API-side verification."""
    client = YooKassaClient(user_agent="TalbanPublication/1.0")
    if event == "refund.succeeded":
        refund_id = str(obj.get("id") or "")
        if not refund_id:
            raise YooKassaError("Refund ID is missing.")
        refund = client.get_refund(refund_id)
        if refund.get("status") != "succeeded":
            return
        payment_id = str(refund.get("payment_id") or "")
        submission = ArticleSubmission.objects.filter(yookassa_payment_id=payment_id).first()
        if submission is None:
            raise YooKassaError("Refund does not match a publication submission.")
        with transaction.atomic():
            saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
            saved.payment_status = ArticleSubmission.PAYMENT_REFUNDED
            saved.yookassa_payment_status = "refunded"
            saved.save(update_fields=["payment_status", "yookassa_payment_status"])
        return

    payment_id = str(obj.get("id") or "")
    if not payment_id:
        raise YooKassaError("Payment ID is missing.")
    payment = client.get_payment(payment_id)
    metadata = payment.get("metadata") or {}
    sub_id = metadata.get("submission_id")
    public_number = metadata.get("public_number")
    if metadata.get("kind") != "article_publication" or not str(sub_id or "").isdigit() or not public_number:
        raise YooKassaError("Payment metadata is missing.")
    submission = ArticleSubmission.objects.filter(pk=int(sub_id), public_number=str(public_number)).first()
    if submission is None or (submission.yookassa_payment_id and submission.yookassa_payment_id != payment_id):
        raise YooKassaError("Payment does not match a publication submission.")
    with transaction.atomic():
        saved = ArticleSubmission.objects.select_for_update().get(pk=submission.pk)
        saved.yookassa_payment_status = str(payment.get("status") or "")[:32]
        saved.save(update_fields=["yookassa_payment_status"])
