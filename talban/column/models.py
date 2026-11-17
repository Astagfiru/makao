"""Колонка редактора: сведения об авторе и список её научных публикаций (книги, статьи, PDF)."""
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import reverse
from django_ckeditor_5.fields import CKEditor5Field

from core import i18n
from core.html import clean_html
from core.text import translit_slug

PROFILE_CACHE_KEY = "editor-profile"
PROFILE_CACHE_SECONDS = 30
SINGLETON_ID = 1
SLUG_LENGTH = 75
PDF_DIR = "publications"  # Caddy отдаёт эту папку без «песочницы», иначе браузер не покажет PDF

DEFAULT_BIO = (
    "<p>Работает в русле лингвокультурологии: исследует фольклор и мифологическую картину мира народа саха "
    "в связи с лингвистикой — через слово, концепт, текст олонхо, алгыса, колыбельной песни. Изучает также "
    "историю и лексику якутского языка и то, как сегодня дети и молодёжь Якутии читают, говорят и понимают "
    "тексты на родных языках.</p>"
    "<p>В научных статьях много материала по этнографии, культуре, фольклору и языку, поэтому они будут "
    "интересны всем, кто увлечён этой тематикой.</p>"
    "<p>Автор монографии «Лексика якутского языка», учебного пособия «Киэҥ эйгэҕэ сахалыы саҥарыы уонна "
    "суруйуу сатабыла», сборников рассказов «Олох ыллыктара» и «Мас тоҕо үүнэрий?», более 40 научных "
    "публикаций.</p>"
    "<p>В этой рубрике — о родном языке, чтении, фольклоре и культуре народов Якутии.</p>"
)


def validate_pdf_size(upload) -> None:
    if upload.size > settings.MAX_PDF_UPLOAD:
        raise ValidationError(f"Файл больше {settings.MAX_PDF_UPLOAD // (1024 * 1024)} МБ.")


def pdf_path(instance: "Publication", filename: str) -> str:
    return f"{PDF_DIR}/{instance.slug or translit_slug(instance.title, SLUG_LENGTH)}.pdf"


class EditorProfile(models.Model):
    """Одна запись: кто ведёт колонку. Показывается вверху раздела и в блоке на главной."""

    name = models.CharField("Имя", max_length=150, default="Ангелина Афанасьевна Кузьмина")
    short_name = models.CharField("Короткая подпись", max_length=100, default="Ангелина Кузьмина",
                                  help_text="Так подписываются заметки редактора.")
    regalia = models.CharField(
        "Звания и должности", max_length=300,
        default="Кандидат филологических наук, член Союза журналистов России, "
                "создатель и редактор сетевого издания «Саха этигэн тыла»")
    interests = models.TextField(
        "Научные интересы", max_length=600,
        default="Лингвокультурология; фольклор и мифологическая картина мира в связи с лингвистикой; "
                "якутская языковая картина мира; история и лексика якутского языка; этнография и культура "
                "народов Якутии; чтение на родных языках.")
    bio = CKEditor5Field("О себе (по-русски)", blank=True, default=DEFAULT_BIO)
    bio_sah = CKEditor5Field("О себе (сахалыы)", blank=True,
                             help_text="Если пусто — на якутской версии сайта покажется русский текст.")
    photo = models.ImageField("Фото", upload_to="editor-photo/", blank=True,
                              help_text="Необязательно. Портретное фото, лучше квадратное.")
    library_url = models.URLField(
        "Ссылка на работы в библиотеке", blank=True,
        default="https://nlrs.ru/authors/21944?filter%5Bdt%5D%5B0%5D=6&filter%5Bge%5D%5B0%5D=7"
                "&filter%5Bge%5D%5B1%5D=5")

    class Meta:
        verbose_name = "Об авторе колонки"
        verbose_name_plural = "Об авторе колонки"

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs) -> None:
        self.pk = SINGLETON_ID
        self.bio = clean_html(self.bio)
        self.bio_sah = clean_html(self.bio_sah)
        super().save(*args, **kwargs)
        cache.delete(PROFILE_CACHE_KEY)

    @classmethod
    def load(cls) -> "EditorProfile":
        return cache.get_or_set(PROFILE_CACHE_KEY, cls._fetch, PROFILE_CACHE_SECONDS)

    @classmethod
    def _fetch(cls) -> "EditorProfile":
        return cls.objects.get_or_create(pk=SINGLETON_ID)[0]

    @property
    def interests_list(self) -> list[str]:
        return [part.strip(" .") for part in self.interests.split(";") if part.strip(" .")]

    def bio_for(self, lang: str) -> str:
        return (self.bio_sah if lang == i18n.LANG_SAH else "") or self.bio


class PublicationQuerySet(models.QuerySet):
    def published(self) -> "PublicationQuerySet":
        return self.filter(is_published=True)

    def with_page(self) -> "PublicationQuerySet":
        """Только те, у которых есть своя страница: PDF, аннотация или оглавление."""
        return self.exclude(pdf="", annotation="", contents="")


class Publication(models.Model):
    class Category(models.TextChoices):
        BOOK = "book", "Книга"
        JOURNAL = "journal", "Статья в научном журнале"
        COLLECTION = "collection", "Статья в сборнике, материалы конференции"

    class Lang(models.TextChoices):
        RU = "ru", "Русский"
        SAH = "sah", "Якутский"

    category = models.CharField("Вид", max_length=12, choices=Category.choices, default=Category.JOURNAL)
    title = models.CharField("Название", max_length=400)
    slug = models.SlugField("Адрес (латиницей)", max_length=SLUG_LENGTH, unique=True, blank=True,
                            help_text="Заполнится само. Часть адреса: talban.ru/kolonka-redaktora/адрес/")
    year = models.PositiveSmallIntegerField("Год")
    venue = models.CharField("Журнал или издательство (коротко)", max_length=150, blank=True,
                             help_text="Для карточки, например: «Вестник НГУ».")
    citation = models.TextField(
        "Библиографическое описание", max_length=1200,
        help_text="Полностью, как в списке литературы. DOI сюда не пишите — для него отдельное поле.")
    lead = models.CharField("Коротко, о чём работа", max_length=300, blank=True,
                            help_text="Одно предложение простыми словами — для карточки.")
    annotation = models.TextField("Аннотация", blank=True, help_text="Абзацы разделяйте пустой строкой.")
    keywords = models.CharField("Ключевые слова", max_length=600, blank=True, help_text="Через запятую.")
    contents = models.TextField(
        "Оглавление (для книг)", blank=True,
        help_text="По одной строке на пункт. Строка, начинающаяся с «# », — название раздела.")
    pdf = models.FileField("Файл PDF", upload_to=pdf_path, max_length=255, blank=True,
                           validators=[FileExtensionValidator(["pdf"]), validate_pdf_size])
    cover = models.ImageField("Обложка (фото)", upload_to="publication-covers/", blank=True,
                              help_text="Необязательно. Без фото рисуется обложка с названием.")
    doi = models.CharField("DOI", max_length=120, blank=True, help_text="Например: 10.25205/1818-7935-2022-20-4-54-67")
    link_url = models.URLField("Ссылка на другой сайт", blank=True,
                               help_text="КиберЛенинка, электронная библиотека и т. п.")
    link_label = models.CharField("Надпись на ссылке", max_length=100, blank=True,
                                  help_text="Например: «Читать на КиберЛенинке».")
    lang = models.CharField("Язык работы", max_length=3, choices=Lang.choices, default=Lang.RU)
    order = models.PositiveSmallIntegerField("Порядок", default=100,
                                             help_text="Внутри одного года: чем меньше число, тем выше.")
    is_published = models.BooleanField("Показывать на сайте", default=True)

    objects = PublicationQuerySet.as_manager()

    class Meta:
        ordering = ("-year", "order", "id")
        verbose_name = "Публикация"
        verbose_name_plural = "Публикации"

    def __str__(self) -> str:
        return f"{self.title} ({self.year})"

    def save(self, *args, **kwargs) -> None:
        if not self.slug:
            self.slug = self._unique_slug()
        super().save(*args, **kwargs)

    def _unique_slug(self) -> str:
        base = translit_slug(self.title, SLUG_LENGTH - 5)
        candidate, number = base, 1
        while Publication.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
            number += 1
            candidate = f"{base}-{number}"
        return candidate

    def get_absolute_url(self) -> str:
        return reverse("column:publication", args=[self.slug])

    @property
    def has_page(self) -> bool:
        return bool(self.pdf or self.annotation or self.contents)

    @property
    def doi_url(self) -> str:
        return f"https://doi.org/{self.doi}" if self.doi else ""

    @property
    def annotation_paragraphs(self) -> list[str]:
        return [part.strip() for part in self.annotation.split("\n\n") if part.strip()]

    @property
    def keyword_list(self) -> list[str]:
        return [word.strip() for word in self.keywords.split(",") if word.strip()]

    @property
    def contents_items(self) -> list[dict[str, object]]:
        items = []
        for line in self.contents.splitlines():
            text = line.strip()
            if text:
                is_section = text.startswith("# ")
                items.append({"text": text[2:].strip() if is_section else text, "section": is_section})
        return items

    @property
    def cite_text(self) -> str:
        return f"{self.citation} DOI: {self.doi}" if self.doi else self.citation
