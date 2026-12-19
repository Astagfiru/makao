from django.contrib import admin, messages
from django.utils import timezone

from .certificates import issue_course_certificate
from .mailers import send_course_access_email
from .models import Course, CourseCertificate, CourseEnrollment, CourseLesson


class CourseLessonInline(admin.StackedInline):
    model = CourseLesson
    extra = 0
    fields = (
        ("order", "slug", "duration_label", "is_free_preview"),
        ("title_ru", "title_sah"),
        "video_file",
        ("summary_ru", "summary_sah"),
        ("key_points_ru", "key_points_sah"),
    )


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("title_ru", "price_rub", "is_published", "is_featured", "order")
    list_editable = ("price_rub", "is_published", "is_featured", "order")
    prepopulated_fields = {"slug": ("title_ru",)}
    inlines = [CourseLessonInline]
    fieldsets = (
        (None, {"fields": ("slug", ("is_published", "is_featured", "order", "price_rub"), "cover_image")}),
        ("Названия и описание", {"fields": (("title_ru", "title_sah"), ("subtitle_ru", "subtitle_sah"), ("description_ru", "description_sah"))}),
        ("Автор", {"fields": (("author_name_ru", "author_name_sah"), ("author_bio_ru", "author_bio_sah"))}),
        ("Итоговое задание (Сорудах) и сертификат", {"fields": (("assignment_title_ru", "assignment_title_sah"), ("assignment_body_ru", "assignment_body_sah"), ("certificate_title_ru", "certificate_title_sah"))}),
    )


@admin.register(CourseEnrollment)
class CourseEnrollmentAdmin(admin.ModelAdmin):
    list_display = (
        "public_number",
        "student_full_name",
        "student_email",
        "course",
        "fee_amount",
        "payment_status",
        "status",
        "paid_at",
    )
    list_filter = ("payment_status", "status", "course")
    search_fields = ("public_number", "student_full_name", "student_email", "yookassa_payment_id")
    readonly_fields = (
        "public_number",
        "created_at",
        "updated_at",
        "paid_at",
        "access_email_sent_at",
        "assignment_completed_at",
        "consent_ip",
        "consent_at",
    )
    actions = ["resend_access_link", "issue_certificates"]

    @admin.action(description="Отправить новую ссылку доступа на email")
    def resend_access_link(self, request, queryset):
        from django.db.models import Q

        sent = 0
        eligible = queryset.filter(
            Q(payment_status=CourseEnrollment.PAYMENT_PAID)
            | Q(status__in=[CourseEnrollment.STATUS_ACTIVE, CourseEnrollment.STATUS_COMPLETED])
        )
        for enr in eligible:
            raw = enr.generate_token(days=365)
            if send_course_access_email(enr, raw):
                enr.access_email_sent_at = timezone.now()
                enr.save(update_fields=["access_email_sent_at"])
                sent += 1
        self.message_user(request, f"Отправлено писем доступа: {sent}.", messages.SUCCESS)

    @admin.action(description="Выдать сертификат курса")
    def issue_certificates(self, request, queryset):
        from django.db.models import Q

        issued = 0
        eligible = queryset.filter(
            Q(payment_status=CourseEnrollment.PAYMENT_PAID)
            | Q(status__in=[CourseEnrollment.STATUS_ACTIVE, CourseEnrollment.STATUS_COMPLETED])
        )
        for enr in eligible:
            issue_course_certificate(enr, send_email=True)
            issued += 1
        self.message_user(request, f"Оформлено сертификатов: {issued}.", messages.SUCCESS)


@admin.register(CourseCertificate)
class CourseCertificateAdmin(admin.ModelAdmin):
    list_display = ("registration_number", "enrollment", "issued_at", "email_sent_at")
    search_fields = ("registration_number", "enrollment__student_full_name", "enrollment__student_email")
    readonly_fields = ("registration_number", "issued_at", "email_sent_at")
