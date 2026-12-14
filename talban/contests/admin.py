import json
import mimetypes
from pathlib import Path
from urllib.parse import quote

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .awards import (
    DOC_TITLES,
    default_recipient_name,
    extract_docx_preview,
    parse_supervisors,
    render_award_jpg,
    send_award_email,
)
from .models import ConsentLog, Contest, ContestApplication, Nomination

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".avi"})
PDF_EXTENSIONS = frozenset({".pdf"})
DOCX_EXTENSIONS = frozenset({".docx"})


class AwardDocumentForm(forms.Form):
    doc_kind = forms.ChoiceField(
        label="Тип документа",
        choices=(
            ("diploma", "Диплом участника / победителя"),
            ("certificate", "Сертификат об участии"),
            ("thanks", "Благодарственное письмо руководителю"),
        ),
        initial="diploma",
    )
    recipient_name = forms.CharField(
        label="ФИО получателя",
        max_length=200,
        help_text="Участник (или руководитель для благодарственного письма).",
    )
    recipient_age = forms.CharField(
        label="Возраст",
        max_length=60,
        required=False,
        help_text="Например: 9 лет (добавится после ФИО через запятую).",
    )
    result_text = forms.CharField(
        label="Место",
        max_length=80,
        required=False,
        help_text="Например: 1 место, 2 место, 3 место (для сертификата и благодарственного письма оставьте пустым).",
    )
    institution = forms.CharField(
        label="Учреждение и населённый пункт",
        max_length=255,
        required=False,
    )
    leaders = forms.CharField(
        label="Руководитель / педагоги",
        max_length=200,
        required=False,
    )
    work = forms.CharField(
        label="Работа",
        max_length=255,
        required=False,
    )
    location_year = forms.CharField(
        label="Город и год",
        max_length=80,
        required=False,
    )


class NominationInline(admin.TabularInline):
    model = Nomination
    extra = 0


@admin.register(Contest)
class ContestAdmin(admin.ModelAdmin):
    list_display = ("title_ru", "starts_on", "ends_on", "fee", "is_published")
    list_filter = ("is_published",)
    search_fields = ("title_ru", "title_sah", "summary_ru")
    prepopulated_fields = {"slug": ("title_ru",)}
    inlines = (NominationInline,)
    save_on_top = True


class ConsentLogInline(admin.StackedInline):
    model = ConsentLog
    extra = 0
    can_delete = False
    readonly_fields = (
        "submitted_at",
        "ip_address",
        "consent_personal_data",
        "consent_dissemination",
        "consent_news",
        "policy_version",
        "ui_lang",
    )

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        return False


@admin.register(ContestApplication)
class ContestApplicationAdmin(admin.ModelAdmin):
    change_list_template = "admin/contests/contestapplication/change_list.html"
    list_display = (
        "public_number",
        "contest",
        "nomination",
        "applicant_full_name",
        "participant_full_name",
        "payment_status",
        "evaluation_status",
        "evaluation_result",
        "award_sent_at",
        "award_package_status",
        "created_at",
    )
    list_filter = (
        "contest",
        "nomination",
        "applicant_type",
        "payment_method",
        "payment_status",
        "evaluation_status",
        "moy_nalog_receipt_issued",
        "award_package_status",
        "created_at",
    )
    search_fields = (
        "public_number",
        "applicant_full_name",
        "applicant_email",
        "applicant_phone",
        "participant_full_name",
        "work_title",
        "evaluation_result",
    )
    readonly_fields = (
        "public_number",
        "created_at",
        "original_filename",
        "download_work_link",
        "paid_at",
        "robokassa_payment_method",
        "robokassa_fee",
        "yookassa_payment_id",
        "yookassa_idempotence_key",
        "yookassa_payment_status",
        "moy_nalog_receipt_uuid",
        "moy_nalog_receipt_url",
        "moy_nalog_receipt_status",
        "moy_nalog_receipt_attempts",
        "moy_nalog_receipt_retry_at",
        "moy_nalog_receipt_last_attempt_at",
        "moy_nalog_receipt_last_error",
        "moy_nalog_receipt_uncertain_at",
        "award_sent_at",
        "award_package_status",
        "award_package_attempts",
        "award_package_retry_at",
        "award_package_last_attempt_at",
        "award_package_last_error",
        "award_package_sent_at",
    )
    exclude = ("work_file",)
    inlines = (ConsentLogInline,)
    date_hierarchy = "created_at"

    fieldsets = (
        ("Заявка и конкурс", {
            "fields": ("public_number", "contest", "nomination", "applicant_type", "created_at")}),
        ("Блок 1. Заявитель", {
            "fields": ("applicant_full_name", "applicant_phone", "applicant_email", "locality")}),
        ("Блок 2. Участник (для детей до 14 лет)", {
            "fields": ("participant_full_name", "participant_age_or_birth", "study_or_work_place", "supervisor_name")}),
        ("Блок 3. Работа и оргвзнос", {
            "fields": (
                "work_title",
                "original_filename",
                "download_work_link",
                "payment_method",
                "fee_amount",
                "payment_status",
                "paid_at",
                "robokassa_payment_method",
                "robokassa_fee",
                "yookassa_payment_id",
                "yookassa_idempotence_key",
                "yookassa_payment_status",
                "moy_nalog_receipt_issued",
                "moy_nalog_receipt_uuid",
                "moy_nalog_receipt_url",
                "moy_nalog_receipt_status",
                "moy_nalog_receipt_attempts",
                "moy_nalog_receipt_retry_at",
                "moy_nalog_receipt_last_attempt_at",
                "moy_nalog_receipt_last_error",
                "moy_nalog_receipt_uncertain_at",
            )}),
        ("Оценивание и грамота", {
            "fields": (
                "evaluation_status", "evaluation_result", "evaluation_comment", "award_sent_at",
                "award_package_status", "award_package_attempts", "award_package_retry_at",
                "award_package_last_attempt_at", "award_package_last_error", "award_package_sent_at",
            )}),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    @admin.display(description="Файл работы")
    def download_work_link(self, obj: ContestApplication) -> str:
        if not obj.pk or not obj.work_file:
            return "—"
        dl_url = reverse("admin:contests_contestapplication_download", args=[obj.pk])
        pv_url = reverse("admin:contests_contestapplication_preview", args=[obj.pk])
        label = obj.original_filename or Path(obj.work_file.name).name
        return format_html(
            '<a href="{}" target="_blank" rel="noopener">Открыть ({})</a> · <a href="{}">Скачать</a>',
            pv_url,
            label,
            dl_url,
        )

    def get_urls(self):
        custom = [
            path(
                "evaluation/",
                self.admin_site.admin_view(self.evaluation_board),
                name="contests_contestapplication_evaluation",
            ),
            path(
                "<int:application_id>/evaluate/",
                self.admin_site.admin_view(self.save_evaluation),
                name="contests_contestapplication_evaluate",
            ),
            path(
                "<int:application_id>/preview/",
                self.admin_site.admin_view(self.preview_work),
                name="contests_contestapplication_preview",
            ),
            path(
                "<int:application_id>/text-preview/",
                self.admin_site.admin_view(self.preview_text),
                name="contests_contestapplication_text_preview",
            ),
            path(
                "<int:application_id>/award/",
                self.admin_site.admin_view(self.award_view),
                name="contests_contestapplication_award",
            ),
            path(
                "<int:application_id>/award/quick/",
                self.admin_site.admin_view(self.award_quick),
                name="contests_contestapplication_award_quick",
            ),
            path(
                "<int:application_id>/download/",
                self.admin_site.admin_view(self.download_work),
                name="contests_contestapplication_download",
            ),
        ]
        return custom + super().get_urls()

    @staticmethod
    def _file_kind(application: ContestApplication) -> str:
        name = application.original_filename or (application.work_file.name if application.work_file else "")
        ext = Path(name).suffix.lower()
        if ext in IMAGE_EXTENSIONS:
            return "image"
        if ext in VIDEO_EXTENSIONS:
            return "video"
        if ext in PDF_EXTENSIONS:
            return "pdf"
        if ext in DOCX_EXTENSIONS:
            return "docx"
        return "other"

    def _serialize_card(self, app: ContestApplication) -> dict[str, object]:
        kind = self._file_kind(app)
        quick_base = reverse("admin:contests_contestapplication_award_quick", args=[app.pk])
        award_base = reverse("admin:contests_contestapplication_award", args=[app.pk])
        supervisors = [
            {
                "index": idx,
                "name": sup_name,
                "preview_url": f"{quick_base}?doc_kind=thanks&supervisor_index={idx}",
                "download_url": f"{quick_base}?doc_kind=thanks&supervisor_index={idx}&download=1",
                "edit_url": f"{award_base}?doc_kind=thanks&supervisor_index={idx}",
            }
            for idx, sup_name in enumerate(parse_supervisors(app.supervisor_name))
        ]
        return {
            "obj": app,
            "file_kind": kind,
            "preview_url": reverse("admin:contests_contestapplication_preview", args=[app.pk]) if app.work_file else "",
            "download_url": reverse("admin:contests_contestapplication_download", args=[app.pk]) if app.work_file else "",
            "text_preview_url": (
                reverse("admin:contests_contestapplication_text_preview", args=[app.pk])
                if app.work_file and kind == "docx"
                else ""
            ),
            "evaluate_url": reverse("admin:contests_contestapplication_evaluate", args=[app.pk]),
            "award_url": award_base,
            "award_quick_url": quick_base,
            "supervisors": supervisors,
            "recipient_default": default_recipient_name(app, "diploma"),
        }

    def evaluation_board(self, request: HttpRequest) -> HttpResponse:
        if not self.has_view_permission(request):
            raise Http404

        contests = list(Contest.objects.order_by("-starts_on", "-id"))
        contest_id_raw = (request.GET.get("contest") or "").strip()
        selected_contest = None
        if contest_id_raw.isdigit():
            selected_contest = next((c for c in contests if c.pk == int(contest_id_raw)), None)
        if selected_contest is None and contests:
            selected_contest = contests[0]

        base_qs = ContestApplication.objects.select_related("contest", "nomination")
        if selected_contest is not None:
            base_qs = base_qs.filter(contest=selected_contest)

        nom_counts_raw = (
            base_qs.values("nomination_id")
            .annotate(total=Count("id"))
        )
        nom_count_map = {row["nomination_id"]: row["total"] for row in nom_counts_raw}

        nominations = []
        if selected_contest is not None:
            for nom in selected_contest.nominations.all():
                nominations.append({
                    "id": nom.pk,
                    "name": nom.name_ru,
                    "count": nom_count_map.get(nom.pk, 0),
                })

        payment_filter = request.GET.get("payment", "all")
        if payment_filter not in {"all", "paid", "pending"}:
            payment_filter = "all"

        eval_filter = request.GET.get("eval", "all")
        if eval_filter not in {"all", "pending", "completed"}:
            eval_filter = "all"

        nomination_filter = (request.GET.get("nomination") or "").strip()
        search_q = (request.GET.get("q") or "").strip()

        stats = {
            "total": base_qs.count(),
            "paid": base_qs.filter(payment_status=ContestApplication.STATUS_PAID).count(),
            "pending_eval": base_qs.filter(evaluation_status="pending").count(),
            "completed_eval": base_qs.filter(evaluation_status="completed").count(),
            "awards_sent": base_qs.filter(award_sent_at__isnull=False).count(),
        }

        filtered_qs = base_qs
        if nomination_filter.isdigit():
            filtered_qs = filtered_qs.filter(nomination_id=int(nomination_filter))
        if payment_filter == "paid":
            filtered_qs = filtered_qs.filter(payment_status=ContestApplication.STATUS_PAID)
        elif payment_filter == "pending":
            filtered_qs = filtered_qs.filter(payment_status=ContestApplication.STATUS_PENDING)
        if eval_filter != "all":
            filtered_qs = filtered_qs.filter(evaluation_status=eval_filter)
        if search_q:
            filtered_qs = filtered_qs.filter(
                Q(public_number__icontains=search_q)
                | Q(applicant_full_name__icontains=search_q)
                | Q(participant_full_name__icontains=search_q)
                | Q(work_title__icontains=search_q)
                | Q(locality__icontains=search_q)
                | Q(supervisor_name__icontains=search_q)
            )

        filtered_qs = filtered_qs.order_by("nomination__order", "nomination__id", "-created_at")

        paginator = Paginator(filtered_qs, 24)
        page_obj = paginator.get_page(request.GET.get("page"))

        # Группируем по номинациям на текущей странице (удобно, когда выбрано «Все направления»)
        groups: list[dict[str, object]] = []
        group_index: dict[str, dict[str, object]] = {}
        for app in page_obj.object_list:
            nom_label = app.nomination.name_ru if app.nomination else "Без номинации"
            if nom_label not in group_index:
                grp = {"title": nom_label, "items": []}
                group_index[nom_label] = grp
                groups.append(grp)
            group_index[nom_label]["items"].append(self._serialize_card(app))

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Интерактивное оценивание конкурсных работ",
            "contests": contests,
            "selected_contest": selected_contest,
            "nominations": nominations,
            "nomination_filter": int(nomination_filter) if nomination_filter.isdigit() else None,
            "payment_filter": payment_filter,
            "eval_filter": eval_filter,
            "search_q": search_q,
            "stats": stats,
            "groups": groups,
            "page_obj": page_obj,
            "result_presets": ContestApplication.AWARD_RESULT_PRESETS,
            "email_enabled": settings.EMAIL_ENABLED,
            "can_change": self.has_change_permission(request),
        }
        return render(request, "admin/contests/contestapplication/evaluation.html", context)

    def save_evaluation(self, request: HttpRequest, application_id: int) -> JsonResponse:
        if request.method != "POST":
            return JsonResponse({"ok": False, "error": "Метод не поддерживается."}, status=405)
        if not self.has_change_permission(request):
            return JsonResponse({"ok": False, "error": "Недостаточно прав."}, status=403)

        application = get_object_or_404(ContestApplication, pk=application_id)
        try:
            payload = json.loads(request.body.decode("utf-8")) if request.content_type == "application/json" else request.POST
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"ok": False, "error": "Некорректные данные."}, status=400)

        eval_status = (payload.get("evaluation_status") or "pending").strip()
        if eval_status not in {"pending", "completed"}:
            eval_status = "pending"
        eval_result = (payload.get("evaluation_result") or "").strip()[:80]
        eval_comment = (payload.get("evaluation_comment") or "").strip()

        application.evaluation_status = eval_status
        application.evaluation_result = eval_result
        application.evaluation_comment = eval_comment
        application.save(update_fields=["evaluation_status", "evaluation_result", "evaluation_comment"])

        return JsonResponse({
            "ok": True,
            "evaluation_status": application.evaluation_status,
            "evaluation_result": application.evaluation_result,
            "evaluation_comment": application.evaluation_comment,
        })

    def preview_work(self, request: HttpRequest, application_id: int) -> HttpResponse:
        if not self.has_view_permission(request):
            raise Http404
        application = get_object_or_404(ContestApplication, pk=application_id)
        if not application.work_file:
            raise Http404("Файл не найден")
        if settings.CONTEST_S3_ENABLED:
            return HttpResponseRedirect(application.work_file.url)

        filename = application.original_filename or Path(application.work_file.name).name
        content_type, _ = mimetypes.guess_type(filename)
        response = FileResponse(
            application.work_file.open("rb"),
            as_attachment=False,
            filename=filename,
            content_type=content_type or "application/octet-stream",
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def preview_text(self, request: HttpRequest, application_id: int) -> JsonResponse:
        if not self.has_view_permission(request):
            return JsonResponse({"ok": False, "error": "Нет прав."}, status=403)
        application = get_object_or_404(ContestApplication, pk=application_id)
        if not application.work_file or self._file_kind(application) != "docx":
            return JsonResponse({"ok": False, "error": "Предпросмотр текста доступен только для .docx."})
        try:
            with application.work_file.open("rb") as f:
                text = extract_docx_preview(f)
        except Exception:
            return JsonResponse({"ok": False, "error": "Не удалось прочитать текст документа — скачайте оригинал."})
        return JsonResponse({"ok": True, "text": text or "(Документ пустой)"})

    @staticmethod
    def _parse_supervisor_index(raw: str | None) -> int | None:
        if raw is not None and raw.strip().isdigit():
            return int(raw.strip())
        return None

    def award_quick(self, request: HttpRequest, application_id: int) -> HttpResponse:
        application = get_object_or_404(
            ContestApplication.objects.select_related("contest", "nomination"),
            pk=application_id,
        )
        if request.method == "POST":
            if not self.has_change_permission(request):
                return JsonResponse({"ok": False, "error": "Недостаточно прав."}, status=403)
            doc_kind = (request.POST.get("doc_kind") or "diploma").strip()
            if doc_kind not in DOC_TITLES:
                doc_kind = "diploma"
            sup_idx = self._parse_supervisor_index(request.POST.get("supervisor_index"))
            jpg_bytes, filename = render_award_jpg(application, doc_kind=doc_kind, supervisor_index=sup_idx)
            try:
                send_award_email(
                    application,
                    jpg_bytes,
                    filename=filename,
                    doc_kind=doc_kind,
                    supervisor_index=sup_idx,
                )
            except Exception as exc:
                return JsonResponse({"ok": False, "error": str(exc)}, status=400)
            return JsonResponse({
                "ok": True,
                "sent_at": timezone.localtime(application.award_sent_at).strftime("%d.%m.%Y %H:%M"),
                "email": application.applicant_email,
            })

        if not self.has_view_permission(request):
            raise Http404
        doc_kind = (request.GET.get("doc_kind") or "diploma").strip()
        if doc_kind not in DOC_TITLES:
            doc_kind = "diploma"
        sup_idx = self._parse_supervisor_index(request.GET.get("supervisor_index"))
        jpg_bytes, filename = render_award_jpg(application, doc_kind=doc_kind, supervisor_index=sup_idx)
        resp = HttpResponse(jpg_bytes, content_type="image/jpeg")
        disposition = "attachment" if request.GET.get("download") == "1" else "inline"
        fallback_name = f"{doc_kind}_{application.public_number}.jpg"
        resp["Content-Disposition"] = f"{disposition}; filename=\"{fallback_name}\"; filename*=UTF-8''{quote(filename)}"
        return resp

    def award_view(self, request: HttpRequest, application_id: int) -> HttpResponse:
        if not self.has_view_permission(request):
            raise Http404
        application = get_object_or_404(
            ContestApplication.objects.select_related("contest", "nomination"),
            pk=application_id,
        )
        initial_kind = (request.GET.get("doc_kind") or "diploma").strip()
        if initial_kind not in DOC_TITLES:
            initial_kind = "diploma"
        sup_idx = self._parse_supervisor_index(request.GET.get("supervisor_index"))
        inst_parts = [p.strip() for p in (application.study_or_work_place, application.locality) if p and p.strip()]
        if initial_kind == "thanks":
            participant = (application.participant_full_name or application.applicant_full_name).strip()
            p_age = (application.participant_age_or_birth or "").strip()
            leaders_val = f"{participant}, {p_age}" if p_age else participant
        else:
            leaders_val = ", ".join(parse_supervisors(application.supervisor_name))

        initial = {
            "doc_kind": initial_kind,
            "recipient_name": default_recipient_name(application, initial_kind, supervisor_index=sup_idx),
            "recipient_age": "" if initial_kind == "thanks" else (application.participant_age_or_birth or ""),
            "result_text": application.evaluation_result if initial_kind == "diploma" else "",
            "institution": ", ".join(inst_parts),
            "leaders": leaders_val,
            "work": f"«{application.work_title}»" if application.work_title else "",
            "location_year": f"Якутск, {timezone.localdate().year} г.",
        }

        if request.method == "POST":
            form = AwardDocumentForm(request.POST)
            if form.is_valid():
                data = form.cleaned_data
                try:
                    jpg_bytes, filename = render_award_jpg(
                        application,
                        doc_kind=data["doc_kind"],
                        recipient_name=data["recipient_name"],
                        recipient_age=data["recipient_age"],
                        result_text=data["result_text"],
                        institution=data["institution"],
                        leaders=data["leaders"],
                        work=data["work"],
                        location_year=data["location_year"],
                    )
                except ValueError as exc:
                    form.add_error(None, str(exc))
                else:
                    action = request.POST.get("action", "download")
                    if action == "send_email":
                        if not self.has_change_permission(request):
                            raise Http404
                        try:
                            send_award_email(
                                application,
                                jpg_bytes,
                                filename=filename,
                                doc_kind=data["doc_kind"],
                                recipient_name=data["recipient_name"],
                                result_text=data["result_text"],
                            )
                            messages.success(request, f"Грамота отправлена на {application.applicant_email}.")
                        except Exception as exc:
                            messages.error(request, f"Не удалось отправить письмо: {exc}")
                    else:
                        resp = HttpResponse(jpg_bytes, content_type="image/jpeg")
                        fallback_name = f"{data['doc_kind']}_{application.public_number}.jpg"
                        resp["Content-Disposition"] = f"attachment; filename=\"{fallback_name}\"; filename*=UTF-8''{quote(filename)}"
                        return resp
        else:
            form = AwardDocumentForm(initial=initial)

        preview_url = (
            reverse("admin:contests_contestapplication_award_quick", args=[application.pk])
            + f"?doc_kind={initial_kind}"
            + (f"&supervisor_index={sup_idx}" if sup_idx is not None else "")
        )
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": f"Наградной документ — {application.public_number}",
            "application": application,
            "form": form,
            "preview_url": preview_url,
            "email_enabled": settings.EMAIL_ENABLED,
            "can_change": self.has_change_permission(request),
        }
        return render(request, "admin/contests/contestapplication/award.html", context)

    def download_work(self, request: HttpRequest, application_id: int) -> HttpResponse:
        if not self.has_view_permission(request):
            raise Http404
        application = get_object_or_404(ContestApplication, pk=application_id)
        if not application.work_file:
            raise Http404("Файл не найден")
        filename = application.original_filename or Path(application.work_file.name).name
        response = FileResponse(application.work_file.open("rb"), as_attachment=True, filename=filename)
        response["X-Content-Type-Options"] = "nosniff"
        return response


@admin.register(ConsentLog)
class ConsentLogAdmin(admin.ModelAdmin):
    list_display = (
        "application",
        "submitted_at",
        "ip_address",
        "consent_personal_data",
        "consent_dissemination",
        "consent_news",
        "policy_version",
        "ui_lang",
    )
    list_filter = (
        "consent_personal_data",
        "consent_dissemination",
        "consent_news",
        "policy_version",
        "submitted_at",
    )
    search_fields = ("application__public_number", "ip_address")
    readonly_fields = (
        "application",
        "submitted_at",
        "ip_address",
        "consent_personal_data",
        "consent_dissemination",
        "consent_news",
        "policy_version",
        "ui_lang",
    )
    date_hierarchy = "submitted_at"

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        return bool(request.user and request.user.is_superuser)
