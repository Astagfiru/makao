"""Minimal YooKassa REST API v3 client (stdlib only)."""
from __future__ import annotations

import base64
import json
import uuid
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction

from .models import ContestApplication


class YooKassaError(RuntimeError):
    """Safe-to-log provider error; never contains credentials or response body."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class YooKassaClient:
    def __init__(self, *, timeout: float = 12.0):
        self.timeout = timeout
        raw_auth = f"{settings.YOOKASSA_SHOP_ID}:{settings.YOOKASSA_SECRET_KEY}".encode("utf-8")
        self.authorization = "Basic " + base64.b64encode(raw_auth).decode("ascii")

    def _request(self, method: str, path: str, *, payload: dict | None = None, idempotence_key: str = "") -> dict:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if payload is not None else None
        headers = {
            "Authorization": self.authorization,
            "Accept": "application/json",
            "User-Agent": "TalbanContest/1.0",
        }
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        if idempotence_key:
            headers["Idempotence-Key"] = idempotence_key
        request = Request(
            settings.YOOKASSA_API_URL.rstrip("/") + "/" + path.lstrip("/"),
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(1024 * 1024)
                status_code = response.status
        except HTTPError as exc:
            raise YooKassaError("YooKassa API rejected the request.", status_code=exc.code) from None
        except (URLError, TimeoutError, OSError):
            raise YooKassaError("YooKassa API is temporarily unavailable.") from None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise YooKassaError("YooKassa returned an invalid response.", status_code=status_code) from None
        if not isinstance(data, dict):
            raise YooKassaError("YooKassa returned an invalid response.", status_code=status_code)
        return data

    def get_payment(self, payment_id: str) -> dict:
        if not payment_id or len(payment_id) > 64:
            raise YooKassaError("Payment ID is invalid.")
        return self._request("GET", "payments/" + quote(payment_id, safe=""))

    def get_refund(self, refund_id: str) -> dict:
        if not refund_id or len(refund_id) > 64:
            raise YooKassaError("Refund ID is invalid.")
        return self._request("GET", "refunds/" + quote(refund_id, safe=""))

    def create_payment(self, application: ContestApplication, *, idempotence_key: str) -> dict:
        amount = Decimal(application.fee_amount).quantize(Decimal("0.01"))
        public_number = application.public_number
        return_url = settings.YOOKASSA_RETURN_URL
        separator = "&" if "?" in return_url else "?"
        return_url += separator + "application=" + quote(public_number, safe="")
        description = f"Организационный взнос за конкурсную заявку {public_number}"[:128]
        payload = {
            "amount": {"value": f"{amount:.2f}", "currency": "RUB"},
            "capture": True,
            "confirmation": {"type": "redirect", "return_url": return_url},
            "description": description,
            "metadata": {
                "application_id": str(application.pk),
                "public_number": public_number,
            },
        }
        return self._request("POST", "payments", payload=payload, idempotence_key=idempotence_key)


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
    payment_id = str(data.get("id", ""))
    confirmation = data.get("confirmation") or {}
    confirmation_url = confirmation.get("confirmation_url") if isinstance(confirmation, dict) else None
    if not payment_id or not confirmation_url or data.get("status") not in {"pending", "succeeded"}:
        raise YooKassaError("YooKassa did not return a usable payment link.")
    confirmation_parts = urlsplit(confirmation_url)
    if confirmation_parts.scheme != "https" or confirmation_parts.hostname not in {"yookassa.ru", "yoomoney.ru"}:
        raise YooKassaError("YooKassa returned an unexpected payment URL.")

    with transaction.atomic():
        saved = ContestApplication.objects.select_for_update().get(pk=application_id)
        if saved.yookassa_idempotence_key != idempotence_key:
            raise YooKassaError("Payment attempt changed; retry from the application page.")
        saved.yookassa_payment_id = payment_id
        saved.yookassa_payment_status = str(data.get("status", ""))[:32]
        saved.save(update_fields=["yookassa_payment_id", "yookassa_payment_status"])
        return saved, confirmation_url
