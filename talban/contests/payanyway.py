"""Интеграция онлайн-оплаты конкурсных заявок через Self.PayAnyWay (НКО «МОНЕТА»)."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from django.conf import settings

if TYPE_CHECKING:
    from .models import ContestApplication

PAYANYWAY_PAY_URL = "https://www.payanyway.ru/assistant.htm"


def _md5(raw: str) -> str:
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _safe_eq(expected: str, provided: str) -> bool:
    exp_b = expected.lower().encode("ascii")
    prov_b = (provided or "").strip().lower().encode("ascii", errors="ignore")
    if len(exp_b) != len(prov_b):
        return False
    return hmac.compare_digest(exp_b, prov_b)


def _clean_item_name(text: str) -> str:
    cleaned = re.sub(r'["<>\\]+', " ", text or "")
    cleaned = cleaned.replace("]]>", " ")
    return re.sub(r"\s+", " ", cleaned).strip()[:120]


def build_payment_fields(application: ContestApplication, *, site_url: str) -> dict[str, str]:
    """Возвращает поля HTML POST-формы для перехода на платёжную форму PayAnyWay (MONETA.Assistant)."""
    mnt_id = settings.PAYANYWAY_MNT_ID
    tx_id = application.public_number
    amount = f"{application.fee_amount:.2f}"
    currency = "RUB"
    subscriber_id = (application.applicant_email or "").strip()
    test_mode = "1" if settings.PAYANYWAY_TEST_MODE else "0"
    description = _clean_item_name(
        f"Оргвзнос за конкурс «{application.contest.title_ru}», заявка {application.public_number}"
    )[:100]

    signature = _md5(
        mnt_id
        + tx_id
        + amount
        + currency
        + subscriber_id
        + test_mode
        + settings.PAYANYWAY_INTEGRITY_CODE
    )

    base_url = site_url.rstrip("/")
    return {
        "MNT_ID": mnt_id,
        "MNT_TRANSACTION_ID": tx_id,
        "MNT_AMOUNT": amount,
        "MNT_CURRENCY_CODE": currency,
        "MNT_SUBSCRIBER_ID": subscriber_id,
        "MNT_TEST_MODE": test_mode,
        "MNT_DESCRIPTION": description,
        "MNT_SIGNATURE": signature,
        "MNT_SUCCESS_URL": f"{base_url}/konkursy/payanyway/success/",
        "MNT_FAIL_URL": f"{base_url}/konkursy/payanyway/fail/",
        "MNT_INPROGRESS_URL": f"{base_url}/konkursy/payanyway/success/",
        "MNT_RETURN_URL": f"{base_url}/konkursy/",
    }


def check_pay_signature(params) -> bool:
    """Проверяет подпись MNT_SIGNATURE входящего запроса Pay URL от PayAnyWay."""
    mnt_id = (params.get("MNT_ID") or "").strip()
    if not mnt_id or mnt_id != settings.PAYANYWAY_MNT_ID:
        return False
    tx_id = params.get("MNT_TRANSACTION_ID") or ""
    op_id = params.get("MNT_OPERATION_ID") or ""
    amount = params.get("MNT_AMOUNT") or ""
    currency = params.get("MNT_CURRENCY_CODE") or ""
    subscriber_id = params.get("MNT_SUBSCRIBER_ID") or ""
    test_mode = params.get("MNT_TEST_MODE") or ""
    provided = params.get("MNT_SIGNATURE") or ""

    expected = _md5(
        mnt_id
        + tx_id
        + op_id
        + amount
        + currency
        + subscriber_id
        + test_mode
        + settings.PAYANYWAY_INTEGRITY_CODE
    )
    return _safe_eq(expected, provided)


def build_xml_response(
    result_code: str,
    mnt_id: str,
    tx_id: str,
    *,
    application: ContestApplication | None = None,
) -> str:
    """Формирует подписанный XML-ответ <MNT_RESPONSE> для Pay URL с номенклатурой чека НПД."""
    sig = _md5(result_code + mnt_id + tx_id + settings.PAYANYWAY_INTEGRITY_CODE)

    attributes_xml = ""
    if result_code == "200" and application is not None:
        item_name = _clean_item_name(
            f"Оргвзнос за участие в конкурсе {application.contest.title_ru}, заявка {application.public_number}"
        )
        inventory = json.dumps(
            [
                {
                    "name": item_name,
                    "price": f"{application.fee_amount:.2f}",
                    "quantity": "1",
                    "vatTag": "1105",
                    "pm": "full_payment",
                    "po": "service",
                }
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        customer_email = (application.applicant_email or "").strip().replace("]]>", "")
        attributes_xml = (
            "<MNT_ATTRIBUTES>"
            f"<ATTRIBUTE><KEY>INVENTORY</KEY><VALUE><![CDATA[{inventory}]]></VALUE></ATTRIBUTE>"
            f"<ATTRIBUTE><KEY>CUSTOMER</KEY><VALUE><![CDATA[{customer_email}]]></VALUE></ATTRIBUTE>"
            "</MNT_ATTRIBUTES>"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<MNT_RESPONSE>"
        f"<MNT_ID>{escape(mnt_id)}</MNT_ID>"
        f"<MNT_TRANSACTION_ID>{escape(tx_id)}</MNT_TRANSACTION_ID>"
        f"<MNT_RESULT_CODE>{escape(result_code)}</MNT_RESULT_CODE>"
        f"<MNT_SIGNATURE>{sig}</MNT_SIGNATURE>"
        f"{attributes_xml}"
        "</MNT_RESPONSE>"
    )
