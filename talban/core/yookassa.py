"""Minimal shared YooKassa REST API v3 client (stdlib only)."""
from __future__ import annotations

import base64
import json
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from django.conf import settings


class YooKassaError(RuntimeError):
    """Safe-to-log provider error; never contains credentials or response body."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def extract_confirmation_url(data: dict) -> tuple[str, str]:
    """Validate and extract (payment_id, confirmation_url) from a YooKassa create-payment response."""
    payment_id = str(data.get("id", ""))
    confirmation = data.get("confirmation") or {}
    confirmation_url = confirmation.get("confirmation_url") if isinstance(confirmation, dict) else None
    if not payment_id or not confirmation_url or data.get("status") not in {"pending", "succeeded"}:
        raise YooKassaError("YooKassa did not return a usable payment link.")
    confirmation_parts = urlsplit(confirmation_url)
    if confirmation_parts.scheme != "https" or confirmation_parts.hostname not in {"yookassa.ru", "yoomoney.ru"}:
        raise YooKassaError("YooKassa returned an unexpected payment URL.")
    return payment_id, confirmation_url


class YooKassaClient:
    def __init__(self, *, timeout: float = 12.0, user_agent: str = "TalbanPayments/1.0"):
        self.timeout = timeout
        self.user_agent = user_agent
        raw_auth = f"{settings.YOOKASSA_SHOP_ID}:{settings.YOOKASSA_SECRET_KEY}".encode("utf-8")
        self.authorization = "Basic " + base64.b64encode(raw_auth).decode("ascii")

    def _request(self, method: str, path: str, *, payload: dict | None = None, idempotence_key: str = "") -> dict:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if payload is not None else None
        headers = {
            "Authorization": self.authorization,
            "Accept": "application/json",
            "User-Agent": self.user_agent,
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

    def create_payment_raw(
        self,
        *,
        amount: Decimal,
        description: str,
        return_url: str,
        metadata: dict[str, str],
        idempotence_key: str,
    ) -> dict:
        quantized = Decimal(amount).quantize(Decimal("0.01"))
        payload = {
            "amount": {"value": f"{quantized:.2f}", "currency": "RUB"},
            "capture": True,
            "confirmation": {"type": "redirect", "return_url": return_url},
            "description": description[:128],
            "metadata": metadata,
        }
        return self._request("POST", "payments", payload=payload, idempotence_key=idempotence_key)
