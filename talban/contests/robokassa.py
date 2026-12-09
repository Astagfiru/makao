"""Интеграция оплаты конкурсных заявок через Robokassa (Робочеки СМЗ / НПД)."""
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.parse
from typing import TYPE_CHECKING

from django.conf import settings

if TYPE_CHECKING:
    from .models import ContestApplication

ROBOKASSA_PAY_URL = "https://auth.robokassa.ru/Merchant/Index.aspx"


def _digest(raw: str, algo: str | None = None) -> str:
    algorithm = (algo or settings.ROBOKASSA_HASH_ALGO or "sha256").strip().lower()
    return hashlib.new(algorithm, raw.encode("utf-8")).hexdigest()


def build_receipt_json(application: ContestApplication) -> str:
    """Формирует компактный JSON параметра Receipt для Робочеков СМЗ (без sno, tax=none)."""
    item_name = (
        f"Оргвзнос за участие в конкурсе «{application.contest.title_ru}», "
        f"заявка {application.public_number}"
    )[:128]
    payload = {
        "items": [
            {
                "name": item_name,
                "quantity": 1,
                "sum": float(f"{application.fee_amount:.2f}"),
                "tax": "none",
                "payment_method": "full_payment",
                "payment_object": "service",
            }
        ]
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def build_payment_fields(application: ContestApplication) -> dict[str, str]:
    """Возвращает поля HTML POST-формы для перехода на страницу оплаты Robokassa."""
    login = settings.ROBOKASSA_LOGIN
    password_1 = settings.ROBOKASSA_PASSWORD_1
    out_sum = f"{application.fee_amount:.2f}"
    inv_id = str(application.pk)
    description = f"Оргвзнос за участие в конкурсе, заявка {application.public_number}"[:100]
    receipt_encoded = urllib.parse.quote(build_receipt_json(application), safe="")

    base = f"{login}:{out_sum}:{inv_id}:{receipt_encoded}:{password_1}"
    signature = _digest(base)

    fields = {
        "MerchantLogin": login,
        "OutSum": out_sum,
        "InvId": inv_id,
        "Description": description,
        "SignatureValue": signature,
        "Receipt": receipt_encoded,
        "Email": application.applicant_email,
        "Culture": "ru",
        "Encoding": "utf-8",
    }
    if settings.ROBOKASSA_IS_TEST:
        fields["IsTest"] = "1"
    return fields


def _compare_signatures(expected_hex: str, provided: str) -> bool:
    expected_b = expected_hex.lower().encode("ascii")
    provided_b = (provided or "").strip().lower().encode("ascii", errors="ignore")
    if len(expected_b) != len(provided_b):
        return False
    return hmac.compare_digest(expected_b, provided_b)


def check_result_signature(out_sum: str, inv_id: str, signature: str) -> bool:
    """Проверяет подпись серверного уведомления ResultURL (используется Пароль #2)."""
    password_2 = settings.ROBOKASSA_PASSWORD_2
    if not password_2 or not out_sum or not inv_id:
        return False
    expected = _digest(f"{out_sum}:{inv_id}:{password_2}")
    return _compare_signatures(expected, signature)


def check_success_signature(out_sum: str, inv_id: str, signature: str) -> bool:
    """Проверяет подпись переадресации SuccessURL (используется Пароль #1)."""
    password_1 = settings.ROBOKASSA_PASSWORD_1
    if not password_1 or not out_sum or not inv_id:
        return False
    expected = _digest(f"{out_sum}:{inv_id}:{password_1}")
    return _compare_signatures(expected, signature)
