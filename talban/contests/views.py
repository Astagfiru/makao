import hashlib
import json
import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.throttle import client_ip, client_network

from .forms import ContestApplicationForm
from .models import ConsentLog, Contest, ContestApplication
from .mailers import send_application_confirmation
from .payment_processing import queue_award_package_for_paid_application, verify_and_mark_yookassa_payment
from .yookassa import YooKassaError, create_or_reuse_payment
from .payanyway import (
    PAYANYWAY_PAY_URL,
    build_payment_fields as build_payanyway_fields,
    build_payment_widget_url,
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

APPLICATION_RATE_LIMIT = 40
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


def _active_payment_provider() -> str:
    provider = settings.PAYMENT_PROVIDER
    if provider == "yookassa" and settings.YOOKASSA_ENABLED:
        return provider
    if provider == "payanyway" and settings.PAYANYWAY_ENABLED:
        return provider
    if provider == "robokassa" and settings.ROBOKASSA_ENABLED:
        return provider
    return ""


def _application_payment_provider(application: ContestApplication) -> str:
    if application.payment_method == ContestApplication.PAYMENT_YOOKASSA and settings.YOOKASSA_ENABLED:
        return "yookassa"
    if application.payment_method == ContestApplication.PAYMENT_PAYANYWAY and settings.PAYANYWAY_ENABLED:
        return "payanyway"
    if application.payment_method == ContestApplication.PAYMENT_ROBOKASSA and settings.ROBOKASSA_ENABLED:
        return "robokassa"
    return _active_payment_provider()


def _payment_context(application: ContestApplication | None) -> dict[str, object]:
    if (
        application is None
        or application.payment_status != ContestApplication.STATUS_PENDING
        or application.fee_amount <= 0
    ):
        return {}
    provider = _application_payment_provider(application)
    if provider == "yookassa":
        return {"pay_provider": "YooKassa", "pay_is_test": False}
    if provider == "payanyway":
        return {
            "pay_url": PAYANYWAY_PAY_URL,
            "pay_fields": build_payanyway_fields(application, site_url=settings.SITE_URL),
            "pay_is_test": settings.PAYANYWAY_TEST_MODE,
            "pay_provider": "PayAnyWay",
        }
    if provider == "robokassa":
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
    ajax_upload = request.headers.get("X-Requested-With") == "XMLHttpRequest"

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
            payment_provider = _active_payment_provider()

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
                    payment_method={
                        "yookassa": ContestApplication.PAYMENT_YOOKASSA,
                        "payanyway": ContestApplication.PAYMENT_PAYANYWAY,
                        "robokassa": ContestApplication.PAYMENT_ROBOKASSA,
                    }.get(payment_provider, ""),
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

            if settings.EMAIL_ENABLED and application.applicant_email:
                try:
                    send_application_confirmation(application)
                    logger.info("Application confirmation email sent for %s", application.public_number)
                except Exception:
                    logger.exception("Application confirmation email failed for %s", application.public_number)

            request.session[SESSION_SUCCESS_KEY] = {
                "application_id": application.pk,
                "public_number": application.public_number,
                "contest_title": contest.title(lang),
                "nomination_name": nomination.name(lang) if nomination else "",
                "payment_method": application.payment_method,
                "fee_display": f"{contest.fee:.0f}",
            }
            if payment_provider and contest.fee > 0:
                next_url = reverse("contests:payment_redirect")
            else:
                next_url = reverse("contests:success")
            if ajax_upload:
                if payment_provider == "yookassa" and application.fee_amount > 0:
                    try:
                        _, confirmation_url = create_or_reuse_payment(application.pk)
                    except YooKassaError:
                        logger.warning("YooKassa checkout creation deferred for application %s", application.public_number)
                        # The application is already saved. Continue to the
                        # same-site retry page; never invite a duplicate form POST.
                        return JsonResponse({"ok": True, "redirect": next_url})
                    return JsonResponse({"ok": True, "redirect": confirmation_url})
                if payment_provider == "payanyway" and application.fee_amount > 0:
                    payment = _payment_context(application)
                    return JsonResponse({
                        "ok": True,
                        "payment_widget_url": build_payment_widget_url(application, site_url=settings.SITE_URL),
                        "payment_action": payment["pay_url"],
                        "payment_fields": payment["pay_fields"],
                        "summary": request.session[SESSION_SUCCESS_KEY],
                    })
                return JsonResponse({"ok": True, "redirect": next_url})
            return HttpResponseRedirect(next_url)
    else:
        form = ContestApplicationForm(lang=lang)

    if ajax_upload:
        errors = {
            field: [item["message"] for item in entries]
            for field, entries in form.errors.get_json_data().items()
        }
        return JsonResponse({"ok": False, "errors": errors}, status=429 if rate_limited else 400)

    return render(
        request,
        "contests/list.html",
        {
            "contests": contests,
            "form": form,
            "rate_limited": rate_limited,
            "payment_provider": _active_payment_provider(),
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
        or not _application_payment_provider(application)
    ):
        return HttpResponseRedirect(reverse("contests:success"))
    if _application_payment_provider(application) == "yookassa":
        try:
            _, confirmation_url = create_or_reuse_payment(application.pk)
        except YooKassaError:
            logger.warning("YooKassa checkout creation deferred for application %s", application.public_number)
            return render(request, "contests/yookassa_checkout_error.html", {"application": application}, status=503)
        return HttpResponseRedirect(confirmation_url)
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
        "payment_enabled": bool(_active_payment_provider()),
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

    newly_paid = False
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
            newly_paid = True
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

    if newly_paid:
        queue_award_package_for_paid_application(application.pk)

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
    embedded = request.GET.get("embedded") == "1"
    response = render(
        request,
        "contests/payment_result_embedded.html" if embedded else "contests/payment_success.html",
        {
            "application": application,
            "pay_provider": "PayAnyWay",
            "embedded": embedded,
            "paid": True,
        },
    )
    if embedded:
        # XFrameOptionsMiddleware normally applies DENY site-wide. Only this
        # payment return page may be framed, and CSP still limits it to self.
        response.xframe_options_exempt = True
    return response


@never_cache
@require_safe
def payanyway_fail(request: HttpRequest) -> HttpResponse:
    """Страница возврата при отказе или ошибке оплаты в PayAnyWay."""
    summary = request.session.get(SESSION_SUCCESS_KEY) or {}
    tx_id = (request.GET.get("MNT_TRANSACTION_ID") or "").strip()
    application = None
    if tx_id:
        application = ContestApplication.objects.select_related("contest", "nomination").filter(
            public_number=tx_id
        ).first()
    elif summary.get("application_id"):
        application = ContestApplication.objects.select_related("contest", "nomination").filter(
            pk=summary["application_id"]
        ).first()
    context: dict[str, object] = {
        "application": application,
        "payment_enabled": bool(_active_payment_provider()),
    }
    context.update(_payment_context(application))
    embedded = request.GET.get("embedded") == "1"
    if embedded:
        response = render(
            request,
            "contests/payment_result_embedded.html",
            {**context, "embedded": True, "paid": False},
        )
        response.xframe_options_exempt = True
        return response
    return render(request, "contests/payment_fail.html", context)


def _is_publication_yookassa_event(event: str, obj: dict) -> bool:
    """Determine whether a YooKassa webhook object belongs to a paid article publication."""
    from publications.models import ArticleSubmission

    metadata = obj.get("metadata") if isinstance(obj, dict) else None
    if isinstance(metadata, dict) and metadata.get("kind") == "article_publication":
        return True
    obj_id = str(obj.get("id") or "")
    if event == "refund.succeeded":
        payment_id = str(obj.get("payment_id") or "")
        if payment_id and ArticleSubmission.objects.filter(yookassa_payment_id=payment_id).exists():
            return True
    elif obj_id and ArticleSubmission.objects.filter(yookassa_payment_id=obj_id).exists():
        return True
    return False


def _is_course_yookassa_event(event: str, obj: dict) -> bool:
    from courses.models import CourseEnrollment

    metadata = obj.get("metadata") if isinstance(obj, dict) else None
    if isinstance(metadata, dict) and metadata.get("kind") == "course_enrollment":
        return True
    obj_id = str(obj.get("id") or "")
    if event == "refund.succeeded":
        payment_id = str(obj.get("payment_id") or "")
        if payment_id and CourseEnrollment.objects.filter(yookassa_payment_id=payment_id).exists():
            return True
    elif obj_id and CourseEnrollment.objects.filter(yookassa_payment_id=obj_id).exists():
        return True
    return False


@csrf_exempt
@require_POST
def yookassa_webhook(request: HttpRequest) -> HttpResponse:
    """Verify provider events by fetching the authoritative payment object."""
    if not settings.YOOKASSA_ENABLED:
        return HttpResponse(status=503)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponseBadRequest("invalid payload")
    if not isinstance(payload, dict):
        return HttpResponseBadRequest("invalid payload")
    event = payload.get("event")
    if event not in {"payment.succeeded", "payment.waiting_for_capture", "payment.canceled", "refund.succeeded"}:
        return HttpResponse(status=200)
    payment = payload.get("object") or {}
    payment_id = payment.get("id") if isinstance(payment, dict) else None
    if not isinstance(payment_id, str) or not payment_id:
        return HttpResponseBadRequest("missing payment id")
    try:
        if _is_course_yookassa_event(event, payment):
            if event == "payment.succeeded":
                from courses.payments import verify_and_mark_enrollment_payment

                verify_and_mark_enrollment_payment(payment_id)
        elif _is_publication_yookassa_event(event, payment):
            from publications.payments import (
                record_submission_non_success_event,
                verify_and_mark_submission_payment,
            )

            if event == "payment.succeeded":
                verify_and_mark_submission_payment(payment_id)
            else:
                record_submission_non_success_event(event, payment)
        elif event == "payment.succeeded":
            verify_and_mark_yookassa_payment(payment_id)
        else:
            from .payment_processing import record_yookassa_non_success_event
            record_yookassa_non_success_event(event, payment)
    except YooKassaError as exc:
        logger.warning("YooKassa webhook verification deferred (status=%s)", exc.status_code)
        # 5xx means YooKassa should retry; an invalid/mismatched payment should
        # be rejected without exposing the provider response or customer data.
        if exc.status_code is None or exc.status_code >= 500:
            return HttpResponse(status=503)
        return HttpResponseBadRequest("payment verification failed")
    return HttpResponse(status=200)


@never_cache
@require_safe
def yookassa_return(request: HttpRequest) -> HttpResponse:
    public_number = (request.GET.get("application") or "").strip()
    application = ContestApplication.objects.select_related("contest", "nomination").filter(
        public_number=public_number,
        payment_method=ContestApplication.PAYMENT_YOOKASSA,
    ).first()
    if application is None:
        raise Http404
    verification_pending = False
    if application.yookassa_payment_id and application.payment_status == ContestApplication.STATUS_PENDING:
        try:
            application = verify_and_mark_yookassa_payment(application.yookassa_payment_id)
        except YooKassaError:
            verification_pending = True
            application.refresh_from_db()
    return render(
        request,
        "contests/yookassa_return.html",
        {"application": application, "verification_pending": verification_pending},
    )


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

    newly_paid = False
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
            newly_paid = True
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

    if newly_paid:
        queue_award_package_for_paid_application(application.pk)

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
        "payment_enabled": bool(_active_payment_provider()),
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
