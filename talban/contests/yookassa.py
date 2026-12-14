"""YooKassa client adapter for contest applications."""
from __future__ import annotations

import uuid
from decimal import Decimal
from urllib.parse import quote

from django.conf import settings
from django.db import transaction

from core.yookassa import YooKassaClient as BaseYooKassaClient, YooKassaError, extract_confirmation_url

from .models import ContestApplication


class YooKassaClient(BaseYooKassaClient):
    def __init__(self, *, timeout: float = 12.0):
        super().__init__(timeout=timeout, user_agent="TalbanContest/1.0")

    def create_payment(self, application: ContestApplication, *, idempotence_key: str) -> dict:
        amount = Decimal(application.fee_amount).quantize(Decimal("0.01"))
        public_number = application.public_number
        return_url = settings.YOOKASSA_RETURN_URL
        separator = "&" if "?" in return_url else "?"
        return_url += separator + "application=" + quote(public_number, safe="")
        description = f"Организационный взнос за конкурсную заявку {public_number}"[:128]
        return self.create_payment_raw(
            amount=amount,
            description=description,
            return_url=return_url,
            metadata={
                "application_id": str(application.pk),
                "public_number": public_number,
            },
            idempotence_key=idempotence_key,
        )


def create_or_reuse_payment(application_id: int) -> tuple[ContestApplication, str]:
    """Create or reuse one pending redirect payment; all POSTs use a persisted idempotency key."""
    with transaction.atomic():
        application = ContestApplication.objects.select_for_update().get(pk=application_id)
        if application.payment_status != ContestApplication.STATUS_PENDING or application.fee_amount <= 0:
            raise YooKassaError("This application is not awaiting payment.")

        client = YooKassaClient()
        if application.yookassa_payment_id:
            current = client.get_payment(application.yookassa_payment_id)
            application.yookassa_payment_status = str(current.get("status", ""))[:32]
            if current.get("status") == "pending":
                confirmation = current.get("confirmation") or {}
                confirmation_url = confirmation.get("confirmation_url")
                if confirmation_url:
                    application.save(update_fields=["yookassa_payment_status"])
                    return application, confirmation_url
            if current.get("status") == "succeeded" and current.get("paid") is True:
                application.save(update_fields=["yookassa_payment_status"])
                raise YooKassaError("Payment already succeeded; waiting for confirmation processing.")
            if current.get("status") != "canceled":
                application.save(update_fields=["yookassa_payment_status"])
                raise YooKassaError("The existing payment is still being processed.")
            application.yookassa_payment_id = ""
            application.yookassa_idempotence_key = ""

        if not application.yookassa_idempotence_key:
            application.yookassa_idempotence_key = str(uuid.uuid4())
            application.save(update_fields=["yookassa_payment_id", "yookassa_idempotence_key", "yookassa_payment_status"])
        idempotence_key = application.yookassa_idempotence_key

    # Keep the network call outside the row lock. If the response is lost, the
    # persisted key makes the next request safely return the same payment.
    data = YooKassaClient().create_payment(application, idempotence_key=idempotence_key)
    payment_id, confirmation_url = extract_confirmation_url(data)

    with transaction.atomic():
        saved = ContestApplication.objects.select_for_update().get(pk=application_id)
        if saved.yookassa_idempotence_key != idempotence_key:
            raise YooKassaError("Payment attempt changed; retry from the application page.")
        saved.yookassa_payment_id = payment_id
        saved.yookassa_payment_status = str(data.get("status", ""))[:32]
        saved.save(update_fields=["yookassa_payment_id", "yookassa_payment_status"])
        return saved, confirmation_url
