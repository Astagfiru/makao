from pathlib import Path

from django.contrib import admin
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils.html import format_html

from .models import ConsentLog, Contest, ContestApplication, Nomination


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
    change_list_template = "admin/change_list.html"
    list_display = (
        "public_number",
        "contest",
        "nomination",
        "applicant_full_name",
        "participant_full_name",
        "payment_method",
        "payment_status",
        "moy_nalog_receipt_issued",
        "created_at",
    )
    list_filter = (
        "contest",
        "applicant_type",
        "payment_method",
        "payment_status",
        "moy_nalog_receipt_issued",
        "created_at",
    )
    search_fields = (
        "public_number",
        "applicant_full_name",
        "applicant_email",
        "applicant_phone",
        "participant_full_name",
        "work_title",
    )
    readonly_fields = (
        "public_number",
        "created_at",
        "original_filename",
        "download_work_link",
        "paid_at",
        "robokassa_payment_method",
        "robokassa_fee",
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
                "moy_nalog_receipt_issued",
            )}),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    @admin.display(description="Файл работы")
    def download_work_link(self, obj: ContestApplication) -> str:
        if not obj.pk or not obj.work_file:
            return "—"
        url = reverse("admin:contests_contestapplication_download", args=[obj.pk])
        label = obj.original_filename or Path(obj.work_file.name).name
        return format_html('<a href="{}">Скачать файл ({})</a>', url, label)

    def get_urls(self):
        custom = [
            path(
                "<int:application_id>/download/",
                self.admin_site.admin_view(self.download_work),
                name="contests_contestapplication_download",
            ),
        ]
        return custom + super().get_urls()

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
