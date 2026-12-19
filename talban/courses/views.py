"""Views for paid course catalog, enrollment, payment return, LK, video streaming, and certificates."""
from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core.throttle import client_network
from core.yookassa import YooKassaError

from .certificates import issue_course_certificate
from .forms import CourseEnrollForm, CourseLoginForm
from .mailers import send_course_recovery_email
from .models import Course, CourseEnrollment, CourseLesson
from .payments import create_or_reuse_enrollment_payment, verify_and_mark_enrollment_payment

COURSE_COOKIE_NAME = "talban_course"
COURSE_COOKIE_SALT = "courses.lk"
COURSE_COOKIE_MAX_AGE = 365 * 24 * 60 * 60
RANGE_RE = re.compile(r"bytes=(\d+)-(\d*)")


def _client_ip(request: HttpRequest) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR") or ""


def _set_course_cookie(response: HttpResponse, enrollment_id: int) -> None:
    signed = signing.dumps({"eid": enrollment_id}, salt=COURSE_COOKIE_SALT)
    response.set_cookie(
        COURSE_COOKIE_NAME,
        signed,
        max_age=COURSE_COOKIE_MAX_AGE,
        httponly=True,
        samesite="Lax",
        secure=not settings.DEBUG,
    )


def _get_enrollment_from_cookie(request: HttpRequest) -> CourseEnrollment | None:
    from django.db.models import Q

    raw = request.COOKIES.get(COURSE_COOKIE_NAME)
    if not raw:
        return None
    try:
        data = signing.loads(raw, salt=COURSE_COOKIE_SALT, max_age=COURSE_COOKIE_MAX_AGE)
    except signing.BadSignature:
        return None
    eid = data.get("eid")
    if not isinstance(eid, int):
        return None
    return (
        CourseEnrollment.objects.select_related("course")
        .filter(pk=eid)
        .filter(
            Q(payment_status=CourseEnrollment.PAYMENT_PAID)
            | Q(status__in=[CourseEnrollment.STATUS_ACTIVE, CourseEnrollment.STATUS_COMPLETED])
        )
        .first()
    )


@require_GET
def catalog(request: HttpRequest) -> HttpResponse:
    courses = list(Course.objects.filter(is_published=True).prefetch_related("lessons"))
    if len(courses) == 1:
        return redirect(courses[0].get_absolute_url())
    return render(request, "courses/catalog.html", {"courses": courses})


def detail(request: HttpRequest, slug: str) -> HttpResponse:
    course = get_object_or_404(Course.objects.prefetch_related("lessons"), slug=slug, is_published=True)
    lessons = list(course.lessons.all())
    existing_enrollment = _get_enrollment_from_cookie(request)
    has_access = bool(existing_enrollment and existing_enrollment.course_id == course.pk)

    payment_error = ""
    if request.method == "POST":
        form = CourseEnrollForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            ip = _client_ip(request)
            enrollment = CourseEnrollment.objects.create(
                course=course,
                student_full_name=cd["student_full_name"].strip(),
                student_email=cd["student_email"].strip().lower(),
                student_position=cd["student_position"].strip(),
                student_institution=cd["student_institution"].strip(),
                fee_amount=course.price_rub,
                consent_offer=True,
                consent_pdn=True,
                consent_ip=ip or None,
                consent_at=timezone.now(),
            )
            try:
                _, confirmation_url = create_or_reuse_enrollment_payment(enrollment.pk)
                return redirect(confirmation_url)
            except YooKassaError as exc:
                payment_error = str(exc)
    else:
        form = CourseEnrollForm()

    return render(
        request,
        "courses/detail.html",
        {
            "course": course,
            "lessons": lessons,
            "form": form,
            "has_access": has_access,
            "payment_error": payment_error,
        },
    )


@require_GET
def offer(request: HttpRequest) -> HttpResponse:
    return render(request, "courses/offer.html")


def lk_login(request: HttpRequest) -> HttpResponse:
    sent = False
    throttled = False
    if request.method == "POST":
        form = CourseLoginForm(request.POST)
        net = client_network(request) or "unknown"
        rl_key = f"course-lk-login:{net}"
        hits = cache.get(rl_key, 0)
        if hits >= 6:
            throttled = True
        elif form.is_valid():
            cache.set(rl_key, hits + 1, timeout=600)
            from django.db.models import Q

            email = form.cleaned_data["email"].strip().lower()
            enrollments = list(
                CourseEnrollment.objects.select_related("course")
                .filter(student_email__iexact=email)
                .filter(
                    Q(payment_status=CourseEnrollment.PAYMENT_PAID)
                    | Q(status__in=[CourseEnrollment.STATUS_ACTIVE, CourseEnrollment.STATUS_COMPLETED])
                )
                .order_by("-paid_at", "-pk")
            )
            if enrollments:
                base = settings.SITE_URL.rstrip("/")
                links = []
                for enr in enrollments[:5]:
                    raw = enr.generate_token(days=365)
                    url = f"{base}{reverse('courses:token_entry', kwargs={'token': raw})}"
                    links.append((enr.course.title_ru, url))
                send_course_recovery_email(email, links)
            sent = True
    else:
        form = CourseLoginForm()
    return render(request, "courses/lk_login.html", {"form": form, "sent": sent, "throttled": throttled})


@require_GET
def token_entry(request: HttpRequest, token: str) -> HttpResponse:
    enrollment = CourseEnrollment.find_by_token(token)
    if enrollment is None:
        return render(request, "courses/token_invalid.html", status=404)
    resp = redirect("courses:lk")
    _set_course_cookie(resp, enrollment.pk)
    return resp


@require_GET
def yookassa_return(request: HttpRequest) -> HttpResponse:
    order_num = (request.GET.get("order") or "").strip()
    enrollment = CourseEnrollment.objects.select_related("course").filter(public_number=order_num).first()
    if enrollment is None:
        return redirect("courses:catalog")

    if not enrollment.is_paid and enrollment.yookassa_payment_id:
        try:
            enrollment = verify_and_mark_enrollment_payment(enrollment.yookassa_payment_id)
        except YooKassaError:
            pass

    if enrollment.is_paid:
        resp = redirect("courses:lk")
        _set_course_cookie(resp, enrollment.pk)
        return resp

    return render(request, "courses/yookassa_return.html", {"enrollment": enrollment})


@require_GET
def lk(request: HttpRequest) -> HttpResponse:
    enrollment = _get_enrollment_from_cookie(request)
    if enrollment is None:
        return redirect("courses:lk_login")

    course = enrollment.course
    lessons = list(course.lessons.all())
    if not lessons:
        raise Http404

    req_lesson_id = request.GET.get("urok")
    active_lesson = lessons[0]
    if req_lesson_id and req_lesson_id.isdigit():
        for les in lessons:
            if les.pk == int(req_lesson_id):
                active_lesson = les
                break

    completed_ids = set(enrollment.completed_lesson_ids or [])
    total_lessons = len(lessons)
    completed_count = sum(1 for l in lessons if l.pk in completed_ids)
    progress_pct = int(round((completed_count / total_lessons) * 100)) if total_lessons else 0

    idx = lessons.index(active_lesson)
    prev_lesson = lessons[idx - 1] if idx > 0 else None
    next_lesson = lessons[idx + 1] if idx + 1 < len(lessons) else None

    video_url = ""
    if active_lesson.video_file:
        video_url = reverse("courses:stream_video", kwargs={"lesson_id": active_lesson.pk})

    cert = getattr(enrollment, "certificate", None)
    return render(
        request,
        "courses/lk.html",
        {
            "enrollment": enrollment,
            "course": course,
            "lessons": lessons,
            "active_lesson": active_lesson,
            "prev_lesson": prev_lesson,
            "next_lesson": next_lesson,
            "completed_ids": completed_ids,
            "completed_count": completed_count,
            "total_lessons": total_lessons,
            "progress_pct": progress_pct,
            "video_url": video_url,
            "certificate": cert,
        },
    )


@require_POST
def toggle_lesson_complete(request: HttpRequest, lesson_id: int) -> HttpResponse:
    enrollment = _get_enrollment_from_cookie(request)
    if enrollment is None:
        return redirect("courses:lk_login")
    lesson = get_object_or_404(CourseLesson, pk=lesson_id, course=enrollment.course)
    completed = list(enrollment.completed_lesson_ids or [])
    if lesson.pk in completed:
        completed.remove(lesson.pk)
    else:
        completed.append(lesson.pk)
    enrollment.completed_lesson_ids = completed
    enrollment.save(update_fields=["completed_lesson_ids"])

    next_id = request.POST.get("next_lesson")
    target = reverse("courses:lk") + f"?urok={next_id or lesson.pk}"
    return redirect(target)


@require_POST
def complete_assignment(request: HttpRequest) -> HttpResponse:
    enrollment = _get_enrollment_from_cookie(request)
    if enrollment is None:
        return redirect("courses:lk_login")
    if not enrollment.assignment_completed_at:
        enrollment.assignment_completed_at = timezone.now()
        enrollment.save(update_fields=["assignment_completed_at"])
    issue_course_certificate(enrollment, send_email=True)
    return redirect(reverse("courses:lk") + "#sertifikat")


@require_GET
def download_certificate(request: HttpRequest) -> HttpResponse:
    enrollment = _get_enrollment_from_cookie(request)
    if enrollment is None:
        return redirect("courses:lk_login")
    cert = getattr(enrollment, "certificate", None)
    if cert is None or not cert.certificate_file:
        raise Http404
    return FileResponse(
        cert.certificate_file.open("rb"),
        as_attachment=True,
        filename=f"{cert.registration_number}.jpg",
        content_type="image/jpeg",
    )


@require_GET
def stream_lesson_video(request: HttpRequest, lesson_id: int) -> HttpResponse:
    """Range-capable video streaming for paid course enrollees."""
    enrollment = _get_enrollment_from_cookie(request)
    if enrollment is None:
        raise Http404
    lesson = get_object_or_404(CourseLesson, pk=lesson_id, course=enrollment.course)
    if not lesson.video_file:
        raise Http404

    file_path = Path(lesson.video_file.path)
    if not file_path.is_file():
        raise Http404
    file_size = file_path.stat().st_size
    content_type, _ = mimetypes.guess_type(str(file_path))
    content_type = content_type or "video/mp4"

    range_header = request.META.get("HTTP_RANGE", "")
    m = RANGE_RE.match(range_header)
    if m:
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else file_size - 1
        end = min(end, file_size - 1)
        if start >= file_size or start > end:
            return HttpResponse(status=416)
        length = end - start + 1

        def file_iter():
            with open(file_path, "rb") as fh:
                fh.seek(start)
                rem = length
                while rem > 0:
                    chunk = fh.read(min(262144, rem))
                    if not chunk:
                        break
                    rem -= len(chunk)
                    yield chunk

        resp = StreamingHttpResponse(file_iter(), status=206, content_type=content_type)
        resp["Content-Length"] = str(length)
        resp["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        resp["Accept-Ranges"] = "bytes"
        return resp

    resp = FileResponse(open(file_path, "rb"), content_type=content_type)
    resp["Content-Length"] = str(file_size)
    resp["Accept-Ranges"] = "bytes"
    return resp
