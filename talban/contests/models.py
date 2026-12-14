import logging
import secrets

from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

from core import i18n

from .storage import PrivateContestStorage, contest_work_path

logger = logging.getLogger(__name__)


class ContestQuerySet(models.QuerySet):
    def published(self):
        return self.filter(is_published=True)


class Contest(models.Model):
    title_ru = models.CharField("Название по-русски", max_length=200)
    title_sah = models.CharField("Название сахалыы", max_length=200, blank=True)
    slug = models.SlugField("Адрес", max_length=100, unique=True)
    summary_ru = models.TextField("Краткое описание по-русски", max_length=600)
    summary_sah = models.TextField("Краткое описание сахалыы", max_length=600, blank=True)
    starts_on = models.DateField("Начало приёма работ")
    ends_on = models.DateField("Окончание приёма работ")
    results_on = models.DateField("Публикация итогов", null=True, blank=True)
    fee = models.DecimalField("Оргвзнос, рублей", max_digits=8, decimal_places=2, default=0)
    is_published = models.BooleanField("Показывать на сайте", default=True)

    objects = ContestQuerySet.as_manager()

    class Meta:
        ordering = ("-starts_on", "-id")
        verbose_name = "Конкурс"
        verbose_name_plural = "Конкурсы"

    def __str__(self):
        return self.title_ru

    def title(self, lang: str) -> str:
        return (self.title_sah if lang == i18n.LANG_SAH else "") or self.title_ru

    def summary(self, lang: str) -> str:
        return (self.summary_sah if lang == i18n.LANG_SAH else "") or self.summary_ru

    def get_absolute_url(self):
        return reverse("contests:list")


class Nomination(models.Model):
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="nominations", verbose_name="Конкурс")
    name_ru = models.CharField("Название по-русски", max_length=150)
    name_sah = models.CharField("Название сахалыы", max_length=150, blank=True)
    description_ru = models.TextField("Описание", blank=True)
    order = models.PositiveSmallIntegerField("Порядок", default=100)

    class Meta:
        ordering = ("order", "id")
        verbose_name = "Номинация"
        verbose_name_plural = "Номинации"

    def __str__(self):
        return self.name_ru

    def name(self, lang: str) -> str:
        return (self.name_sah if lang == i18n.LANG_SAH else "") or self.name_ru


class ContestApplication(models.Model):
    APPLICANT_SELF = "self"
    APPLICANT_REPRESENTATIVE = "representative"
    APPLICANT_TYPE_CHOICES = (
        (APPLICANT_REPRESENTATIVE, "Родитель или законный представитель ребёнка (до 14 лет)"),
        (APPLICANT_SELF, "Заявитель подаёт за себя (14 лет и старше)"),
    )

    PAYMENT_PAYANYWAY = "payanyway"
    PAYMENT_YOOKASSA = "yookassa"
    PAYMENT_ROBOKASSA = "robokassa"
    PAYMENT_TRANSFER = "transfer"
    PAYMENT_CASH_YAKUTSK = "cash_yakutsk"
    PAYMENT_METHOD_CHOICES = (
        (PAYMENT_PAYANYWAY, "Онлайн-оплата через PayAnyWay с чеком «Мой налог»"),
        (PAYMENT_YOOKASSA, "Онлайн-оплата через YooKassa"),
        (PAYMENT_ROBOKASSA, "Онлайн-оплата через Robokassa (архивный способ)"),
        (PAYMENT_TRANSFER, "Перевод / безналичная оплата (архивный способ)"),
        (PAYMENT_CASH_YAKUTSK, "Оплата лично в г. Якутске (архивный способ)"),
    )

    STATUS_PENDING = "pending"
    STATUS_PAID = "paid"
    STATUS_REVIEWED = "reviewed"
    STATUS_REFUNDED = "refunded"
    PAYMENT_STATUS_CHOICES = (
        (STATUS_PENDING, "Ожидает оплаты"),
        (STATUS_PAID, "Оргвзнос оплачен"),
        (STATUS_REVIEWED, "Работа принята к оценке"),
        (STATUS_REFUNDED, "Возврат оформлен"),
    )

    AWARD_RESULT_PRESETS = (
        "1 место",
        "2 место",
        "3 место",
    )

    public_number = models.CharField("Номер заявки", max_length=24, unique=True, editable=False)
    contest = models.ForeignKey(
        Contest, on_delete=models.PROTECT, related_name="applications", verbose_name="Конкурс")
    nomination = models.ForeignKey(
        Nomination, on_delete=models.PROTECT, null=True, blank=True,
        related_name="applications", verbose_name="Номинация")
    applicant_type = models.CharField("Статус заявителя", max_length=20, choices=APPLICANT_TYPE_CHOICES)

    applicant_full_name = models.CharField("ФИО заявителя", max_length=200)
    applicant_phone = models.CharField("Контактный телефон", max_length=32)
    applicant_email = models.EmailField("Электронная почта")
    locality = models.CharField("Населённый пункт / улус / город", max_length=200)

    participant_full_name = models.CharField("ФИО ребёнка / участника", max_length=200, blank=True)
    participant_age_or_birth = models.CharField("Дата рождения или возраст", max_length=60, blank=True)
    study_or_work_place = models.CharField("Место учёбы или работы", max_length=255, blank=True)
    supervisor_name = models.CharField("ФИО руководителя / руководителей", max_length=500, blank=True)

    work_title = models.CharField("Название творческой работы", max_length=255)
    work_file = models.FileField("Файл работы", storage=PrivateContestStorage(), upload_to=contest_work_path)
    original_filename = models.CharField("Исходное имя файла", max_length=255, blank=True, editable=False)
    payment_method = models.CharField(
        "Способ внесения оргвзноса",
        max_length=20,
        choices=PAYMENT_METHOD_CHOICES,
        default=PAYMENT_PAYANYWAY,
    )
    fee_amount = models.DecimalField("Сумма оргвзноса, руб.", max_digits=8, decimal_places=2, default=0)
    payment_status = models.CharField(
        "Статус оплаты", max_length=20, choices=PAYMENT_STATUS_CHOICES, default=STATUS_PENDING)
    paid_at = models.DateTimeField("Дата и время оплаты", null=True, blank=True)
    yookassa_payment_id = models.CharField("ID платежа YooKassa", max_length=64, blank=True)
    yookassa_idempotence_key = models.CharField("Ключ идемпотентности YooKassa", max_length=64, blank=True)
    yookassa_payment_status = models.CharField("Статус платежа YooKassa", max_length=32, blank=True)
    robokassa_fee = models.DecimalField(
        "Комиссия Robokassa, руб.", max_digits=8, decimal_places=2, null=True, blank=True)
    robokassa_payment_method = models.CharField(
        "Способ оплаты в Robokassa", max_length=64, blank=True)
    moy_nalog_receipt_requested = models.BooleanField(
        "Запрошен чек «Мой налог»", default=False)
    moy_nalog_receipt_issued = models.BooleanField("Чек «Мой налог» выдан", default=False)
    moy_nalog_receipt_uuid = models.CharField("UUID чека «Мой налог»", max_length=64, blank=True)
    moy_nalog_receipt_url = models.URLField("Ссылка на чек «Мой налог»", max_length=500, blank=True)
    moy_nalog_receipt_status = models.CharField("Статус регистрации чека", max_length=20, blank=True)
    moy_nalog_receipt_attempts = models.PositiveSmallIntegerField("Попыток регистрации чека", default=0)
    moy_nalog_receipt_retry_at = models.DateTimeField("Повтор регистрации чека после", null=True, blank=True)
    moy_nalog_receipt_last_attempt_at = models.DateTimeField("Последняя попытка регистрации чека", null=True, blank=True)
    moy_nalog_receipt_last_error = models.CharField("Последняя ошибка регистрации чека", max_length=500, blank=True)
    moy_nalog_receipt_uncertain_at = models.DateTimeField("Неопределённый ответ ФНС с", null=True, blank=True)
    evaluation_status = models.CharField(
        "Статус оценивания",
        max_length=16,
        choices=[
            ("pending", "Ожидает оценивания"),
            ("completed", "Оценивание завершено"),
        ],
        default="pending",
    )
    evaluation_result = models.CharField("Место или результат", max_length=80, blank=True)
    evaluation_comment = models.TextField("Комментарий оценивания", blank=True)
    award_sent_at = models.DateTimeField("Грамота отправлена на e-mail", null=True, blank=True)
    award_package_status = models.CharField(
        "Статус отправки комплекта наград",
        max_length=16,
        choices=[
            ("", "Не отправлялся"),
            ("queued", "Ожидает отправки"),
            ("sending", "Отправляется"),
            ("sent", "Отправлен"),
            ("manual", "Отправлялось вручную; состав комплекта не фиксировался"),
            ("review", "Нужна проверка"),
        ],
        blank=True,
        default="",
    )
    award_package_attempts = models.PositiveSmallIntegerField("Попыток отправки комплекта наград", default=0)
    award_package_retry_at = models.DateTimeField("Повтор отправки комплекта после", null=True, blank=True)
    award_package_last_attempt_at = models.DateTimeField("Последняя попытка отправки комплекта", null=True, blank=True)
    award_package_last_error = models.CharField("Последняя ошибка отправки комплекта", max_length=500, blank=True)
    award_package_sent_at = models.DateTimeField("Комплект наград отправлен", null=True, blank=True)
    created_at = models.DateTimeField("Дата и время подачи", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        verbose_name = "Заявка на конкурс"
        verbose_name_plural = "Заявки на конкурсы"

    def __str__(self) -> str:
        return f"{self.public_number} — {self.work_title}"

    def save(self, *args, **kwargs) -> None:
        if not self.public_number:
            year = timezone.localdate().year
            for _attempt in range(10):
                candidate = f"TB-{year}-{secrets.token_hex(3).upper()}"
                if not ContestApplication.objects.filter(public_number=candidate).exists():
                    self.public_number = candidate
                    break
        super().save(*args, **kwargs)


class ConsentLog(models.Model):
    """Технический журнал факта согласия субъекта ПДн при подаче заявки (для проверок РКН)."""

    application = models.OneToOneField(
        ContestApplication, on_delete=models.CASCADE, related_name="consent_log", verbose_name="Заявка")
    submitted_at = models.DateTimeField("Дата и точное время отправки", default=timezone.now)
    ip_address = models.GenericIPAddressField("IP-адрес", null=True, blank=True)
    consent_personal_data = models.BooleanField("Чекбокс 1: обработка ПДн и публичная оферта")
    consent_dissemination = models.BooleanField("Чекбокс 2: распространение ПДн (ст. 10.1 ФЗ-152)")
    consent_news = models.BooleanField("Чекбокс 3: рассылка о новых конкурсах")
    policy_version = models.CharField("Версия Политики ПДн", max_length=32)
    ui_lang = models.CharField("Язык интерфейса", max_length=8, default="ru")

    class Meta:
        ordering = ("-submitted_at", "-id")
        verbose_name = "Запись о согласии (ФЗ-152)"
        verbose_name_plural = "Журнал согласий (ФЗ-152)"

    def __str__(self) -> str:
        return f"Согласие по {self.application.public_number} (v{self.policy_version})"


def _safe_delete_storage_file(storage, name: str) -> None:
    try:
        storage.delete(name)
    except Exception as exc:
        logger.warning("Не удалось удалить файл %s из хранилища: %s", name, exc)


@receiver(post_delete, sender=ContestApplication)
def delete_application_work_file(sender, instance: ContestApplication, **kwargs) -> None:
    """Удаляет файл конкурсной работы из S3 или локальной папки после удаления заявки."""
    if instance.work_file and instance.work_file.name:
        storage = instance.work_file.storage
        name = instance.work_file.name
        transaction.on_commit(lambda: _safe_delete_storage_file(storage, name))
