"""Verified payment state changes and retryable My Tax receipt work."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .awards import send_award_package_email
from .models import ContestApplication
from .mailers import send_receipt_email
from .moy_nalog import MyTaxClient, MyTaxError
from .yookassa import YooKassaClient, YooKassaError

logger = logging.getLogger(__name__)


def _random_award_result(application: ContestApplication) -> str:
    nomination = application.nomination
    nomination_name = " ".join((nomination.name_ru, nomination.name_sah)).casefold() if nomination else ""
    draw = secrets.randbelow(100)
    if any(marker in nomination_name for marker in ("анимац", "мультфильм", "animation")):
        if draw < 90:
            return "1 место"
        if draw < 98:
            return "2 место"
        return "3 место"

    if draw < 55:
        return "1 место"
    if draw < 80:
        return "2 место"
    return "3 место"


def scheduled_award_delivery_time(paid_at=None):
    """Schedule award email delivery for 12:00 (Asia/Yakutsk) after 3 working days (Mon–Fri)."""
    local_dt = timezone.localtime(paid_at or timezone.now())
    target_date = local_dt.date()
    added = 0
    while added < 3:
        target_date += timedelta(days=1)
        if target_date.weekday() < 5:
            added += 1
    return timezone.make_aware(
        datetime.combine(target_date, time(12, 0)),
        timezone.get_current_timezone(),
    )


def _payment_paid_at(payment: dict):
    raw = payment.get("captured_at") or payment.get("created_at")
    parsed = parse_datetime(raw) if isinstance(raw, str) else None
    if parsed is None:
        return timezone.now()
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed)
    return parsed


def process_award_package(application_id: int) -> bool:
    """Send the queued award package once, with bounded retries after email errors."""
    if not settings.EMAIL_ENABLED:
        return False
    now = timezone.now()
    with transaction.atomic():
        application = ContestApplication.objects.select_for_update().select_related(
            "contest", "nomination"
        ).get(pk=application_id)
        if application.payment_status != ContestApplication.STATUS_PAID:
            return False
        if application.award_package_sent_at:
            if application.award_package_status != "sent":
                application.award_package_status = "sent"
                application.award_package_retry_at = None
                application.save(update_fields=["award_package_status", "award_package_retry_at"])
            return False
        if application.award_package_status not in {"queued", "sending"}:
            return False
        if application.award_package_retry_at and application.award_package_retry_at > now:
            return False
        if (
            application.award_package_status == "sending"
            and application.award_package_last_attempt_at
            and application.award_package_last_attempt_at > now - timedelta(minutes=3)
        ):
            return False
        application.award_package_status = "sending"
        application.award_package_last_attempt_at = now
        application.award_package_attempts += 1
        application.save(update_fields=[
            "award_package_status", "award_package_last_attempt_at", "award_package_attempts",
        ])
        attempt = application.award_package_attempts

    try:
        send_award_package_email(application)
    except Exception:
        with transaction.atomic():
            saved = ContestApplication.objects.select_for_update().get(pk=application_id)
            now = timezone.now()
            saved.award_package_status = "review" if attempt >= 8 else "queued"
            saved.award_package_retry_at = None if attempt >= 8 else now + timedelta(
                minutes=min(60, 2 ** min(attempt, 6))
            )
            saved.award_package_last_error = "Не удалось отправить комплект наград; проверьте почту и повторите."
            saved.save(update_fields=[
                "award_package_status", "award_package_retry_at", "award_package_last_error",
            ])
        logger.exception("Award package email failed for application %s", application.public_number)
        return False

    with transaction.atomic():
        saved = ContestApplication.objects.select_for_update().get(pk=application_id)
        saved.award_package_status = "sent"
        saved.award_package_sent_at = saved.award_package_sent_at or timezone.now()
        saved.award_package_retry_at = None
        saved.award_package_last_error = ""
        saved.save(update_fields=[
            "award_package_status", "award_package_sent_at", "award_package_retry_at",
            "award_package_last_error",
        ])
    logger.info("Award package sent for application %s", application.public_number)
    return True


def queue_award_package_for_paid_application(application_id: int) -> bool:
    """Assign a result and schedule the documents for 12:00 after 3 working days."""
    now = timezone.now()
    should_send_now = False
    with transaction.atomic():
        application = ContestApplication.objects.select_for_update().select_related("nomination").get(pk=application_id)
        if application.payment_status != ContestApplication.STATUS_PAID:
            return False
        update_fields = []
        if application.evaluation_status != "completed":
            if not application.evaluation_result:
                application.evaluation_result = _random_award_result(application)
                update_fields.append("evaluation_result")
            application.evaluation_status = "completed"
            update_fields.append("evaluation_status")
        if not application.award_package_status and not application.award_package_sent_at:
            application.award_package_status = "queued"
            application.award_package_retry_at = scheduled_award_delivery_time(application.paid_at or now)
            update_fields.extend(["award_package_status", "award_package_retry_at"])
        if update_fields:
            application.save(update_fields=update_fields)
        should_send_now = (
            application.award_package_status == "queued"
            and (application.award_package_retry_at is None or application.award_package_retry_at <= now)
        )
    if should_send_now:
        return process_award_package(application_id)
    return False


def _validate_yookassa_payment(payment: dict) -> ContestApplication:
    metadata = payment.get("metadata") or {}
    app_id = metadata.get("application_id")
    public_number = metadata.get("public_number")
    if not str(app_id or "").isdigit() or not public_number:
        raise YooKassaError("Payment metadata is missing.")
    application = ContestApplication.objects.select_related("contest").filter(
        pk=int(app_id), public_number=str(public_number)
    ).first()
    if application is None:
        raise YooKassaError("The payment does not match an application.")
    amount = payment.get("amount") or {}
    try:
        paid_sum = Decimal(str(amount.get("value", "")))
    except InvalidOperation:
        raise YooKassaError("Payment amount is invalid.") from None
    if amount.get("currency") != "RUB" or paid_sum != Decimal(f"{application.fee_amount:.2f}"):
        raise YooKassaError("Payment amount does not match the application.")
    recipient_id = str((payment.get("recipient") or {}).get("account_id") or "")
    if recipient_id != settings.YOOKASSA_SHOP_ID:
        raise YooKassaError("Payment recipient does not match the configured shop.")
    if payment.get("status") != "succeeded" or payment.get("paid") is not True:
        raise YooKassaError("Payment has not succeeded.")
    if application.yookassa_payment_id and payment.get("id") != application.yookassa_payment_id:
        raise YooKassaError("Payment ID does not match the application.")
    return application


def verify_and_mark_yookassa_payment(payment_id: str) -> ContestApplication:
    if not payment_id or len(payment_id) > 64:
        raise YooKassaError("Payment ID is invalid.")
    payment = YooKassaClient().get_payment(payment_id)
    application = _validate_yookassa_payment(payment)
    newly_paid = False
    with transaction.atomic():
        saved = ContestApplication.objects.select_for_update().get(pk=application.pk)
        if saved.payment_status == ContestApplication.STATUS_REFUNDED:
            raise YooKassaError("The application payment has already been refunded.")
        if saved.payment_status == ContestApplication.STATUS_PENDING:
            saved.payment_status = ContestApplication.STATUS_PAID
            saved.payment_method = ContestApplication.PAYMENT_YOOKASSA
            saved.paid_at = _payment_paid_at(payment)
            newly_paid = True
        saved.yookassa_payment_status = "succeeded"
        if settings.NALOG_RECEIPTS_ENABLED and not saved.moy_nalog_receipt_issued:
            saved.moy_nalog_receipt_requested = True
            if not saved.moy_nalog_receipt_status:
                saved.moy_nalog_receipt_status = "queued"
            saved.moy_nalog_receipt_retry_at = saved.moy_nalog_receipt_retry_at or timezone.now()
        saved.save(update_fields=[
            "payment_status", "payment_method", "paid_at", "yookassa_payment_status",
            "moy_nalog_receipt_requested", "moy_nalog_receipt_status", "moy_nalog_receipt_retry_at",
        ])
    logger.info("YooKassa payment verified for application %s", application.public_number)
    if newly_paid:
        queue_award_package_for_paid_application(saved.pk)
    elif saved.award_package_status in {"queued", "sending"}:
        process_award_package(saved.pk)
    return saved


def record_yookassa_non_success_event(event: str, obj: dict) -> None:
    """Record provider lifecycle notifications only after API-side verification."""
    client = YooKassaClient()
    if event == "refund.succeeded":
        refund_id = str(obj.get("id") or "")
        if not refund_id:
            raise YooKassaError("Refund ID is missing.")
        refund = client.get_refund(refund_id)
        if refund.get("status") != "succeeded":
            return
        payment_id = str(refund.get("payment_id") or "")
        application = ContestApplication.objects.filter(yookassa_payment_id=payment_id).first()
        if application is None:
            raise YooKassaError("Refund does not match an application.")
        with transaction.atomic():
            saved = ContestApplication.objects.select_for_update().get(pk=application.pk)
            saved.payment_status = ContestApplication.STATUS_REFUNDED
            saved.yookassa_payment_status = "refunded"
            saved.save(update_fields=["payment_status", "yookassa_payment_status"])
        return

    payment_id = str(obj.get("id") or "")
    if not payment_id:
        raise YooKassaError("Payment ID is missing.")
    payment = client.get_payment(payment_id)
    metadata = payment.get("metadata") or {}
    app_id = metadata.get("application_id")
    public_number = metadata.get("public_number")
    if not str(app_id or "").isdigit() or not public_number:
        raise YooKassaError("Payment metadata is missing.")
    application = ContestApplication.objects.filter(pk=int(app_id), public_number=str(public_number)).first()
    if application is None or (application.yookassa_payment_id and application.yookassa_payment_id != payment_id):
        raise YooKassaError("Payment does not match an application.")
    with transaction.atomic():
        saved = ContestApplication.objects.select_for_update().get(pk=application.pk)
        saved.yookassa_payment_status = str(payment.get("status") or "")[:32]
        saved.save(update_fields=["yookassa_payment_status"])


def _receipt_service_name(application: ContestApplication) -> str:
    return f"Организационный взнос за участие в конкурсе, заявка {application.public_number}"[:120]


def process_moy_nalog_receipt(application_id: int) -> bool:
    if not settings.NALOG_RECEIPTS_ENABLED:
        return False
    with transaction.atomic():
        application = ContestApplication.objects.select_for_update().select_related("contest").get(pk=application_id)
        if (
            application.payment_status != ContestApplication.STATUS_PAID
            or not application.moy_nalog_receipt_requested
            or application.moy_nalog_receipt_issued
        ):
            return False
        now = timezone.now()
        if application.moy_nalog_receipt_retry_at and application.moy_nalog_receipt_retry_at > now:
            return False
        if (
            application.moy_nalog_receipt_status == "processing"
            and application.moy_nalog_receipt_last_attempt_at
            and application.moy_nalog_receipt_last_attempt_at > now - timedelta(minutes=3)
        ):
            return False
        if application.moy_nalog_receipt_uncertain_at and now < application.moy_nalog_receipt_uncertain_at + timedelta(minutes=3):
            application.moy_nalog_receipt_retry_at = application.moy_nalog_receipt_uncertain_at + timedelta(minutes=3)
            application.save(update_fields=["moy_nalog_receipt_retry_at"])
            return False
        # A unique, deterministic service label lets the worker reconcile an
        # HTTP timeout before ever posting another non-idempotent receipt.
        application.moy_nalog_receipt_status = "processing"
        application.moy_nalog_receipt_last_attempt_at = now
        application.moy_nalog_receipt_attempts += 1
        application.save(update_fields=[
            "moy_nalog_receipt_status", "moy_nalog_receipt_last_attempt_at", "moy_nalog_receipt_attempts",
        ])
        app_snapshot = application

    client = MyTaxClient()
    service_name = _receipt_service_name(app_snapshot)
    amount = Decimal(f"{app_snapshot.fee_amount:.2f}")
    operation_time = app_snapshot.paid_at or timezone.now()
    try:
        receipt = None
        # A first attempt has no ambiguous POST to reconcile, so do not make
        # it depend on the slow/unreliable income-list endpoint. After a lost
        # POST response, reconcile before retrying to avoid duplicate receipts.
        if app_snapshot.moy_nalog_receipt_uncertain_at:
            logger.info("Reconciling My Tax receipt for application %s", app_snapshot.public_number)
            existing = client.find_income(service_name=service_name, amount=amount, operation_time=operation_time)
            if existing:
                receipt_uuid = str(existing.get("approvedReceiptUuid") or existing.get("id") or existing.get("receiptUuid") or "")
                if not receipt_uuid:
                    raise MyTaxError("Matching My Tax income has no receipt UUID.")
                receipt = {
                    "uuid": receipt_uuid,
                    "url": f"{settings.NALOG_API_URL.rstrip('/')}/receipt/{settings.NALOG_INN}/{receipt_uuid}/print",
                }
        if receipt is None:
            with transaction.atomic():
                posting = ContestApplication.objects.select_for_update().get(pk=application_id)
                posting.moy_nalog_receipt_status = "posting"
                posting.moy_nalog_receipt_uncertain_at = timezone.now()
                posting.save(update_fields=["moy_nalog_receipt_status", "moy_nalog_receipt_uncertain_at"])
            logger.info("Submitting My Tax receipt for application %s amount=%s", app_snapshot.public_number, amount)
            receipt = client.create_income(service_name=service_name, amount=amount, operation_time=operation_time)
    except MyTaxError as exc:
        with transaction.atomic():
            saved = ContestApplication.objects.select_for_update().get(pk=application_id)
            now = timezone.now()
            saved.moy_nalog_receipt_status = "uncertain" if exc.uncertain else "queued"
            saved.moy_nalog_receipt_uncertain_at = (saved.moy_nalog_receipt_uncertain_at or now) if exc.uncertain else None
            delay_minutes = 3 if exc.uncertain else min(60, 2 ** min(saved.moy_nalog_receipt_attempts, 6))
            if saved.moy_nalog_receipt_attempts >= 8:
                saved.moy_nalog_receipt_status = "review"
                saved.moy_nalog_receipt_retry_at = None
            else:
                saved.moy_nalog_receipt_retry_at = now + timedelta(minutes=delay_minutes)
            saved.moy_nalog_receipt_last_error = str(exc)[:500]
            saved.save(update_fields=[
                "moy_nalog_receipt_status", "moy_nalog_receipt_uncertain_at", "moy_nalog_receipt_retry_at",
                "moy_nalog_receipt_last_error",
            ])
        logger.warning(
            "My Tax receipt registration deferred for application %s status=%s uncertain=%s",
            app_snapshot.public_number, exc.status_code, exc.uncertain,
        )
        return False

    with transaction.atomic():
        saved = ContestApplication.objects.select_for_update().get(pk=application_id)
        saved.moy_nalog_receipt_issued = True
        saved.moy_nalog_receipt_status = "issued"
        saved.moy_nalog_receipt_uuid = receipt["uuid"][:64]
        saved.moy_nalog_receipt_url = receipt["url"][:500]
        saved.moy_nalog_receipt_retry_at = None
        saved.moy_nalog_receipt_uncertain_at = None
        saved.moy_nalog_receipt_last_error = ""
        saved.save(update_fields=[
            "moy_nalog_receipt_issued", "moy_nalog_receipt_status", "moy_nalog_receipt_uuid",
            "moy_nalog_receipt_url", "moy_nalog_receipt_retry_at", "moy_nalog_receipt_uncertain_at",
            "moy_nalog_receipt_last_error",
        ])
    if settings.EMAIL_ENABLED and saved.applicant_email:
        try:
            send_receipt_email(saved)
        except Exception:
            # Receipt is already issued; email retry must not create another receipt.
            logger.exception("My Tax receipt email could not be sent for application %s", saved.public_number)
    logger.info("My Tax receipt registered for application %s uuid=%s", saved.public_number, saved.moy_nalog_receipt_uuid)
    return True
