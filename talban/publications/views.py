"""Views for pay-first paid article publications and Magic Link workspace."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from core.html import clean_html
from core.text import plain_text
from core.throttle import client_ip
from core.yookassa import YooKassaError

from .forms import DraftEditForm, StartPublicationForm, UploadDocumentForm
from .mailers import send_magic_link_email
from .models import ArticleSubmission, PublicationCertificate
from .moderation import run_algorithmic_moderation
from .payments import create_or_reuse_submission_payment, verify_and_mark_submission_payment
from .publisher import publish_submission

logger = logging.getLogger(__name__)

DRAFT_COOKIE_NAME = "talban_draft"
DRAFT_COOKIE_SALT = "publications.draft"
DRAFT_COOKIE_MAX_AGE = 90 * 24 * 60 * 60


def _no_index(response: HttpResponse) -> HttpResponse:
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


def _set_draft_cookie(response: HttpResponse, submission: ArticleSubmission) -> HttpResponse:
    signed = signing.dumps({"sid": submission.pk}, salt=DRAFT_COOKIE_SALT)
    response.set_cookie(
        DRAFT_COOKIE_NAME,
        signed,
        max_age=DRAFT_COOKIE_MAX_AGE,
        httponly=True,
        samesite="Lax",
        secure=not settings.DEBUG,
    )
    return response


def _get_submission_from_cookie(request: HttpRequest) -> ArticleSubmission | None:
    raw = request.COOKIES.get(DRAFT_COOKIE_NAME)
    if not raw:
        return None
    try:
        payload = signing.loads(raw, salt=DRAFT_COOKIE_SALT, max_age=DRAFT_COOKIE_MAX_AGE)
        sid = int(payload.get("sid", 0))
    except (signing.BadSignature, ValueError, TypeError):
        return None
    return ArticleSubmission.objects.select_related("rubric", "article").filter(pk=sid).first()


def _send_magic_link_email(request: HttpRequest, submission: ArticleSubmission, raw_token: str) -> None:
    if not settings.EMAIL_ENABLED or not submission.author_email:
        return
    magic_url = request.build_absolute_uri(reverse("publications:magic_link", args=[raw_token]))
    try:
        send_magic_link_email(submission, magic_url, payment_confirmed=submission.is_paid)
        submission.magic_link_sent_at = timezone.now()
        submission.save(update_fields=["magic_link_sent_at"])
    except Exception:
        logger.warning("Could not send Magic Link email for %s", submission.public_number)


@never_cache
def start(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = StartPublicationForm(request.POST, lang=request.ui_lang)
        if form.is_valid():
            now = timezone.now()
            author_email = form.cleaned_data["author_email"].strip()
            existing = None
            prev_sid = request.session.get("pub_submission_id")
            if prev_sid:
                existing = ArticleSubmission.objects.filter(
                    pk=prev_sid,
                    payment_status=ArticleSubmission.PAYMENT_PENDING,
                    status=ArticleSubmission.STATUS_AWAITING_PAYMENT,
                    created_at__gte=now - timedelta(hours=1),
                ).first()
            if existing is None:
                existing = (
                    ArticleSubmission.objects.filter(
                        author_email__iexact=author_email,
                        payment_status=ArticleSubmission.PAYMENT_PENDING,
                        status=ArticleSubmission.STATUS_AWAITING_PAYMENT,
                        created_at__gte=now - timedelta(hours=1),
                    )
                    .order_by("-created_at")
                    .first()
                )

            if existing is not None:
                submission = existing
                submission.author_full_name = form.cleaned_data["author_full_name"].strip()
                submission.author_phone = form.cleaned_data["author_phone"].strip()
                submission.author_email = author_email
                submission.author_position = (form.cleaned_data.get("author_position") or "").strip()
                submission.author_institution = (form.cleaned_data.get("author_institution") or "").strip()
                submission.rubric = form.cleaned_data["rubric"]
                submission.save(
                    update_fields=[
                        "author_full_name",
                        "author_phone",
                        "author_email",
                        "author_position",
                        "author_institution",
                        "rubric",
                    ]
                )
            else:
                raw_token, token_hash = ArticleSubmission.generate_token()
                submission = ArticleSubmission.objects.create(
                    access_token_hash=token_hash,
                    author_full_name=form.cleaned_data["author_full_name"].strip(),
                    author_phone=form.cleaned_data["author_phone"].strip(),
                    author_email=author_email,
                    author_position=(form.cleaned_data.get("author_position") or "").strip(),
                    author_institution=(form.cleaned_data.get("author_institution") or "").strip(),
                    rubric=form.cleaned_data["rubric"],
                    offer_accepted=True,
                    offer_accepted_at=now,
                    offer_version=settings.PUBLICATION_OFFER_VERSION,
                    consent_personal_data=True,
                    consent_dissemination=True,
                    consent_policy_version=settings.CONTEST_POLICY_VERSION,
                    consent_ip=client_ip(request),
                    consent_given_at=now,
                    fee_amount=settings.PUBLICATION_FEE_RUB,
                    status=ArticleSubmission.STATUS_AWAITING_PAYMENT,
                )
                _send_magic_link_email(request, submission, raw_token)
            request.session["pub_submission_id"] = submission.pk

            if settings.YOOKASSA_ENABLED:
                try:
                    _, confirmation_url = create_or_reuse_submission_payment(submission.pk)
                    response = HttpResponseRedirect(confirmation_url)
                    return _set_draft_cookie(response, submission)
                except YooKassaError:
                    logger.warning("YooKassa checkout failed for publication %s", submission.public_number)

            response = HttpResponseRedirect(reverse("publications:workspace"))
            return _set_draft_cookie(response, submission)
    else:
        form = StartPublicationForm(lang=request.ui_lang)

    return render(
        request,
        "publications/start.html",
        {
            "form": form,
            "fee_rub": settings.PUBLICATION_FEE_RUB,
            "yookassa_enabled": settings.YOOKASSA_ENABLED,
        },
    )


@require_safe
def offer(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "publications/offer.html",
        {
            "fee_rub": settings.PUBLICATION_FEE_RUB,
            "offer_version": settings.PUBLICATION_OFFER_VERSION,
        },
    )


@never_cache
@require_safe
def magic_link_entry(request: HttpRequest, token: str) -> HttpResponse:
    submission = ArticleSubmission.find_by_token(token)
    if submission is None:
        return _no_index(render(request, "publications/token_invalid.html", status=404))
    response = HttpResponseRedirect(reverse("publications:workspace"))
    _set_draft_cookie(response, submission)
    return _no_index(response)


@never_cache
@require_safe
def yookassa_return(request: HttpRequest) -> HttpResponse:
    public_number = (request.GET.get("submission") or "").strip()
    submission = ArticleSubmission.objects.select_related("rubric").filter(public_number=public_number).first()
    if submission is None:
        raise Http404
    verification_pending = False
    if submission.yookassa_payment_id and submission.payment_status == ArticleSubmission.PAYMENT_PENDING:
        try:
            submission = verify_and_mark_submission_payment(submission.yookassa_payment_id)
        except YooKassaError:
            verification_pending = True
            submission.refresh_from_db()
    response = render(
        request,
        "publications/yookassa_return.html",
        {"submission": submission, "verification_pending": verification_pending},
    )
    if request.session.get("pub_submission_id") == submission.pk:
        _set_draft_cookie(response, submission)
    return _no_index(response)


@never_cache
@require_safe
def workspace(request: HttpRequest) -> HttpResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None:
        return _no_index(render(request, "publications/token_invalid.html", status=403))

    upload_form = UploadDocumentForm(has_existing_cover=bool(submission.cover_image))
    edit_form = DraftEditForm(
        initial={
            "draft_title": submission.draft_title,
            "draft_lead": submission.draft_lead,
            "rubric": submission.rubric_id,
            "draft_html": submission.draft_html,
        }
    )
    certificate = getattr(submission, "certificate", None)
    return _no_index(
        render(
            request,
            "publications/workspace.html",
            {
                "submission": submission,
                "upload_form": upload_form,
                "edit_form": edit_form,
                "preview_html": clean_html(submission.draft_html) if submission.draft_html else "",
                "certificate": certificate,
                "fee_rub": submission.fee_amount,
                "yookassa_enabled": settings.YOOKASSA_ENABLED,
            },
        )
    )


@never_cache
@require_POST
def start_payment(request: HttpRequest) -> HttpResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None:
        return _no_index(render(request, "publications/token_invalid.html", status=403))
    if submission.is_paid:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))
    if not settings.YOOKASSA_ENABLED:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))
    try:
        _, confirmation_url = create_or_reuse_submission_payment(submission.pk)
        return _no_index(HttpResponseRedirect(confirmation_url))
    except YooKassaError:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))


@never_cache
@require_POST
def upload_document(request: HttpRequest) -> HttpResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None:
        return _no_index(render(request, "publications/token_invalid.html", status=403))
    if not submission.is_paid:
        return _no_index(HttpResponseForbidden("Сначала необходимо оплатить публикацию."))
    if submission.status in {ArticleSubmission.STATUS_PUBLISHED, ArticleSubmission.STATUS_REJECTED_FINAL}:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))

    form = UploadDocumentForm(request.POST, request.FILES, has_existing_cover=bool(submission.cover_image))
    if not form.is_valid():
        return _no_index(
            render(
                request,
                "publications/workspace.html",
                {
                    "submission": submission,
                    "upload_form": form,
                    "edit_form": DraftEditForm(),
                    "preview_html": clean_html(submission.draft_html) if submission.draft_html else "",
                    "certificate": getattr(submission, "certificate", None),
                    "fee_rub": submission.fee_amount,
                    "yookassa_enabled": settings.YOOKASSA_ENABLED,
                },
                status=400,
            )
        )

    uploaded = form.cleaned_data.get("source_file")
    cover_file = form.cleaned_data.get("cover_image")
    manual_title = (form.cleaned_data.get("manual_title") or "").strip()
    manual_text = (form.cleaned_data.get("manual_text") or "").strip()

    update_fields = [
        "source_file",
        "source_filename",
        "draft_title",
        "draft_html",
        "status",
        "processing_retry_at",
        "processing_error",
        "moderation_summary",
    ]
    if cover_file:
        submission.cover_image = cover_file
        update_fields.append("cover_image")

    if uploaded:
        submission.source_file = uploaded
        submission.source_filename = uploaded.name[:255]
        submission.draft_title = manual_title[:280]
    else:
        submission.source_file = ""
        submission.source_filename = ""
        submission.draft_title = manual_title[:280]
        submission.draft_html = manual_text

    submission.status = ArticleSubmission.STATUS_QUEUED
    submission.processing_retry_at = timezone.now()
    submission.processing_error = ""
    submission.moderation_summary = ""
    submission.save(update_fields=update_fields)
    return _no_index(HttpResponseRedirect(reverse("publications:workspace")))


@never_cache
@require_safe
def status_json(request: HttpRequest) -> JsonResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None:
        return JsonResponse({"ok": False, "error": "unauthorized"}, status=403)
    return JsonResponse(
        {
            "ok": True,
            "status": submission.status,
            "status_label": submission.get_status_display(),
            "payment_status": submission.payment_status,
            "error": submission.processing_error or submission.moderation_summary,
            "ready": submission.status
            not in {ArticleSubmission.STATUS_QUEUED, ArticleSubmission.STATUS_PROCESSING},
        }
    )


@never_cache
@require_POST
def save_draft(request: HttpRequest) -> HttpResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None:
        return _no_index(render(request, "publications/token_invalid.html", status=403))
    if not submission.is_paid:
        return _no_index(HttpResponseForbidden("Сначала необходимо оплатить публикацию."))
    if submission.status not in {ArticleSubmission.STATUS_NEEDS_EDIT, ArticleSubmission.STATUS_REJECTED_AUTO}:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))

    form = DraftEditForm(request.POST)
    if not form.is_valid():
        return _no_index(
            render(
                request,
                "publications/workspace.html",
                {
                    "submission": submission,
                    "upload_form": UploadDocumentForm(),
                    "edit_form": form,
                    "preview_html": clean_html(submission.draft_html) if submission.draft_html else "",
                    "certificate": getattr(submission, "certificate", None),
                    "fee_rub": submission.fee_amount,
                    "yookassa_enabled": settings.YOOKASSA_ENABLED,
                },
                status=400,
            )
        )

    submission.draft_title = form.cleaned_data["draft_title"].strip()[:280]
    submission.draft_lead = (form.cleaned_data.get("draft_lead") or "").strip()[:380]
    submission.rubric = form.cleaned_data["rubric"]
    submission.draft_html = clean_html(form.cleaned_data["draft_html"])
    submission.save(update_fields=["draft_title", "draft_lead", "rubric", "draft_html"])
    return _no_index(HttpResponseRedirect(reverse("publications:workspace")))


@never_cache
@require_POST
def publish_draft(request: HttpRequest) -> HttpResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None:
        return _no_index(render(request, "publications/token_invalid.html", status=403))
    if not submission.is_paid:
        return _no_index(HttpResponseForbidden("Сначала необходимо оплатить публикацию."))
    if submission.status == ArticleSubmission.STATUS_PUBLISHED:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))
    if submission.status != ArticleSubmission.STATUS_NEEDS_EDIT:
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))

    alg_result = run_algorithmic_moderation(submission.draft_title, plain_text(submission.draft_html))
    if alg_result.status == "reject":
        submission.status = ArticleSubmission.STATUS_REJECTED_AUTO
        submission.moderation_status = ArticleSubmission.MODERATION_REJECT
        submission.moderation_flags = alg_result.flags
        submission.moderation_summary = alg_result.reason
        submission.save(
            update_fields=["status", "moderation_status", "moderation_flags", "moderation_summary"]
        )
        return _no_index(HttpResponseRedirect(reverse("publications:workspace")))

    publish_submission(submission.pk)
    return _no_index(HttpResponseRedirect(reverse("publications:workspace")))


@require_safe
def cert_lookup(request: HttpRequest) -> HttpResponse:
    code = (request.GET.get("code") or "").strip()
    not_found = False
    if code:
        from courses.models import CourseCertificate

        if (
            PublicationCertificate.objects.filter(registration_number__iexact=code).exists()
            or CourseCertificate.objects.filter(registration_number__iexact=code).exists()
        ):
            return HttpResponseRedirect(reverse("publications:verify_certificate", kwargs={"reg_number": code}))
        not_found = True
    return render(request, "publications/cert_lookup.html", {"code": code, "not_found": not_found})


@require_safe
def verify_certificate(request: HttpRequest, reg_number: str) -> HttpResponse:
    """Unified editorial verification page for publication and course certificates."""
    from courses.models import CourseCertificate

    code = reg_number.strip()
    cert = (
        PublicationCertificate.objects.select_related("submission", "submission__rubric", "article")
        .filter(registration_number__iexact=code)
        .first()
    )
    if cert is not None:
        if not cert.article.is_published and not request.user.is_staff:
            raise Http404("Сертификат с таким регистрационным номером не найден.")
        return render(
            request,
            "publications/verify_certificate.html",
            {
                "cert_kind": "publication",
                "certificate": cert,
                "submission": cert.submission,
                "article": cert.article,
            },
        )

    course_cert = (
        CourseCertificate.objects.select_related("enrollment", "enrollment__course")
        .filter(registration_number__iexact=code)
        .first()
    )
    if course_cert is not None:
        return render(
            request,
            "publications/verify_certificate.html",
            {
                "cert_kind": "course",
                "certificate": course_cert,
                "enrollment": course_cert.enrollment,
                "course": course_cert.enrollment.course,
            },
        )

    raise Http404("Сертификат с таким регистрационным номером не найден.")


@never_cache
@require_safe
def download_certificate(request: HttpRequest) -> HttpResponse:
    submission = _get_submission_from_cookie(request)
    if submission is None and request.user.is_staff:
        pub_num = (request.GET.get("submission") or "").strip()
        if pub_num:
            submission = ArticleSubmission.objects.filter(public_number=pub_num).first()
    if submission is None:
        return _no_index(HttpResponseForbidden("Нет доступа к сертификату."))
    certificate = getattr(submission, "certificate", None)
    if certificate is None or not certificate.certificate_file:
        raise Http404("Сертификат ещё не сформирован.")
    with certificate.certificate_file.open("rb") as fp:
        data = fp.read()
    response = HttpResponse(data, content_type="image/jpeg")
    response["Content-Disposition"] = f'attachment; filename="certificate_{certificate.registration_number}.jpg"'
    return _no_index(response)
