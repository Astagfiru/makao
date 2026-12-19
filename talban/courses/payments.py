"""YooKassa payment lifecycle and receipt processing for paid courses."""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from contests.moy_nalog import MyTaxClient, MyTaxError
from core.yookassa import YooKassaClient, YooKassaError, extract_confirmation_url

from .mailers import send_course_access_email, send_enrollment_receipt_email
from .models import CourseEnrollment

logger = logging.getLogger(__name__)


def _payment_paid_at(payment: dict):
    raw = payment.get("captured_at") or payment.get("created_at")
    parsed = parse_datetime(raw) if isinstance(raw, str) else None
    if parsed is None:
        return timezone.now()
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed)
    return parsed


def create_or_reuse_enrollment_payment(enrollment_id: int) -> tuple[CourseEnrollment, str]:
    with transaction.atomic():
        enrollment = CourseEnrollment.objects.select_for_update().select_related("course").get(pk=enrollment_id)
        if enrollment.payment_status != CourseEnrollment.PAYMENT_PENDING or enrollment.fee_amount <= 0:
            raise YooKassaError("Заказ уже оплачен или отменён.")

        client = YooKassaClient(user_agent="TalbanCourse/1.0")
        if enrollment.yookassa_payment_id:
            current = client.get_payment(enrollment.yookassa_payment_id)
            enrollment.yookassa_payment_status = str(current.get("status", ""))[:32]
            if current.get("status") == "pending":
                conf_url = (current.get("confirmation") or {}).get("confirmation_url")
                if conf_url:
                    enrollment.save(update_fields=["yookassa_payment_status"])
                    return enrollment, conf_url
            if current.get("status") == "succeeded" and current.get("paid") is True:
                enrollment.save(update_fields=["yookassa_payment_status"])
                raise YooKassaError("Оплата уже прошла, обновляем доступ.")
            if current.get("status") != "canceled":
                enrollment.save(update_fields=["yookassa_payment_status"])
                raise YooKassaError("Платёж ещё обрабатывается.")
            enrollment.yookassa_payment_id = ""
            enrollment.yookassa_idempotence_key = ""

        if not enrollment.yookassa_idempotence_key:
            enrollment.yookassa_idempotence_key = str(uuid.uuid4())
            enrollment.save(
                update_fields=["yookassa_payment_id", "yookassa_idempotence_key", "yookassa_payment_status"]
            )
        idempotence_key = enrollment.yookassa_idempotence_key
        public_number = enrollment.public_number
        fee_amount = enrollment.fee_amount
        course_title = enrollment.course.title_ru
        course_slug = enrollment.course.slug

    return_url = settings.SITE_URL.rstrip("/") + reverse("courses:yookassa_return")
    return_url += "?order=" + quote(public_number, safe="")
    description = f"Курс «{course_title}» на портале «Талбан», {public_number}"[:128]

    data = YooKassaClient(user_agent="TalbanCourse/1.0").create_payment_raw(
        amount=Decimal(fee_amount),
        description=description,
        return_url=return_url,
        metadata={
            "kind": "course_enrollment",
            "enrollment_id": str(enrollment_id),
            "public_number": public_number,
            "course_slug": course_slug,
        },
        idempotence_key=idempotence_key,
    )
    payment_id, confirmation_url = extract_confirmation_url(data)

    with transaction.atomic():
        saved = CourseEnrollment.objects.select_for_update().get(pk=enrollment_id)
        saved.yookassa_payment_id = payment_id
        saved.yookassa_confirmation_url = confirmation_url
        saved.yookassa_payment_status = str(data.get("status", ""))[:32]
        saved.save(update_fields=["yookassa_payment_id", "yookassa_confirmation_url", "yookassa_payment_status"])
        return saved, confirmation_url


def _validate_enrollment_payment(payment: dict) -> CourseEnrollment:
    metadata = payment.get("metadata") or {}
    if metadata.get("kind") != "course_enrollment":
        raise YooKassaError("Payment metadata kind mismatch.")
    enr_id = metadata.get("enrollment_id")
    public_number = metadata.get("public_number")
    if not str(enr_id or "").isdigit() or not public_number:
        raise YooKassaError("Payment metadata is missing.")
    enrollment = CourseEnrollment.objects.select_related("course").filter(
        pk=int(enr_id), public_number=str(public_number)
    ).first()
    if enrollment is None:
        raise YooKassaError("The payment does not match a course enrollment.")
    amount = payment.get("amount") or {}
    try:
        paid_sum = Decimal(str(amount.get("value", "")))
    except InvalidOperation:
        raise YooKassaError("Payment amount is invalid.") from None
    if amount.get("currency") != "RUB" or paid_sum != Decimal(f"{enrollment.fee_amount:.2f}"):
        raise YooKassaError("Payment amount does not match the enrollment.")
    recipient_id = str((payment.get("recipient") or {}).get("account_id") or "")
    if recipient_id != settings.YOOKASSA_SHOP_ID:
        raise YooKassaError("Payment recipient mismatch.")
    if payment.get("status") != "succeeded" or payment.get("paid") is not True:
        raise YooKassaError("Payment has not succeeded.")
    if enrollment.yookassa_payment_id and payment.get("id") != enrollment.yookassa_payment_id:
        raise YooKassaError("Payment ID mismatch.")
    return enrollment


def verify_and_mark_enrollment_payment(payment_id: str) -> CourseEnrollment:
    if not payment_id or len(payment_id) > 64:
        raise YooKassaError("Payment ID is invalid.")
    payment = YooKassaClient(user_agent="TalbanCourse/1.0").get_payment(payment_id)
    enrollment = _validate_enrollment_payment(payment)

    send_access = False
    with transaction.atomic():
        saved = CourseEnrollment.objects.select_for_update().select_related("course").get(pk=enrollment.pk)
        if saved.payment_status == CourseEnrollment.PAYMENT_REFUNDED:
            raise YooKassaError("The enrollment payment has already been refunded.")
        if saved.payment_status == CourseEnrollment.PAYMENT_PENDING:
            saved.payment_status = CourseEnrollment.PAYMENT_PAID
            saved.paid_at = _payment_paid_at(payment)
            if saved.status == CourseEnrollment.STATUS_PENDING:
                saved.status = CourseEnrollment.STATUS_ACTIVE
        saved.yookassa_payment_status = "succeeded"
        if not saved.access_email_sent_at:
            send_access = True
        if settings.NALOG_RECEIPTS_ENABLED and not saved.moy_nalog_receipt_issued:
            saved.moy_nalog_receipt_requested = True
            if not saved.moy_nalog_receipt_status:
                saved.moy_nalog_receipt_status = "queued"
            saved.moy_nalog_receipt_retry_at = saved.moy_nalog_receipt_retry_at or timezone.now()
        saved.save()

    if send_access:
        raw_token = saved.generate_token(days=365)
        if send_course_access_email(saved, raw_token):
            saved.access_email_sent_at = timezone.now()
            saved.save(update_fields=["access_email_sent_at"])

    logger.info("YooKassa payment verified for course enrollment %s", saved.public_number)
    return saved


def process_enrollment_moy_nalog_receipt(enrollment_id: int) -> bool:
    if not settings.NALOG_RECEIPTS_ENABLED:
        return False
    with transaction.atomic():
        enrollment = CourseEnrollment.objects.select_for_update().select_related("course").get(pk=enrollment_id)
        if (
            enrollment.payment_status != CourseEnrollment.PAYMENT_PAID
            or not enrollment.moy_nalog_receipt_requested
            or enrollment.moy_nalog_receipt_issued
        ):
            return False
        now = timezone.now()
        if enrollment.moy_nalog_receipt_retry_at and enrollment.moy_nalog_receipt_retry_at > now:
            return False
        if enrollment.moy_nalog_receipt_status in {"review", "uncertain"} or enrollment.moy_nalog_receipt_attempts >= 8:
            return False
        enrollment.moy_nalog_receipt_attempts += 1
        enrollment.moy_nalog_receipt_status = "processing"
        enrollment.save(update_fields=["moy_nalog_receipt_attempts", "moy_nalog_receipt_status"])

    service_name = f"Курс «{enrollment.course.title_ru}», заказ {enrollment.public_number}"[:120]
    operation_time = enrollment.paid_at or timezone.now()
    client = MyTaxClient()
    receipt_uuid = ""
    receipt_url = ""
    try:
        existing = client.find_income(
            service_name=service_name,
            amount=Decimal(enrollment.fee_amount),
            operation_time=operation_time,
        )
        if existing:
            receipt_uuid = str(existing.get("approvedReceiptUuid") or "")
            receipt_url = client.build_print_url(receipt_uuid)
        else:
            res = client.create_income(
                service_name=service_name,
                amount=Decimal(enrollment.fee_amount),
                operation_time=operation_time,
            )
            receipt_uuid = str(res.get("approvedReceiptUuid") or "")
            receipt_url = str(res.get("printUrl") or client.build_print_url(receipt_uuid))
    except MyTaxError as exc:
        with transaction.atomic():
            enr = CourseEnrollment.objects.select_for_update().get(pk=enrollment_id)
            enr.moy_nalog_receipt_last_error = str(exc)[:500]
            enr.moy_nalog_receipt_status = "review" if enr.moy_nalog_receipt_attempts >= 8 else "retry"
            enr.moy_nalog_receipt_retry_at = timezone.now() + timedelta(minutes=5 * enr.moy_nalog_receipt_attempts)
            enr.save(update_fields=["moy_nalog_receipt_last_error", "moy_nalog_receipt_status", "moy_nalog_receipt_retry_at"])
        return False

    with transaction.atomic():
        enr = CourseEnrollment.objects.select_for_update().get(pk=enrollment_id)
        enr.moy_nalog_receipt_uuid = receipt_uuid
        enr.moy_nalog_receipt_url = receipt_url
        enr.moy_nalog_receipt_status = "issued"
        enr.moy_nalog_receipt_issued_at = timezone.now()
        enr.moy_nalog_receipt_last_error = ""
        enr.save(
            update_fields=[
                "moy_nalog_receipt_uuid",
                "moy_nalog_receipt_url",
                "moy_nalog_receipt_status",
                "moy_nalog_receipt_issued_at",
                "moy_nalog_receipt_last_error",
            ]
        )
    send_enrollment_receipt_email(enr)
    return True
