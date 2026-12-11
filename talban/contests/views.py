import hashlib
import json
import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.throttle import client_ip, client_network

from .forms import ContestApplicationForm
from .models import ConsentLog, Contest, ContestApplication
from .payanyway import (
    PAYANYWAY_PAY_URL,
    build_payment_fields as build_payanyway_fields,
    build_xml_response,
    match_pay_signature,
)
from .robokassa import (
    ROBOKASSA_PAY_URL,
    build_payment_fields as build_robokassa_fields,
    check_result_signature,
    check_success_signature,
)

logger = logging.getLogger(__name__)

APPLICATION_RATE_LIMIT = 10
APPLICATION_RATE_WINDOW = 3600
SESSION_SUCCESS_KEY = "last_contest_application"

DOCUMENTS = {
    "politika-pdn": "contests/documents/politika-pdn.html",
    "oferta": "contests/documents/oferta.html",
    "soglasie-pdn": "contests/documents/soglasie-pdn.html",
    "soglasie-rasprostranenie": "contests/documents/soglasie-rasprostranenie.html",
}


def _rate_key(request: HttpRequest) -> str:
    digest = hashlib.sha256(f"{settings.SECRET_KEY}:contest:{client_network(request)}".encode()).hexdigest()[:32]
    return f"contest-submit:{digest}"


def _take_submission_slot(request: HttpRequest) -> bool:
    key = _rate_key(request)
    count = cache.get(key, 0)
    if count >= APPLICATION_RATE_LIMIT:
        return False
    cache.set(key, count + 1, timeout=APPLICATION_RATE_WINDOW)
    return True


def _payment_context(application: ContestApplication | None) -> dict[str, object]:
    if (
        application is None
        or application.payment_status != ContestApplication.STATUS_PENDING
        or application.fee_amount <= 0
    ):
        return {}
    if settings.PAYANYWAY_ENABLED:
        return {
            "pay_url": PAYANYWAY_PAY_URL,
            "pay_fields": build_payanyway_fields(application, site_url=settings.SITE_URL),
            "pay_is_test": settings.PAYANYWAY_TEST_MODE,
            "pay_provider": "PayAnyWay",
        }
    if settings.ROBOKASSA_ENABLED:
        return {
            "pay_url": ROBOKASSA_PAY_URL,
            "pay_fields": build_robokassa_fields(application),
            "pay_is_test": settings.ROBOKASSA_IS_TEST,
            "pay_provider": "Robokassa",
        }
    return {}


@never_cache
@require_http_methods(["GET", "POST"])
def contest_list(request: HttpRequest) -> HttpResponse:
    contests = Contest.objects.published().prefetch_related("nominations")
    lang = request.ui_lang
    rate_limited = False

    if request.method == "POST":
        form = ContestApplicationForm(request.POST, request.FILES, lang=lang)
        if not _take_submission_slot(request):
            rate_limited = True
            form.add_error(None, "Слишком много отправок заявок за короткое время. Попробуйте позже.")
        elif form.is_valid():
            data = form.cleaned_data
            contest = data["contest"]
            nomination = data["nomination"]
            uploaded = data["work_file"]
            original_name = Path(uploaded.name or "").name[:255]

            with transaction.atomic():
                application = ContestApplication.objects.create(
                    contest=contest,
                    nomination=nomination,
                    applicant_type=data["applicant_type"],
                    applicant_full_name=data["applicant_full_name"].strip(),
                    applicant_phone=data["applicant_phone"],
                    applicant_email=data["applicant_email"].strip(),
                    locality=data["locality"].strip(),
                    participant_full_name=data["participant_full_name"].strip(),
                    participant_age_or_birth=data["participant_age_or_birth"].strip(),
                    study_or_work_place=data["study_or_work_place"].strip(),
                    supervisor_name=data["supervisor_name"].strip(),
                    work_title=data["work_title"].strip(),
                    work_file=uploaded,
                    original_filename=original_name,
                    payment_method=(
                        ContestApplication.PAYMENT_PAYANYWAY
                        if settings.PAYANYWAY_ENABLED
                        else ContestApplication.PAYMENT_ROBOKASSA
                    ),
                    fee_amount=contest.fee,
                )
                ConsentLog.objects.create(
                    application=application,
                    submitted_at=timezone.now(),
                    ip_address=client_ip(request) or None,
                    consent_personal_data=bool(data["consent_personal_data"]),
                    consent_dissemination=bool(data["consent_dissemination"]),
                    consent_news=bool(data["consent_news"]),
                    policy_version=settings.CONTEST_POLICY_VERSION,
                    ui_lang=lang,
                )

            # Логируем только обезличенный номер заявки (без ФИО, телефонов и e-mail).
            logger.info("Принята конкурсная заявка %s", application.public_number)

            request.session[SESSION_SUCCESS_KEY] = {
                "application_id": application.pk,
                "public_number": application.public_number,
                "contest_title": contest.title(lang),
                "nomination_name": nomination.name(lang) if nomination else "",
                "payment_method": application.payment_method,
                "fee_display": f"{contest.fee:.0f}",
            }
            if (settings.PAYANYWAY_ENABLED or settings.ROBOKASSA_ENABLED) and contest.fee > 0:
                return HttpResponseRedirect(reverse("contests:payment_redirect"))
            return HttpResponseRedirect(reverse("contests:success"))
    else:
        form = ContestApplicationForm(lang=lang)

    return render(
        request,
        "contests/list.html",
        {
            "contests": contests,
            "form": form,
            "rate_limited": rate_limited,
        },
    )


@never_cache
@require_safe
def payment_redirect(request: HttpRequest) -> HttpResponse:
    """Промежуточная страница с авто-отправкой POST-формы на платёжный шлюз."""
    summary = request.session.get(SESSION_SUCCESS_KEY)
    if not summary:
        return HttpResponseRedirect(reverse("contests:list"))
    app_id = summary.get("application_id")
    application = (
        ContestApplication.objects.select_related("contest").filter(pk=app_id).first()
        if app_id
        else None
    )
    if application is None:
        return HttpResponseRedirect(reverse("contests:list"))
    if (
        application.payment_status != ContestApplication.STATUS_PENDING
        or application.fee_amount <= 0
        or not (settings.PAYANYWAY_ENABLED or settings.ROBOKASSA_ENABLED)
    ):
        return HttpResponseRedirect(reverse("contests:success"))
    context: dict[str, object] = {
        "summary": summary,
        "application": application,
        **_payment_context(application),
    }
    return render(request, "contests/redirect_to_payment.html", context)


@never_cache
@require_safe
def application_success(request: HttpRequest) -> HttpResponse:
    summary = request.session.get(SESSION_SUCCESS_KEY)
    if not summary:
        return HttpResponseRedirect(reverse("contests:list"))
    application = None
    app_id = summary.get("application_id")
    if app_id:
        application = ContestApplication.objects.select_related("contest").filter(pk=app_id).first()
    context: dict[str, object] = {
        "summary": summary,
        "application": application,
        "payment_enabled": settings.PAYANYWAY_ENABLED or settings.ROBOKASSA_ENABLED,
    }
    context.update(_payment_context(application))
    return render(request, "contests/success.html", context)


def _extract_payanyway_params(request: HttpRequest) -> dict[str, str]:
    """Собирает параметры PayAnyWay из query string, POST-формы и JSON-тела (если есть)."""
    params: dict[str, str] = {}
    for k, v in request.GET.items():
        params[k] = v
    for k, v in request.POST.items():
        params[k] = v
    content_type = (request.META.get("CONTENT_TYPE") or "").lower()
    if content_type.startswith("application/json") and request.body:
        try:
            body_json = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            body_json = None
        if isinstance(body_json, dict):
            for k, v in body_json.items():
                params[str(k)] = "" if v is None else str(v)
    return params


@csrf_exempt
@require_http_methods(["GET", "POST"])
def payanyway_pay(request: HttpRequest) -> HttpResponse:
    """Pay URL для Self.PayAnyWay: проверяет подпись, отмечает оплату и отдаёт XML с чеком НПД."""
    params = _extract_payanyway_params(request)
    if not params:
        # Health-check / проверка доступности Pay URL из кабинета PayAnyWay
        return HttpResponse("OK", content_type="text/plain; charset=utf-8")

    mnt_id = (params.get("MNT_ID") or "").strip()
    tx_id = (params.get("MNT_TRANSACTION_ID") or "").strip()
    cmd = (params.get("MNT_COMMAND") or "").strip().upper()
    op_id = (params.get("MNT_OPERATION_ID") or "").strip()

    sig_variant = match_pay_signature(params) if settings.PAYANYWAY_ENABLED else None
    if sig_variant is None:
        provided = (params.get("MNT_SIGNATURE") or "").strip()
        logger.warning(
            "PayAnyWay Pay URL: неверная подпись или выключен шлюз "
            "(enabled=%s method=%s keys=%s mnt_id=%s tx=%s op=%s amount=%s cur=%s tm=%r cmd=%r has_sub=%s sig_len=%d sig_head=%s)",
            settings.PAYANYWAY_ENABLED,
            request.method,
            sorted(params.keys()),
            mnt_id,
            tx_id,
            op_id,
            params.get("MNT_AMOUNT", ""),
            params.get("MNT_CURRENCY_CODE", ""),
            params.get("MNT_TEST_MODE"),
            params.get("MNT_COMMAND"),
            bool(params.get("MNT_SUBSCRIBER_ID")),
            len(provided),
            provided[:8],
        )
        return HttpResponse(
            build_xml_response("500", mnt_id or settings.PAYANYWAY_MNT_ID, tx_id),
            content_type="application/xml; charset=utf-8",
        )

    if cmd == "CHECK":
        application = ContestApplication.objects.select_related("contest").filter(public_number=tx_id).first()
        if application is None:
            return HttpResponse(
                build_xml_response("500", mnt_id, tx_id),
                content_type="application/xml; charset=utf-8",
            )
        code = "200" if application.payment_status == ContestApplication.STATUS_PAID else "402"
        logger.info("PayAnyWay Check URL (%s): tx=%s -> %s", sig_variant, tx_id, code)
        return HttpResponse(
            build_xml_response(
                code,
                mnt_id,
                tx_id,
                application=application if code == "200" else None,
            ),
            content_type="application/xml; charset=utf-8",
        )

    try:
        paid_sum = Decimal((params.get("MNT_AMOUNT") or "").strip())
    except InvalidOperation:
        logger.warning("PayAnyWay Pay URL: некорректная сумма %r для tx=%s", params.get("MNT_AMOUNT"), tx_id)
        return HttpResponse(
            build_xml_response("500", mnt_id, tx_id),
            content_type="application/xml; charset=utf-8",
        )

    with transaction.atomic():
        application = ContestApplication.objects.select_for_update().select_related("contest").filter(
            public_number=tx_id
        ).first()
        if application is None:
            logger.warning("PayAnyWay Pay URL: заявка %s не найдена", tx_id)
            return HttpResponse(
                build_xml_response("500", mnt_id, tx_id),
                content_type="application/xml; charset=utf-8",
            )
        if paid_sum != Decimal(f"{application.fee_amount:.2f}"):
            logger.warning(
                "PayAnyWay Pay URL: несовпадение суммы для %s (пришло %s, ожидалось %.2f)",
                application.public_number,
                paid_sum,
                application.fee_amount,
            )
            return HttpResponse(
                build_xml_response("500", mnt_id, tx_id),
                content_type="application/xml; charset=utf-8",
            )

        if application.payment_status == ContestApplication.STATUS_PENDING:
            application.payment_status = ContestApplication.STATUS_PAID
            application.moy_nalog_receipt_issued = True
            application.paid_at = timezone.now()
            application.robokassa_payment_method = "PayAnyWay"
            application.save(update_fields=[
                "payment_status",
                "moy_nalog_receipt_issued",
                "paid_at",
                "robokassa_payment_method",
            ])
            logger.info(
                "Оплачена конкурсная заявка %s (PayAnyWay, op=%s, sig=%s)",
                application.public_number,
                op_id,
                sig_variant,
            )
        else:
            logger.info(
                "PayAnyWay Pay URL: повторное уведомление для уже оплаченной %s (op=%s, sig=%s)",
                application.public_number,
                op_id,
                sig_variant,
            )

    return HttpResponse(
        build_xml_response("200", mnt_id, tx_id, application=application),
        content_type="application/xml; charset=utf-8",
    )


@never_cache
@require_safe
def payanyway_success(request: HttpRequest) -> HttpResponse:
    """Страница возврата после успешной оплаты в PayAnyWay."""
    tx_id = (request.GET.get("MNT_TRANSACTION_ID") or "").strip()
    application = None
    if tx_id:
        application = ContestApplication.objects.select_related("contest", "nomination").filter(
            public_number=tx_id
        ).first()
    if application is None:
        summary = request.session.get(SESSION_SUCCESS_KEY) or {}
        app_id = summary.get("application_id")
        if app_id:
            application = ContestApplication.objects.select_related("contest", "nomination").filter(pk=app_id).first()
    return render(
        request,
        "contests/payment_success.html",
        {
            "application": application,
            "pay_provider": "PayAnyWay",
        },
    )


@never_cache
@require_safe
def payanyway_fail(request: HttpRequest) -> HttpResponse:
    """Страница возврата при отказе или ошибке оплаты в PayAnyWay."""
    summary = request.session.get(SESSION_SUCCESS_KEY) or {}
    tx_id = (request.GET.get("MNT_TRANSACTION_ID") or "").strip()
    application = None
    if tx_id and summary.get("public_number") == tx_id:
        application = ContestApplication.objects.select_related("contest", "nomination").filter(
            public_number=tx_id
        ).first()
    elif summary.get("application_id"):
        application = ContestApplication.objects.select_related("contest", "nomination").filter(
            pk=summary["application_id"]
        ).first()
    context: dict[str, object] = {
        "application": application,
        "payment_enabled": settings.PAYANYWAY_ENABLED or settings.ROBOKASSA_ENABLED,
    }
    context.update(_payment_context(application))
    return render(request, "contests/payment_fail.html", context)


@csrf_exempt
@require_POST
def robokassa_result(request: HttpRequest) -> HttpResponse:
    """Серверное уведомление ResultURL от Robokassa (POST). Единственный источник истины об оплате."""
    if not settings.ROBOKASSA_ENABLED:
        return HttpResponseBadRequest("payment disabled")

    out_sum = request.POST.get("OutSum", "")
    inv_id = request.POST.get("InvId", "")
    signature = request.POST.get("SignatureValue", "")

    if not check_result_signature(out_sum, inv_id, signature):
        logger.warning("Robokassa ResultURL: неверная подпись для InvId=%s", inv_id)
        return HttpResponseBadRequest("bad signature")

    if not inv_id.isdigit():
        return HttpResponseBadRequest("bad invoice id")

    try:
        paid_sum = Decimal(out_sum)
    except InvalidOperation:
        return HttpResponseBadRequest("bad sum")

    with transaction.atomic():
        application = ContestApplication.objects.select_for_update().filter(pk=int(inv_id)).first()
        if application is None:
            return HttpResponseBadRequest("unknown invoice")

        if paid_sum != Decimal(f"{application.fee_amount:.2f}"):
            logger.warning(
                "Robokassa ResultURL: несовпадение суммы по заявке %s (InvId=%s)",
                application.public_number,
                inv_id,
            )
            return HttpResponseBadRequest("sum mismatch")

        if application.payment_status == ContestApplication.STATUS_PENDING:
            application.payment_status = ContestApplication.STATUS_PAID
            application.moy_nalog_receipt_issued = True
            application.paid_at = timezone.now()
            fee_raw = (request.POST.get("Fee") or "").strip()
            if fee_raw:
                try:
                    application.robokassa_fee = Decimal(fee_raw)
                except InvalidOperation:
                    pass
            method_raw = (request.POST.get("PaymentMethod") or "").strip()
            if method_raw:
                application.robokassa_payment_method = method_raw[:64]
            application.save(update_fields=[
                "payment_status",
                "moy_nalog_receipt_issued",
                "paid_at",
                "robokassa_fee",
                "robokassa_payment_method",
            ])
            logger.info("Оплачена конкурсная заявка %s (InvId=%s)", application.public_number, inv_id)

    return HttpResponse(f"OK{inv_id}", content_type="text/plain")


@never_cache
@require_safe
def robokassa_success(request: HttpRequest) -> HttpResponse:
    """Страница возврата пользователя после успешной оплаты (SuccessURL, GET)."""
    out_sum = request.GET.get("OutSum", "")
    inv_id = request.GET.get("InvId", "")
    signature = request.GET.get("SignatureValue", "")

    application = None
    valid_sig = bool(out_sum and inv_id and check_success_signature(out_sum, inv_id, signature))
    if valid_sig and inv_id.isdigit():
        application = ContestApplication.objects.select_related("contest", "nomination").filter(pk=int(inv_id)).first()

    if application is None:
        summary = request.session.get(SESSION_SUCCESS_KEY) or {}
        app_id = summary.get("application_id")
        if app_id:
            application = ContestApplication.objects.select_related("contest", "nomination").filter(pk=app_id).first()

    return render(
        request,
        "contests/payment_success.html",
        {
            "application": application,
            "signature_valid": valid_sig,
        },
    )


@never_cache
@require_safe
def robokassa_fail(request: HttpRequest) -> HttpResponse:
    """Страница возврата пользователя при отказе или ошибке оплаты (FailURL, GET)."""
    summary = request.session.get(SESSION_SUCCESS_KEY) or {}
    application = None
    inv_id = request.GET.get("InvId", "")
    if inv_id.isdigit() and summary.get("application_id") == int(inv_id):
        application = ContestApplication.objects.select_related("contest", "nomination").filter(pk=int(inv_id)).first()
    elif summary.get("application_id"):
        application = ContestApplication.objects.select_related("contest", "nomination").filter(
            pk=summary["application_id"]
        ).first()

    context: dict[str, object] = {
        "application": application,
        "payment_enabled": settings.PAYANYWAY_ENABLED or settings.ROBOKASSA_ENABLED,
    }
    context.update(_payment_context(application))
    return render(request, "contests/payment_fail.html", context)


@require_safe
def documents(request: HttpRequest) -> HttpResponse:
    return render(request, "contests/documents.html")


@require_safe
def document_detail(request: HttpRequest, document: str) -> HttpResponse:
    template = DOCUMENTS.get(document)
    if not template:
        raise Http404("Документ не найден")
    return render(request, template, {"current_document": document})
