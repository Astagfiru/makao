"""Small stdlib client for the undocumented My Tax web API.

This API is not an official public integration contract. Keep calls behind the
explicit NALOG_RECEIPTS_ENABLED switch and never log credentials or payloads.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import timedelta
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.utils import timezone


class MyTaxError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, uncertain: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.uncertain = uncertain


_token_lock = threading.Lock()
_access_token = ""
_refresh_token = ""
_access_token_deadline = 0.0


class MyTaxClient:
    def __init__(self, *, timeout: float = 30.0):
        self.timeout = timeout
        device_hash = hashlib.sha256(f"{settings.SECRET_KEY}:{settings.NALOG_INN}:my-tax-device".encode()).hexdigest()
        self.device_id = device_hash[:32]

    def _raw_request(self, method: str, path: str, *, payload: dict | None = None, token: str = ""):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if payload is not None else None
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
            "Origin": "https://lknpd.nalog.ru",
            "Referer": "https://lknpd.nalog.ru/",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(
            settings.NALOG_API_URL.rstrip("/") + "/" + path.lstrip("/"),
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(1024 * 1024)
                status_code = response.status
        except HTTPError as exc:
            # Do not include FNS response text: it can contain personal data.
            raise MyTaxError(
                f"My Tax rejected the request (HTTP {exc.code}).",
                status_code=exc.code,
                uncertain=method == "POST" and path.rstrip("/") == "income" and exc.code >= 500,
            ) from None
        except (URLError, TimeoutError, OSError):
            raise MyTaxError("My Tax connection failed.", uncertain=method == "POST" and path.rstrip("/") == "income") from None
        try:
            return json.loads(raw.decode("utf-8")), status_code
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise MyTaxError("My Tax returned an invalid response.", status_code=status_code,
                             uncertain=method == "POST" and path.rstrip("/") == "income") from None

    @staticmethod
    def _device_info(device_id: str) -> dict:
        return {
            "sourceDeviceId": device_id,
            "sourceType": "WEB",
            "appVersion": "1.0.0",
            "metaDetails": {"userAgent": "Mozilla/5.0"},
        }

    def _login_locked(self) -> None:
        global _access_token, _refresh_token, _access_token_deadline
        response, _ = self._raw_request(
            "POST",
            "auth/lkfl",
            payload={
                "username": settings.NALOG_INN,
                "password": settings.NALOG_PASSWORD,
                "deviceInfo": self._device_info(self.device_id),
            },
        )
        _access_token = str(response.get("token") or response.get("accessToken") or "")
        _refresh_token = str(response.get("refreshToken") or "")
        if not _access_token:
            raise MyTaxError("My Tax login did not return an access token.")
        # Conservative in-memory lifetime. 401 still triggers a refresh/login.
        _access_token_deadline = time.monotonic() + 8 * 60

    def _token(self, *, force: bool = False) -> str:
        global _access_token, _refresh_token, _access_token_deadline
        with _token_lock:
            if not force and _access_token and time.monotonic() < _access_token_deadline:
                return _access_token
            if _refresh_token:
                try:
                    response, _ = self._raw_request(
                        "POST",
                        "auth/token",
                        payload={"refreshToken": _refresh_token, "deviceInfo": self._device_info(self.device_id)},
                    )
                    _access_token = str(response.get("token") or response.get("accessToken") or "")
                    _refresh_token = str(response.get("refreshToken") or _refresh_token)
                    if _access_token:
                        _access_token_deadline = time.monotonic() + 8 * 60
                        return _access_token
                except MyTaxError:
                    _access_token = ""
            self._login_locked()
            return _access_token

    def request(self, method: str, path: str, *, payload: dict | None = None):
        token = self._token()
        try:
            return self._raw_request(method, path, payload=payload, token=token)[0]
        except MyTaxError as exc:
            if exc.status_code != 401:
                raise
        token = self._token(force=True)
        return self._raw_request(method, path, payload=payload, token=token)[0]

    def find_income(self, *, service_name: str, amount: Decimal, operation_time) -> dict | None:
        """Find an already-created receipt before retrying an ambiguous POST."""
        local_time = timezone.localtime(operation_time)
        query = urlencode({
            "from": (local_time - timedelta(days=1)).isoformat(timespec="milliseconds"),
            "to": (local_time + timedelta(days=1)).isoformat(timespec="milliseconds"),
            "limit": 100,
            "offset": 0,
            "sortBy": "operation_time:desc",
        })
        found = []
        offset = 0
        while offset < 1000:
            page_query = query.rsplit("offset=0", 1)[0] + f"offset={offset}"
            data = self.request("GET", "incomes?" + page_query)
            if isinstance(data, list):
                records = data
                has_more = len(records) == 100
            elif isinstance(data, dict):
                records = data.get("items") or data.get("incomes") or data.get("content") or data.get("data")
                if not isinstance(records, list):
                    raise MyTaxError("My Tax income-list response has an unknown format.")
                has_more = bool(data.get("hasMore") or data.get("has_more"))
            else:
                raise MyTaxError("My Tax income-list response has an unknown format.")
            for record in records:
                if not isinstance(record, dict):
                    continue
                services = record.get("services") or []
                names = {str(item.get("name", "")) for item in services if isinstance(item, dict)}
                total = record.get("totalAmount") or record.get("total_amount")
                if service_name in names and total is not None and Decimal(str(total)) == amount:
                    found.append(record)
            if not has_more or len(records) < 100:
                break
            offset += len(records)
        if len(found) > 1:
            raise MyTaxError("Several matching My Tax receipts exist; automatic retry stopped.")
        return found[0] if found else None

    def create_income(self, *, service_name: str, amount: Decimal, operation_time) -> dict:
        local_time = timezone.localtime(operation_time).isoformat(timespec="seconds")
        amount_value = f"{amount:.2f}"
        payload = {
            "operationTime": local_time,
            "requestTime": timezone.localtime(timezone.now()).isoformat(timespec="seconds"),
            "services": [{"name": service_name, "amount": amount_value, "quantity": 1}],
            "totalAmount": amount_value,
            "client": {"incomeType": "FROM_INDIVIDUAL"},
            "paymentType": "CASH",
            "ignoreMaxTotalIncomeRestriction": False,
        }
        data = self.request("POST", "income", payload=payload)
        receipt_uuid = str((data or {}).get("approvedReceiptUuid") or "") if isinstance(data, dict) else ""
        if not receipt_uuid:
            raise MyTaxError("My Tax did not confirm receipt registration.", uncertain=True)
        return {"uuid": receipt_uuid, "url": f"{settings.NALOG_API_URL.rstrip('/')}/receipt/{settings.NALOG_INN}/{receipt_uuid}/print"}
