"""Modular paid courses, lessons, enrollments, and certificates."""
from __future__ import annotations

import datetime as dt
import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from .storage import (
    course_cert_upload_path,
    course_video_upload_path,
    private_course_cert_storage,
    private_course_video_storage,
)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class Course(models.Model):
    slug = models.SlugField("Адрес (латиницей)", max_length=120, unique=True)
    title_ru = models.CharField("Название (рус.)", max_length=220)
    title_sah = models.CharField("Название (саха)", max_length=220, blank=True)
    subtitle_ru = models.CharField("Подзаголовок (рус.)", max_length=320, blank=True)
    subtitle_sah = models.CharField("Подзаголовок (саха)", max_length=320, blank=True)
    description_ru = models.TextField("Описание (рус.)", blank=True)
    description_sah = models.TextField("Описание (саха)", blank=True)

    author_name_ru = models.CharField("Автор / преподаватель (рус.)", max_length=180)
    author_name_sah = models.CharField("Автор / преподаватель (саха)", max_length=180, blank=True)
    author_bio_ru = models.TextField("Об авторе (рус.)", blank=True)
    author_bio_sah = models.TextField("Об авторе (саха)", blank=True)

    cover_image = models.ImageField("Обложка", upload_to="courses/", blank=True)
    price_rub = models.PositiveIntegerField("Стоимость (руб.)", default=2500)

    assignment_title_ru = models.CharField("Итоговое задание — заголовок (рус.)", max_length=220, blank=True)
    assignment_title_sah = models.CharField("Итоговое задание — заголовок (саха)", max_length=220, blank=True)
    assignment_body_ru = models.TextField("Итоговое задание — описание (рус.)", blank=True)
    assignment_body_sah = models.TextField("Итоговое задание — описание (саха)", blank=True)

    certificate_title_ru = models.CharField(
        "Формулировка на сертификате (рус.)", max_length=280, blank=True
    )
    certificate_title_sah = models.CharField(
        "Формулировка на сертификате (саха)", max_length=280, blank=True
    )

    is_published = models.BooleanField("Опубликован", default=True)
    is_featured = models.BooleanField("Продвигать на главной", default=False)
    order = models.PositiveSmallIntegerField("Порядок", default=0)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        ordering = ["order", "-created_at"]
        verbose_name = "Курс"
        verbose_name_plural = "Курсы"

    def __str__(self) -> str:
        return self.title_ru

    def get_absolute_url(self) -> str:
        return reverse("courses:detail", kwargs={"slug": self.slug})

    def _pick(self, lang: str, ru: str, sah: str) -> str:
        if lang == "sah" and sah.strip():
            return sah
        return ru

    def title(self, lang: str = "ru") -> str:
        return self._pick(lang, self.title_ru, self.title_sah)

    def subtitle(self, lang: str = "ru") -> str:
        return self._pick(lang, self.subtitle_ru, self.subtitle_sah)

    def description(self, lang: str = "ru") -> str:
        return self._pick(lang, self.description_ru, self.description_sah)

    def author_name(self, lang: str = "ru") -> str:
        return self._pick(lang, self.author_name_ru, self.author_name_sah)

    def author_bio(self, lang: str = "ru") -> str:
        return self._pick(lang, self.author_bio_ru, self.author_bio_sah)

    def assignment_title(self, lang: str = "ru") -> str:
        return self._pick(lang, self.assignment_title_ru, self.assignment_title_sah)

    def assignment_body(self, lang: str = "ru") -> str:
        return self._pick(lang, self.assignment_body_ru, self.assignment_body_sah)

    def certificate_title(self, lang: str = "ru") -> str:
        return self._pick(lang, self.certificate_title_ru or self.title_ru, self.certificate_title_sah or self.title_sah)


class CourseLesson(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="lessons", verbose_name="Курс")
    order = models.PositiveSmallIntegerField("Номер урока", default=1)
    slug = models.SlugField("Идентификатор", max_length=100)
    title_ru = models.CharField("Название урока (рус.)", max_length=240)
    title_sah = models.CharField("Название урока (саха)", max_length=240, blank=True)
    duration_label = models.CharField("Длительность (напр. 08:52)", max_length=20, blank=True)
    video_file = models.FileField(
        "Видеофайл",
        storage=private_course_video_storage,
        upload_to=course_video_upload_path,
        blank=True,
    )
    summary_ru = models.TextField("Краткий конспект (рус.)", blank=True)
    summary_sah = models.TextField("Краткий конспект (саха)", blank=True)
    key_points_ru = models.TextField("Ключевые тезисы (по одному на строку, рус.)", blank=True)
    key_points_sah = models.TextField("Ключевые тезисы (по одному на строку, саха)", blank=True)
    is_free_preview = models.BooleanField("Открытый предпросмотр", default=False)

    class Meta:
        ordering = ["order", "pk"]
        unique_together = [("course", "slug")]
        verbose_name = "Урок курса"
        verbose_name_plural = "Уроки курса"

    def __str__(self) -> str:
        return f"{self.order}. {self.title_ru}"

    def title(self, lang: str = "ru") -> str:
        if lang == "sah" and self.title_sah.strip():
            return self.title_sah
        return self.title_ru

    def summary(self, lang: str = "ru") -> str:
        if lang == "sah" and self.summary_sah.strip():
            return self.summary_sah
        return self.summary_ru

    def key_points_list(self, lang: str = "ru") -> list[str]:
        raw = self.key_points_sah if (lang == "sah" and self.key_points_sah.strip()) else self.key_points_ru
        return [line.strip(" -•") for line in (raw or "").splitlines() if line.strip()]


class CourseEnrollment(models.Model):
    PAYMENT_PENDING = "unpaid"
    PAYMENT_PAID = "paid"
    PAYMENT_REFUNDED = "refunded"
    PAYMENT_CHOICES = [
        (PAYMENT_PENDING, "Ожидает оплаты"),
        (PAYMENT_PAID, "Оплачен"),
        (PAYMENT_REFUNDED, "Возврат"),
    ]

    STATUS_PENDING = "pending_payment"
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Ожидает оплаты"),
        (STATUS_ACTIVE, "Доступ открыт"),
        (STATUS_COMPLETED, "Завершён (сертификат выдан)"),
    ]

    public_number = models.CharField("Номер заказа", max_length=24, unique=True, editable=False)
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="enrollments", verbose_name="Курс")

    student_full_name = models.CharField("ФИО слушателя", max_length=180)
    student_email = models.EmailField("Электронная почта", db_index=True)
    student_position = models.CharField("Должность / статус", max_length=180, blank=True)
    student_institution = models.CharField("Учреждение / город", max_length=220, blank=True)

    fee_amount = models.PositiveIntegerField("Стоимость (руб.)", default=2500)
    payment_status = models.CharField("Оплата", max_length=16, choices=PAYMENT_CHOICES, default=PAYMENT_PENDING)
    status = models.CharField("Статус обучения", max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING)

    yookassa_payment_id = models.CharField("ID платежа ЮKassa", max_length=64, blank=True, db_index=True)
    yookassa_idempotence_key = models.CharField("Ключ идемпотентности", max_length=64, blank=True)
    yookassa_confirmation_url = models.URLField("Ссылка оплаты", max_length=600, blank=True)
    yookassa_payment_status = models.CharField("Статус в ЮKassa", max_length=32, blank=True)
    paid_at = models.DateTimeField("Дата оплаты", null=True, blank=True)

    moy_nalog_receipt_requested = models.BooleanField("Запрошен чек", default=False)
    moy_nalog_receipt_status = models.CharField("Статус чека", max_length=24, blank=True)
    moy_nalog_receipt_uuid = models.CharField("UUID чека", max_length=80, blank=True)
    moy_nalog_receipt_url = models.URLField("Ссылка на чек", max_length=500, blank=True)
    moy_nalog_receipt_attempts = models.PositiveSmallIntegerField("Попыток чека", default=0)
    moy_nalog_receipt_retry_at = models.DateTimeField("Следующая попытка чека", null=True, blank=True)
    moy_nalog_receipt_last_error = models.TextField("Ошибка чека", blank=True)
    moy_nalog_receipt_issued_at = models.DateTimeField("Чек выдан", null=True, blank=True)

    consent_offer = models.BooleanField("Согласие с офертой", default=False)
    consent_pdn = models.BooleanField("Согласие на обработку ПДн", default=False)
    consent_ip = models.GenericIPAddressField("IP согласия", null=True, blank=True)
    consent_at = models.DateTimeField("Время согласия", null=True, blank=True)

    access_token_hash = models.CharField("Хэш токена доступа", max_length=64, blank=True, db_index=True)
    token_expires_at = models.DateTimeField("Срок действия доступа", null=True, blank=True)
    access_email_sent_at = models.DateTimeField("Письмо с доступом отправлено", null=True, blank=True)

    completed_lesson_ids = models.JSONField("Пройденные уроки", default=list, blank=True)
    assignment_completed_at = models.DateTimeField("Задание выполнено", null=True, blank=True)

    created_at = models.DateTimeField("Создана", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлена", auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Запись на курс"
        verbose_name_plural = "Записи на курсы"

    def __str__(self) -> str:
        return f"{self.public_number} — {self.student_full_name}"

    def save(self, *args, **kwargs):
        if not self.public_number:
            year = dt.date.today().year
            for _ in range(10):
                cand = f"CRS-{year}-{secrets.randbelow(900000) + 100000}"
                if not CourseEnrollment.objects.filter(public_number=cand).exists():
                    self.public_number = cand
                    break
        super().save(*args, **kwargs)

    @property
    def is_paid(self) -> bool:
        return self.payment_status == self.PAYMENT_PAID

    @property
    def has_access(self) -> bool:
        return self.payment_status == self.PAYMENT_PAID or self.status in (
            self.STATUS_ACTIVE,
            self.STATUS_COMPLETED,
        )

    @property
    def moy_nalog_receipt_issued(self) -> bool:
        return bool(self.moy_nalog_receipt_uuid)

    def generate_token(self, days: int = 365) -> str:
        raw = secrets.token_urlsafe(32)
        self.access_token_hash = _hash_token(raw)
        self.token_expires_at = timezone.now() + timedelta(days=days)
        self.save(update_fields=["access_token_hash", "token_expires_at"])
        return raw

    @classmethod
    def find_by_token(cls, raw_token: str) -> "CourseEnrollment | None":
        from django.db.models import Q

        if not raw_token or len(raw_token) > 128:
            return None
        return (
            cls.objects.select_related("course")
            .filter(
                access_token_hash=_hash_token(raw_token),
                token_expires_at__gt=timezone.now(),
            )
            .filter(Q(payment_status=cls.PAYMENT_PAID) | Q(status__in=[cls.STATUS_ACTIVE, cls.STATUS_COMPLETED]))
            .first()
        )


class CourseCertificate(models.Model):
    enrollment = models.OneToOneField(
        CourseEnrollment, on_delete=models.CASCADE, related_name="certificate", verbose_name="Запись на курс"
    )
    registration_number = models.CharField("Регистрационный №", max_length=32, unique=True, editable=False)
    certificate_file = models.FileField(
        "Файл сертификата (JPG)",
        storage=private_course_cert_storage,
        upload_to=course_cert_upload_path,
        blank=True,
    )
    issued_at = models.DateTimeField("Дата выдачи", default=timezone.now)
    email_sent_at = models.DateTimeField("Отправлен на почту", null=True, blank=True)

    class Meta:
        ordering = ["-issued_at"]
        verbose_name = "Сертификат курса"
        verbose_name_plural = "Сертификаты курсов"

    def __str__(self) -> str:
        return f"{self.registration_number} — {self.enrollment.student_full_name}"

    def save(self, *args, **kwargs):
        if not self.registration_number:
            year = dt.date.today().year
            for _ in range(10):
                cand = f"TLB-C-{year}-{secrets.randbelow(900000) + 100000}"
                if not CourseCertificate.objects.filter(registration_number=cand).exists():
                    self.registration_number = cand
                    break
        super().save(*args, **kwargs)

    def get_verify_url(self) -> str:
        base = settings.SITE_URL.rstrip("/")
        path = reverse("publications:verify_certificate", kwargs={"reg_number": self.registration_number})
        return f"{base}{path}"
