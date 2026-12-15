from __future__ import annotations

from django.contrib import admin
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import ArticleSubmission, PublicationCertificate
from .publisher import publish_submission


@admin.register(ArticleSubmission)
class ArticleSubmissionAdmin(admin.ModelAdmin):
    list_display = (
        "public_number",
        "author_full_name",
        "author_phone",
        "rubric",
        "payment_status",
        "status",
        "moderation_status",
        "ai_tokens_used",
        "created_at",
    )
    list_filter = ("payment_status", "status", "moderation_status", "rubric")
    search_fields = ("public_number", "author_full_name", "author_phone", "author_email", "draft_title")
    date_hierarchy = "created_at"
    actions = ("publish_selected", "reject_selected", "requeue_selected")
    readonly_fields = (
        "public_number",
        "phone_contact_links",
        "access_token_hash",
        "token_expires_at",
        "offer_accepted",
        "offer_accepted_at",
        "offer_version",
        "consent_personal_data",
        "consent_dissemination",
        "consent_policy_version",
        "consent_ip",
        "consent_given_at",
        "yookassa_payment_id",
        "yookassa_idempotence_key",
        "yookassa_payment_status",
        "paid_at",
        "moy_nalog_receipt_requested",
        "moy_nalog_receipt_issued",
        "moy_nalog_receipt_status",
        "moy_nalog_receipt_uuid",
        "moy_nalog_receipt_url",
        "moy_nalog_receipt_attempts",
        "moy_nalog_receipt_last_error",
        "processing_attempts",
        "processing_started_at",
        "processing_error",
        "ai_tokens_used",
        "ai_calls_count",
        "article",
        "article_preview_link",
        "certificate_preview",
        "published_at",
        "magic_link_sent_at",
        "created_at",
        "updated_at",
    )

    @admin.display(description="Позвонить / WhatsApp")
    def phone_contact_links(self, obj: ArticleSubmission) -> str:
        digits = "".join(ch for ch in (obj.author_phone or "") if ch.isdigit())
        if not digits:
            return "Не указан"
        if digits.startswith("8") and len(digits) == 11:
            digits = "7" + digits[1:]
        return format_html(
            '<a href="tel:+{0}">{1}</a> · <a href="https://wa.me/{0}" target="_blank" rel="noopener">Написать в WhatsApp</a>',
            digits,
            obj.author_phone,
        )

    @admin.display(description="Предпросмотр статьи")
    def article_preview_link(self, obj: ArticleSubmission) -> str:
        if not obj.article_id or not obj.article:
            return "Статья ещё не создана"
        url = obj.article.get_absolute_url()
        state = "опубликована" if obj.article.is_published else "скрыта (демо/черновик — видна редактору)"
        return format_html('<a href="{}" target="_blank" rel="noopener">Открыть статью на сайте</a> ({})', url, state)

    @admin.display(description="Сертификат (JPG)")
    def certificate_preview(self, obj: ArticleSubmission) -> str:
        cert = getattr(obj, "certificate", None)
        if cert is None or not cert.certificate_file:
            return "Сертификат ещё не сформирован"
        img_url = reverse("admin:publications_publicationcertificate_image", args=[cert.pk])
        return format_html(
            '<div style="display:grid;gap:8px;max-width:420px;">'
            '<a href="{0}" target="_blank" rel="noopener">'
            '<img src="{0}" alt="Сертификат {1}" style="width:100%;height:auto;border:1px solid #ccc;border-radius:4px;">'
            "</a>"
            '<div><a class="button" href="{0}" target="_blank" rel="noopener">Открыть в полном размере</a> '
            '<a class="button" href="{0}?download=1">Скачать JPG</a></div>'
            "</div>",
            img_url,
            cert.registration_number,
        )

    @admin.action(description="Опубликовать выбранные статьи (и выдать сертификат)")
    def publish_selected(self, request: HttpRequest, queryset: QuerySet[ArticleSubmission]) -> None:
        ok = 0
        for sub in queryset:
            if sub.payment_status == ArticleSubmission.PAYMENT_PAID and sub.status != ArticleSubmission.STATUS_PUBLISHED:
                try:
                    publish_submission(sub.pk, force_by_staff=True)
                    ok += 1
                except Exception as exc:
                    self.message_user(request, f"{sub.public_number}: {exc}", level="error")
        if ok:
            self.message_user(request, f"Опубликовано: {ok}")

    @admin.action(description="Отклонить выбранные окончательно")
    def reject_selected(self, request: HttpRequest, queryset: QuerySet[ArticleSubmission]) -> None:
        updated = queryset.update(status=ArticleSubmission.STATUS_REJECTED_FINAL)
        self.message_user(request, f"Отклонено: {updated}")

    @admin.action(description="Отправить повторно в очередь обработки")
    def requeue_selected(self, request: HttpRequest, queryset: QuerySet[ArticleSubmission]) -> None:
        updated = queryset.filter(payment_status=ArticleSubmission.PAYMENT_PAID).update(
            status=ArticleSubmission.STATUS_QUEUED,
            processing_retry_at=timezone.now(),
            processing_error="",
        )
        self.message_user(request, f"Поставлено в очередь: {updated}")


@admin.register(PublicationCertificate)
class PublicationCertificateAdmin(admin.ModelAdmin):
    list_display = ("registration_number", "submission", "article", "issued_at")
    search_fields = ("registration_number", "submission__public_number", "submission__author_full_name")
    readonly_fields = (
        "registration_number",
        "submission",
        "article",
        "issued_at",
        "article_url",
        "certificate_preview",
    )

    def get_urls(self):
        custom = [
            path(
                "certificate-image/<int:pk>/",
                self.admin_site.admin_view(self.certificate_image_view),
                name="publications_publicationcertificate_image",
            ),
        ]
        return custom + super().get_urls()

    def certificate_image_view(self, request: HttpRequest, pk: int) -> HttpResponse:
        cert = get_object_or_404(PublicationCertificate, pk=pk)
        if not cert.certificate_file:
            raise Http404("Файл сертификата не найден.")
        with cert.certificate_file.open("rb") as fp:
            data = fp.read()
        response = HttpResponse(data, content_type="image/jpeg")
        if request.GET.get("download") == "1":
            response["Content-Disposition"] = f'attachment; filename="certificate_{cert.registration_number}.jpg"'
        else:
            response["Content-Disposition"] = f'inline; filename="certificate_{cert.registration_number}.jpg"'
        return response

    @admin.display(description="Предпросмотр сертификата (JPG)")
    def certificate_preview(self, obj: PublicationCertificate) -> str:
        if not obj.pk or not obj.certificate_file:
            return "Сертификат ещё не сформирован"
        img_url = reverse("admin:publications_publicationcertificate_image", args=[obj.pk])
        return format_html(
            '<div style="display:grid;gap:8px;max-width:420px;">'
            '<a href="{0}" target="_blank" rel="noopener">'
            '<img src="{0}" alt="Сертификат {1}" style="width:100%;height:auto;border:1px solid #ccc;border-radius:4px;">'
            "</a>"
            '<div><a class="button" href="{0}" target="_blank" rel="noopener">Открыть в полном размере</a> '
            '<a class="button" href="{0}?download=1">Скачать JPG</a></div>'
            "</div>",
            img_url,
            obj.registration_number,
        )
