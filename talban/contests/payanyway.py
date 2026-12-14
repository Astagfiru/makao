"""Интеграция онлайн-оплаты конкурсных заявок через Self.PayAnyWay (НКО «МОНЕТА»)."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import TYPE_CHECKING
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from django.conf import settings

if TYPE_CHECKING:
    from .models import ContestApplication

PAYANYWAY_PAY_URL = "https://www.payanyway.ru/assistant.htm"
PAYANYWAY_WIDGET_URL = "https://www.payanyway.ru/assistant.widget"


def _md5(raw: str) -> str:
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _safe_eq(expected: str, provided: str) -> bool:
    exp_b = expected.lower().encode("ascii")
    prov_b = (provided or "").strip().lower().encode("ascii", errors="ignore")
    if len(exp_b) != len(prov_b):
        return False
    return hmac.compare_digest(exp_b, prov_b)


def _clean_item_name(text: str) -> str:
    cleaned = re.sub(r'["\'<>\\&$#/«»]+', " ", text or "")
    cleaned = cleaned.replace("]]>", " ")
    return re.sub(r"\s+", " ", cleaned).strip()[:120]


def build_payment_fields(application: ContestApplication, *, site_url: str) -> dict[str, str]:
    """Возвращает поля HTML POST-формы для перехода на платёжную форму PayAnyWay (MONETA.Assistant)."""
    mnt_id = settings.PAYANYWAY_MNT_ID
    tx_id = application.public_number
    amount = f"{application.fee_amount:.2f}"
    currency = "RUB"
    test_mode = "1" if settings.PAYANYWAY_TEST_MODE else "0"
    description = _clean_item_name(
        f"Оргвзнос за конкурс {application.contest.title_ru}, заявка {application.public_number}"
    )[:100]
    signature = _md5(
        mnt_id
        + tx_id
        + amount
        + currency
        + test_mode
        + settings.PAYANYWAY_INTEGRITY_CODE
    )

    base_url = site_url.rstrip("/")
    return {
        "MNT_ID": mnt_id,
        "MNT_TRANSACTION_ID": tx_id,
        "MNT_AMOUNT": amount,
        "MNT_CURRENCY_CODE": currency,
        "MNT_TEST_MODE": test_mode,
        "MNT_DESCRIPTION": description,
        "MNT_SIGNATURE": signature,
        "MNT_SUCCESS_URL": f"{base_url}/konkursy/payanyway/success/",
        "MNT_FAIL_URL": f"{base_url}/konkursy/payanyway/fail/",
        "MNT_INPROGRESS_URL": f"{base_url}/konkursy/payanyway/success/",
        "MNT_RETURN_URL": f"{base_url}/konkursy/",
        # Both methods must also be enabled in the PayAnyWay merchant account.
        "paymentSystem.limitIds": "card,sbpc2b",
        "moneta.locale": "ru",
    }


def build_payment_widget_url(application: ContestApplication, *, site_url: str) -> str:
    """Собирает подписанный URL виджета MONETA.Assistant для iframe."""
    fields = build_payment_fields(application, site_url=site_url)
    for key in ("MNT_SUCCESS_URL", "MNT_FAIL_URL", "MNT_INPROGRESS_URL"):
        fields[key] += "?embedded=1"
    return f"{PAYANYWAY_WIDGET_URL}?{urlencode(fields)}"


def match_pay_signature(params) -> str | None:
    """Проверяет MNT_SIGNATURE входящего Pay/Check URL и возвращает имя совпавшего варианта (или None)."""
    code = settings.PAYANYWAY_INTEGRITY_CODE
    mnt_id = (params.get("MNT_ID") or "").strip()
    tx_id = params.get("MNT_TRANSACTION_ID") or ""
    provided = (params.get("MNT_SIGNATURE") or "").strip()
    if not code or not mnt_id or mnt_id != settings.PAYANYWAY_MNT_ID or not tx_id or not provided:
        return None

    cmd = params.get("MNT_COMMAND") or ""
    op_id = params.get("MNT_OPERATION_ID") or ""
    amount = params.get("MNT_AMOUNT") or ""
    currency = params.get("MNT_CURRENCY_CODE") or ""
    raw_sub = params.get("MNT_SUBSCRIBER_ID") or ""
    raw_tm = params.get("MNT_TEST_MODE")
    cfg_tm = "1" if settings.PAYANYWAY_TEST_MODE else "0"

    tm_candidates: list[tuple[str, str]] = []
    if raw_tm is not None:
        tm_candidates.append((f"tm={raw_tm!r}", raw_tm))
        if raw_tm == "":
            tm_candidates.append((f"tm=cfg({cfg_tm})", cfg_tm))
    else:
        # PayAnyWay / Moneta в боевом режиме может опускать MNT_TEST_MODE в параметрах, но включать "0" в хеш
        tm_candidates.append((f"tm=cfg({cfg_tm})", cfg_tm))
        tm_candidates.append(("tm=''", ""))

    sub_candidates: list[tuple[str, str]] = [("sub=raw", raw_sub)]
    if raw_sub:
        sub_candidates.append(("sub=''", ""))

    cmd_candidates: list[tuple[str, str]] = [("cmd=raw", cmd)]
    if cmd:
        cmd_candidates.append(("cmd=''", ""))

    algos = [("md5", _md5)]
    if len(provided) == 64:
        algos.append(("sha256", lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()))

    for algo_name, hasher in algos:
        for cmd_label, cmd_val in cmd_candidates:
            for sub_label, sub_val in sub_candidates:
                for tm_label, tm_val in tm_candidates:
                    expected = hasher(
                        cmd_val
                        + mnt_id
                        + tx_id
                        + op_id
                        + amount
                        + currency
                        + sub_val
                        + tm_val
                        + code
                    )
                    if _safe_eq(expected, provided):
                        return f"{algo_name}({cmd_label},{sub_label},{tm_label})"
    return None


def check_pay_signature(params) -> bool:
    """Проверяет подпись MNT_SIGNATURE входящего запроса Pay URL от PayAnyWay."""
    return match_pay_signature(params) is not None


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
        customer_email = (application.applicant_email or "").strip()
        attr_parts = [
            f"<ATTRIBUTE><KEY>INVENTORY</KEY><VALUE>{escape(inventory)}</VALUE></ATTRIBUTE>",
        ]
        if customer_email:
            attr_parts.append(
                f"<ATTRIBUTE><KEY>CUSTOMER</KEY><VALUE>{escape(customer_email)}</VALUE></ATTRIBUTE>"
            )
        attributes_xml = "<MNT_ATTRIBUTES>" + "".join(attr_parts) + "</MNT_ATTRIBUTES>"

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
