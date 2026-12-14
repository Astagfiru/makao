"""Рубрики и материалы сайта."""
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from django_ckeditor_5.fields import CKEditor5Field

from core.html import clean_html
from core.seo import text_language
from core.text import plain_text, reading_minutes, shorten, translit_slug

from .storage import audio_path, cover_path, optimized_image
from .video import VideoEmbed, parse_video_url

MENU_CACHE_KEY = "menu-rubrics"
MENU_CACHE_SECONDS = 30
EXCERPT_LENGTH = 220
# Пять букв, которые якутский алфавит добавляет к русскому. Из них делаются «плитки» для материалов без обложки.
SAKHA_LETTERS = "ҕҥөһү"
TILE_COLOURS = ("sky", "green", "red")
SLUG_LENGTH = 75
AUDIO_EXTENSIONS = ("mp3", "m4a", "ogg", "wav")
IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "bmp")


def validate_video_url(value: str) -> None:
    if value and parse_video_url(value) is None:
        raise ValidationError("Нужна ссылка на ролик YouTube, RuTube или VK Видео.")


def validate_audio_size(upload) -> None:
    if upload.size > settings.MAX_AUDIO_UPLOAD:
        raise ValidationError(f"Файл больше {settings.MAX_AUDIO_UPLOAD // (1024 * 1024)} МБ.")


def validate_image_size(upload) -> None:
    if upload.size > settings.MAX_IMAGE_UPLOAD:
        raise ValidationError(f"Файл больше {settings.MAX_IMAGE_UPLOAD // (1024 * 1024)} МБ.")


class Rubric(models.Model):
    name = models.CharField("Название", max_length=120)
    slug = models.SlugField("Адрес (латиницей)", max_length=80, unique=True, blank=True,
                            help_text="Заполнится само. Часть адреса страницы: talban.ru/rubrika/адрес/")
    description_ru = models.CharField("Пояснение по-русски", max_length=200, blank=True)
    description_sah = models.CharField("Пояснение сахалыы", max_length=200, blank=True)
    order = models.PositiveSmallIntegerField("Порядок в меню", default=100,
                                             help_text="Чем меньше число, тем левее в меню.")
    show_in_menu = models.BooleanField("Показывать в меню", default=True)
    legacy_id = models.PositiveIntegerField("Номер на старом сайте", null=True, blank=True,
                                            unique=True, editable=False)

    class Meta:
        ordering = ("order", "name")
        verbose_name = "Рубрика"
        verbose_name_plural = "Рубрики"

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs) -> None:
        if not self.slug:
            self.slug = unique_slug(Rubric, self.name, self.pk, max_length=80)
        super().save(*args, **kwargs)
        cache.delete(MENU_CACHE_KEY)

    def delete(self, *args, **kwargs) -> tuple[int, dict[str, int]]:
        result = super().delete(*args, **kwargs)
        cache.delete(MENU_CACHE_KEY)
        return result

    def get_absolute_url(self) -> str:
        return reverse("articles:rubric", args=[self.slug])


def menu_rubrics() -> list[Rubric]:
    """Рубрики для меню с числом опубликованных материалов (поле article_count)."""
    return cache.get_or_set(MENU_CACHE_KEY, _load_menu_rubrics, MENU_CACHE_SECONDS)


def _load_menu_rubrics() -> list[Rubric]:
    published = Q(articles__is_published=True, articles__published_at__lte=timezone.now())
    return list(Rubric.objects.filter(show_in_menu=True)
                .annotate(article_count=Count("articles", filter=published)))


def unique_slug(model: type[models.Model], text: str, own_pk: int | None, max_length: int) -> str:
    """Адрес латиницей; если такой уже занят — с номером на конце (sakha-tyla-2)."""
    base = translit_slug(text, max_length - 5)
    candidate, number = base, 1
    while model.objects.filter(slug=candidate).exclude(pk=own_pk).exists():
        number += 1
        candidate = f"{base}-{number}"
    return candidate


class PublishedQuerySet(models.QuerySet):
    def published(self) -> "PublishedQuerySet":
        return self.filter(is_published=True, published_at__lte=timezone.now())


class Article(models.Model):
    class Kind(models.TextChoices):
        TEXT = "text", "Текст"
        AUDIO = "audio", "Аудио"
        VIDEO = "video", "Видео"

    title = models.CharField("Заголовок", max_length=300)
    slug = models.SlugField("Адрес (латиницей)", max_length=SLUG_LENGTH, unique=True, blank=True,
                            help_text="Заполнится само из заголовка.")
    rubrics = models.ManyToManyField(Rubric, verbose_name="Рубрики", related_name="articles")
    author_name = models.CharField("Автор", max_length=150, blank=True,
                                   help_text="Как подписать материал. Можно оставить пустым.")
    lead = models.TextField("Краткое содержание", max_length=400, blank=True,
                            help_text="Одно-два предложения для карточки. Если пусто — возьмётся начало текста.")
    body = CKEditor5Field("Текст", blank=True)
    cover = models.ImageField(
        "Обложка", upload_to=cover_path, max_length=255, blank=True,
        width_field="cover_width", height_field="cover_height",
        validators=[FileExtensionValidator(IMAGE_EXTENSIONS), validate_image_size],
        help_text="Фото для карточки и начала статьи. Большое фото уменьшится само.")
    cover_width = models.PositiveIntegerField(null=True, blank=True, editable=False)
    cover_height = models.PositiveIntegerField(null=True, blank=True, editable=False)
    cover_alt = models.CharField("Что на обложке", max_length=200, blank=True,
                                 help_text="Короткое описание для незрячих и поисковиков.")
    video_url = models.URLField("Ссылка на видео", blank=True, validators=[validate_video_url],
                                help_text="YouTube, RuTube или VK Видео. Плеер появится в начале статьи.")
    audio = models.FileField(
        "Аудиозапись", upload_to=audio_path, max_length=255, blank=True,
        validators=[FileExtensionValidator(AUDIO_EXTENSIONS), validate_audio_size],
        help_text="Файл mp3, m4a, ogg или wav. Плеер появится в начале статьи.")
    published_at = models.DateTimeField("Дата публикации", default=timezone.now, db_index=True,
                                        help_text="Дата в будущем — материал появится на сайте в этот день.")
    is_published = models.BooleanField("Опубликовано", default=True,
                                       help_text="Снимите галочку, чтобы скрыть материал с сайта (черновик).")
    editor_column = models.BooleanField(
        "Колонка редактора", default=False, db_index=True,
        help_text="Отметьте, если это заметка редактора: она появится в разделе «Колонка редактора».")
    is_paid_priority = models.BooleanField(
        "Платная приоритетная публикация", default=False, db_index=True,
        help_text="Показывается в самом верху главной страницы над каруселью.")

    kind = models.CharField("Вид", max_length=5, choices=Kind.choices, default=Kind.TEXT, editable=False)
    excerpt = models.CharField(max_length=400, blank=True, editable=False)
    search_text = models.TextField(blank=True, editable=False)
    reading_minutes = models.PositiveSmallIntegerField(default=1, editable=False)
    legacy_id = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField("Изменено", auto_now=True)

    objects = PublishedQuerySet.as_manager()

    class Meta:
        ordering = ("-published_at", "-id")
        verbose_name = "Материал"
        verbose_name_plural = "Материалы"

    def __str__(self) -> str:
        return self.title

    def save(self, *args, **kwargs) -> None:
        if not self.slug:
            self.slug = unique_slug(Article, self.title, self.pk, max_length=SLUG_LENGTH)
        self.body = clean_html(self.body)
        self._shrink_new_cover()
        text = plain_text(self.body)
        self.excerpt = shorten(self.lead.strip() or text, EXCERPT_LENGTH)
        # SQLite не умеет искать кириллицу без учёта регистра — храним текст для поиска строчными буквами.
        self.search_text = " ".join((self.title, self.author_name, self.lead, text)).lower()
        self.reading_minutes = reading_minutes(text)
        self.kind = self._detect_kind()
        super().save(*args, **kwargs)
        cache.delete(MENU_CACHE_KEY)

    def _shrink_new_cover(self) -> None:
        """Только что загруженную обложку заменяет уменьшенной WebP-копией."""
        if not self.cover or getattr(self.cover, "_committed", True):
            return
        optimized = optimized_image(self.cover.file, Path(self.cover.name).name)
        if optimized is not None:
            self.cover.save(optimized.name, optimized, save=False)

    def _detect_kind(self) -> str:
        if self.video_url:
            return self.Kind.VIDEO
        if self.audio or "<audio" in self.body:
            return self.Kind.AUDIO
        return self.Kind.TEXT

    def get_absolute_url(self) -> str:
        return reverse("articles:detail", args=[self.slug])

    @property
    def cover_is_portrait(self) -> bool:
        return bool(self.cover_width and self.cover_height and self.cover_height > self.cover_width)

    @property
    def tile_letter(self) -> str:
        """Буква для плитки вместо обложки — у каждого материала всегда одна и та же."""
        return SAKHA_LETTERS[(self.pk or 0) % len(SAKHA_LETTERS)]

    @property
    def tile_colour(self) -> str:
        return TILE_COLOURS[(self.pk or 0) % len(TILE_COLOURS)]

    @property
    def video(self) -> VideoEmbed | None:
        return parse_video_url(self.video_url) if self.video_url else None

    @property
    def content_lang(self) -> str:
        """«sah» или «ru» — на каком языке написан материал (для поисковиков и экранных дикторов)."""
        return text_language(f"{self.title} {self.search_text[:4000]}")

    @property
    def main_rubric(self) -> Rubric | None:
        rubrics = list(self.rubrics.all())  # all() использует prefetch_related из представлений
        return rubrics[0] if rubrics else None
