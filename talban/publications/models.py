"""Models for pay-first paid article publications and certificates."""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

from articles.models import Article, Rubric

from .storage import certificate_upload_path, private_submission_storage, submission_cover_path, submission_upload_path

SUBMISSION_EXTENSIONS = ("docx", "pdf")
COVER_EXTENSIONS = ("jpg", "jpeg", "png", "webp")


def default_token_expiry():
    return timezone.now() + timedelta(days=90)


def _generate_public_number() -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    for _ in range(12):
        candidate = f"PUB-{today}-{secrets.token_hex(2).upper()}"
        if not ArticleSubmission.objects.filter(public_number=candidate).exists():
            return candidate
    return f"PUB-{today}-{secrets.token_hex(4).upper()}"


class ArticleSubmission(models.Model):
    PAYMENT_PENDING = "pending"
    PAYMENT_PAID = "paid"
    PAYMENT_REFUNDED = "refunded"
    PAYMENT_STATUS_CHOICES = (
        (PAYMENT_PENDING, "Ожидает оплаты"),
        (PAYMENT_PAID, "Оплачено"),
        (PAYMENT_REFUNDED, "Возврат"),
    )

    STATUS_AWAITING_PAYMENT = "awaiting_payment"
    STATUS_READY_FOR_UPLOAD = "ready_for_upload"
    STATUS_QUEUED = "queued"
    STATUS_PROCESSING = "processing"
    STATUS_NEEDS_EDIT = "needs_edit"
    STATUS_REJECTED_AUTO = "rejected_auto"
    STATUS_MANUAL_REVIEW = "manual_review"
    STATUS_PUBLISHED = "published"
    STATUS_REJECTED_FINAL = "rejected_final"

    STATUS_CHOICES = (
        (STATUS_AWAITING_PAYMENT, "Ожидает оплаты"),
        (STATUS_READY_FOR_UPLOAD, "Оплачено, ожидает загрузки текста"),
        (STATUS_QUEUED, "В очереди на обработку"),
        (STATUS_PROCESSING, "Обрабатывается"),
        (STATUS_NEEDS_EDIT, "Готово к проверке автором"),
        (STATUS_REJECTED_AUTO, "Отклонено автопроверкой (можно исправить)"),
        (STATUS_MANUAL_REVIEW, "На проверке у редактора"),
        (STATUS_PUBLISHED, "Опубликовано"),
        (STATUS_REJECTED_FINAL, "Отклонено редакцией"),
    )

    MODERATION_NONE = "none"
    MODERATION_OK = "ok"
    MODERATION_REVIEW = "review"
    MODERATION_REJECT = "reject"
    MODERATION_CHOICES = (
        (MODERATION_NONE, "Не проверялось"),
        (MODERATION_OK, "Прошло проверку"),
        (MODERATION_REVIEW, "Требует проверки редактором"),
        (MODERATION_REJECT, "Отклонено"),
    )

    public_number = models.CharField("Номер заявки", max_length=32, unique=True, editable=False)
    access_token_hash = models.CharField("Хэш Magic Link", max_length=64, unique=True, db_index=True, editable=False)
    token_expires_at = models.DateTimeField("Срок действия ссылки", default=default_token_expiry)

    author_full_name = models.CharField("ФИО автора", max_length=150)
    author_phone = models.CharField("Контактный телефон", max_length=32, blank=True)
    author_email = models.EmailField("Электронная почта")
    author_position = models.CharField("Должность", max_length=160, blank=True)
    author_institution = models.CharField("Учреждение / место работы", max_length=220, blank=True)
    rubric = models.ForeignKey(
        Rubric,
        verbose_name="Рубрика",
        on_delete=models.PROTECT,
        related_name="paid_submissions",
    )

    offer_accepted = models.BooleanField("Согласие с офертой", default=False)
    offer_accepted_at = models.DateTimeField("Время согласия с офертой", null=True, blank=True)
    offer_version = models.CharField("Версия оферты", max_length=16, default="1.0")

    consent_personal_data = models.BooleanField("Согласие на обработку ПДн (152-ФЗ)", default=False)
    consent_dissemination = models.BooleanField("Согласие на распространение ПДн (ст. 10.1 152-ФЗ)", default=False)
    consent_policy_version = models.CharField("Версия политики ПДн", max_length=20, blank=True)
    consent_ip = models.GenericIPAddressField("IP согласия", null=True, blank=True)
    consent_given_at = models.DateTimeField("Время согласия ПДн", null=True, blank=True)

    fee_amount = models.PositiveIntegerField("Стоимость (₽)", default=1000)
    payment_status = models.CharField(
        "Статус оплаты", max_length=16, choices=PAYMENT_STATUS_CHOICES, default=PAYMENT_PENDING, db_index=True
    )
    yookassa_payment_id = models.CharField("ID платежа YooKassa", max_length=64, blank=True, db_index=True)
    yookassa_idempotence_key = models.CharField("Ключ идемпотентности YooKassa", max_length=64, blank=True)
    yookassa_payment_status = models.CharField("Статус YooKassa", max_length=32, blank=True)
    paid_at = models.DateTimeField("Время оплаты", null=True, blank=True)

    moy_nalog_receipt_requested = models.BooleanField("Чек «Мой налог» запрошен", default=False)
    moy_nalog_receipt_issued = models.BooleanField("Чек «Мой налог» сформирован", default=False)
    moy_nalog_receipt_status = models.CharField("Статус чека «Мой налог»", max_length=24, blank=True)
    moy_nalog_receipt_uuid = models.CharField("UUID чека «Мой налог»", max_length=64, blank=True)
    moy_nalog_receipt_url = models.URLField("Ссылка на чек «Мой налог»", max_length=500, blank=True)
    moy_nalog_receipt_attempts = models.PositiveSmallIntegerField("Попыток чека «Мой налог»", default=0)
    moy_nalog_receipt_last_attempt_at = models.DateTimeField("Последняя попытка чека", null=True, blank=True)
    moy_nalog_receipt_retry_at = models.DateTimeField("Повтор чека после", null=True, blank=True)
    moy_nalog_receipt_uncertain_at = models.DateTimeField("Неопределённый ответ ФНС", null=True, blank=True)
    moy_nalog_receipt_last_error = models.TextField("Ошибка чека «Мой налог»", blank=True)

    status = models.CharField(
        "Статус заявки", max_length=24, choices=STATUS_CHOICES, default=STATUS_AWAITING_PAYMENT, db_index=True
    )

    source_file = models.FileField(
        "Исходный файл (DOCX/PDF)",
        upload_to=submission_upload_path,
        storage=private_submission_storage,
        blank=True,
        max_length=255,
        validators=[FileExtensionValidator(SUBMISSION_EXTENSIONS)],
    )
    source_filename = models.CharField("Имя загруженного файла", max_length=255, blank=True)
    cover_image = models.FileField(
        "Обложка статьи",
        upload_to=submission_cover_path,
        storage=private_submission_storage,
        blank=True,
        max_length=255,
        validators=[FileExtensionValidator(COVER_EXTENSIONS)],
    )
    processing_attempts = models.PositiveSmallIntegerField("Попыток обработки", default=0)
    processing_retry_at = models.DateTimeField("Следующая попытка", null=True, blank=True, db_index=True)
    processing_started_at = models.DateTimeField("Начало обработки", null=True, blank=True)
    processing_error = models.TextField("Ошибка обработки", blank=True)

    draft_title = models.CharField("Заголовок статьи", max_length=300, blank=True)
    draft_lead = models.TextField("Краткое описание (лид)", max_length=400, blank=True)
    draft_html = models.TextField("HTML-текст черновика", blank=True)
    extracted_images = models.JSONField("Извлечённые изображения", default=list, blank=True)

    moderation_status = models.CharField(
        "Статус модерации", max_length=16, choices=MODERATION_CHOICES, default=MODERATION_NONE
    )
    moderation_flags = models.JSONField("Флаги модерации", default=list, blank=True)
    moderation_summary = models.TextField("Причина / комментарий модерации", blank=True)
    ai_tokens_used = models.PositiveIntegerField("Потрачено токенов DeepSeek", default=0)
    ai_calls_count = models.PositiveSmallIntegerField("Вызовов DeepSeek", default=0)

    article = models.OneToOneField(
        Article,
        verbose_name="Опубликованный материал",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="paid_submission",
    )
    published_at = models.DateTimeField("Дата публикации", null=True, blank=True)
    magic_link_sent_at = models.DateTimeField("Ссылка отправлена", null=True, blank=True)

    created_at = models.DateTimeField("Создано", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Заявка на публикацию"
        verbose_name_plural = "Заявки на публикацию"

    def __str__(self) -> str:
        title = self.draft_title or self.author_full_name
        return f"{self.public_number} — {title}"

    def save(self, *args, **kwargs) -> None:
        if not self.public_number:
            self.public_number = _generate_public_number()
        super().save(*args, **kwargs)

    @classmethod
    def hash_token(cls, raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def generate_token(cls) -> tuple[str, str]:
        raw = secrets.token_urlsafe(32)
        return raw, cls.hash_token(raw)

    @classmethod
    def find_by_token(cls, raw_token: str) -> "ArticleSubmission | None":
        if not raw_token or len(raw_token) > 128:
            return None
        token_hash = cls.hash_token(raw_token)
        return cls.objects.select_related("rubric", "article").filter(
            access_token_hash=token_hash,
            token_expires_at__gt=timezone.now(),
        ).first()

    @property
    def is_paid(self) -> bool:
        return self.payment_status == self.PAYMENT_PAID

    @property
    def author_signature(self) -> str:
        parts = [self.author_full_name.strip()]
        details = ", ".join(p.strip() for p in (self.author_position, self.author_institution) if p and p.strip())
        if details:
            parts.append(f"({details})")
        return " ".join(parts)


class PublicationCertificate(models.Model):
    submission = models.OneToOneField(
        ArticleSubmission,
        verbose_name="Заявка",
        on_delete=models.CASCADE,
        related_name="certificate",
    )
    article = models.OneToOneField(
        Article,
        verbose_name="Статья",
        on_delete=models.CASCADE,
        related_name="publication_certificate",
    )
    registration_number = models.CharField("Регистрационный номер", max_length=32, unique=True, db_index=True)
    issued_at = models.DateTimeField("Дата выдачи", default=timezone.now)
    article_url = models.URLField("Ссылка на статью", max_length=500)
    certificate_file = models.FileField(
        "Сертификат (JPG)",
        upload_to=certificate_upload_path,
        storage=private_submission_storage,
        max_length=255,
    )

    class Meta:
        ordering = ("-issued_at",)
        verbose_name = "Сертификат о публикации"
        verbose_name_plural = "Сертификаты о публикации"

    def __str__(self) -> str:
        return f"{self.registration_number} ({self.submission.author_full_name})"
