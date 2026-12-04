import hashlib
import logging
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core.throttle import client_ip, client_network

from .forms import ContestApplicationForm
from .models import ConsentLog, Contest, ContestApplication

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
                    fee_amount=contest.fee,
                    moy_nalog_receipt_requested=bool(data["moy_nalog_receipt_requested"]),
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
                "public_number": application.public_number,
                "contest_title": contest.title(lang),
                "nomination_name": nomination.name(lang) if nomination else "",
                "participant_name": data["participant_full_name"] or data["applicant_full_name"],
                "receipt_requested": application.moy_nalog_receipt_requested,
                "fee_display": f"{contest.fee:.0f}",
            }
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
def application_success(request: HttpRequest) -> HttpResponse:
    summary = request.session.get(SESSION_SUCCESS_KEY)
    if not summary:
        return HttpResponseRedirect(reverse("contests:list"))
    return render(request, "contests/success.html", {"summary": summary})


@require_safe
def documents(request: HttpRequest) -> HttpResponse:
    return render(request, "contests/documents.html")


@require_safe
def document_detail(request: HttpRequest, document: str) -> HttpResponse:
    template = DOCUMENTS.get(document)
    if not template:
        raise Http404("Документ не найден")
    return render(request, template, {"current_document": document})
