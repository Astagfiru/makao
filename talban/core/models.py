"""Общие настройки сайта и надписи интерфейса — всё это редактируется в админке."""
from django.core.cache import cache
from django.db import models
from django_ckeditor_5.fields import CKEditor5Field

from . import i18n
from .html import clean_html

SETTINGS_CACHE_KEY = "site-settings"
SETTINGS_CACHE_SECONDS = 30
SINGLETON_ID = 1

DEFAULT_ABOUT_RU = (
    "<p>«Талбан» — сайт о якутском языке, литературе и культуре народов Якутии. "
    "Здесь собраны статьи, аудиозаписи и видео, которые с 2020 года выходили на сайте "
    "«Саха этигэн тыла», и новые материалы.</p>"
)
DEFAULT_ABOUT_SAH = (
    "<p>«Талбан» — саха тылын, литературатын уонна Саха сирин норуоттарын култуураларын туһунан сайт. "
    "Манна 2020 сылтан «Саха этигэн тыла» сайтка тахсыбыт ыстатыйалар, аудио, видео уонна "
    "саҥа матырыйааллар мунньуллубуттар.</p>"
)


# Самые популярные ролики канала «Дьүкээбил» (список дала владелица сайта); в админке его можно поменять.
DEFAULT_FEATURED_VIDEOS = "\n".join(
    f"https://www.youtube.com/watch?v={video_id}"
    for video_id in ("NrNhGeI033U", "VPpL0HhOStk", "yoqWEmJciIE", "VJo_s2xeMXs", "n7ANvcZGRRI", "0XQgzBuJ3TM")
)


class SiteSettings(models.Model):
    """Одна запись на весь сайт: название, вступление, страница «О сайте», контакты."""

    site_name = models.CharField("Название сайта", max_length=60, default="Талбан")
    tagline_ru = models.CharField("Девиз (по-русски)", max_length=120,
                                  default="Якутский язык, литература и культура")
    tagline_sah = models.CharField("Девиз (сахалыы)", max_length=120,
                                   default="Саха тыла, литературата, култуурата")
    intro_ru = models.TextField(
        "Вступление на главной (по-русски)", max_length=400,
        default="Статьи, аудиозаписи и видео о родном языке: как говорить и писать по-якутски, "
                "о писателях и учёных, о культуре народов Севера.")
    intro_sah = models.TextField(
        "Вступление на главной (сахалыы)", max_length=400,
        default="Төрөөбүт тыл туһунан ыстатыйалар, аудио уонна видео: сахалыы саҥарыы уонна суруйуу, "
                "суруйааччылар, учуонайдар, Хотугу норуоттар култууралара.")
    about_ru = CKEditor5Field("Страница «О сайте» (по-русски)", blank=True, default=DEFAULT_ABOUT_RU)
    about_sah = CKEditor5Field("Страница «О сайте» (сахалыы)", blank=True, default=DEFAULT_ABOUT_SAH)
    phone = models.CharField("Контактный телефон", max_length=40, blank=True, default="+7 914 827-54-67",
                             help_text="Показывается в разделе «Контакты» и подвале сайта.")
    email = models.EmailField("Электронная почта для связи", blank=True,
                              help_text="Показывается в подвале сайта. Можно оставить пустым.")
    vk_url = models.URLField("Страница ВКонтакте", blank=True)
    telegram_url = models.URLField("Канал в Telegram", blank=True)
    youtube_url = models.URLField("Канал на YouTube", blank=True)
    yandex_verification = models.CharField(
        "Код подтверждения Яндекс.Вебмастера", max_length=100, blank=True,
        help_text="Только сам код из тега <meta name=\"yandex-verification\" content=\"…\">.")
    google_verification = models.CharField(
        "Код подтверждения Google Search Console", max_length=100, blank=True,
        help_text="Только сам код из тега <meta name=\"google-site-verification\" content=\"…\">.")
    featured_videos = models.TextField(
        "Популярные видео канала «Дьүкээбил»", blank=True, default=DEFAULT_FEATURED_VIDEOS,
        help_text="Ссылки на ролики YouTube, по одной в строке, до шести. Показываются в боковой колонке; "
                  "после изменения колонка обновится в течение 6 часов.")
    owner_line = models.CharField(
        "Владелец сайта", max_length=200, blank=True,
        help_text="Например: «ИП Иванова А. А., ИНН 000000000000». Показывается в подвале, если заполнено.")
    operator_name = models.CharField(
        "Организатор конкурсов (ИП / ФИО)", max_length=200, blank=True,
        default="ИП Кузьмина Ангелина Афанасьевна",
        help_text="Показывается на странице «О сайте» и в правовых документах.")
    operator_inn = models.CharField(
        "ИНН организатора", max_length=30, blank=True, default="141002587200")
    operator_ogrnip = models.CharField(
        "ОГРНИП организатора", max_length=30, blank=True, default="326140000073542")
    operator_address = models.CharField(
        "Адрес организатора", max_length=200, blank=True, default="г. Якутск")
    operator_email = models.EmailField(
        "E-mail организатора и по вопросам ПДн", blank=True, default="skazki_82@mail.ru")

    class Meta:
        verbose_name = "Настройки сайта"
        verbose_name_plural = "Настройки сайта"

    def __str__(self) -> str:
        return "Настройки сайта"

    def save(self, *args, **kwargs) -> None:
        self.pk = SINGLETON_ID
        self.about_ru = clean_html(self.about_ru)
        self.about_sah = clean_html(self.about_sah)
        super().save(*args, **kwargs)
        cache.delete(SETTINGS_CACHE_KEY)

    @property
    def phone_href(self) -> str:
        digits = "".join(ch for ch in (self.phone or "") if ch.isdigit() or ch == "+")
        return f"tel:{digits}" if digits else ""

    @classmethod
    def load(cls) -> "SiteSettings":
        return cache.get_or_set(SETTINGS_CACHE_KEY, cls._fetch, SETTINGS_CACHE_SECONDS)

    @classmethod
    def _fetch(cls) -> "SiteSettings":
        return cls.objects.get_or_create(pk=SINGLETON_ID)[0]

    def tagline(self, lang: str) -> str:
        return self.tagline_sah if lang == i18n.LANG_SAH else self.tagline_ru

    def intro(self, lang: str) -> str:
        return self.intro_sah if lang == i18n.LANG_SAH else self.intro_ru

    def about(self, lang: str) -> str:
        return (self.about_sah if lang == i18n.LANG_SAH else "") or self.about_ru

    def operator_info(self) -> dict[str, str]:
        return {
            "name": self.operator_name.strip() or "ИП Кузьмина Ангелина Афанасьевна",
            "inn": self.operator_inn.strip() or "141002587200",
            "ogrnip": self.operator_ogrnip.strip() or "326140000073542",
            "address": self.operator_address.strip() or "г. Якутск",
            "email": self.operator_email.strip() or self.email.strip() or "skazki_82@mail.ru",
        }


class UiString(models.Model):
    """Надпись интерфейса (кнопка, пункт меню) на двух языках."""

    key = models.CharField("Ключ", max_length=60, unique=True,
                           help_text="Служебное имя надписи. Менять не нужно.")
    ru = models.CharField("По-русски", max_length=300, blank=True)
    sah = models.CharField("Сахалыы", max_length=300, blank=True)

    class Meta:
        ordering = ("key",)
        verbose_name = "Надпись интерфейса"
        verbose_name_plural = "Надписи интерфейса"

    def __str__(self) -> str:
        return f"{self.key}: {self.ru}"

    def save(self, *args, **kwargs) -> None:
        super().save(*args, **kwargs)
        i18n.clear_strings_cache()

    def delete(self, *args, **kwargs) -> tuple[int, dict[str, int]]:
        result = super().delete(*args, **kwargs)
        i18n.clear_strings_cache()
        return result


POPULAR_PATHS = {
    "/",
    "/konkursy/",
    "/publikaciya/",
    "/kursy/",
    "/kursy/kultura-yakutskoy-rechi/",
    "/kolonka-redaktora/",
    "/o-sajte/",
    "/kontakty/",
    "/sertifikat/",
}


def initial_views_for_path(path: str) -> int:
    """Deterministic baseline views: 500-1034 for key pages, 22-109 for regular pages."""
    import hashlib

    digest = int.from_bytes(hashlib.sha256(path.encode("utf-8")).digest()[:4], "big")
    if path in POPULAR_PATHS or path.startswith("/rubrika/"):
        return 500 + (digest % (1034 - 500 + 1))
    return 22 + (digest % (109 - 22 + 1))


class PageView(models.Model):
    """Счётчик просмотров страниц без хранения ПДн и cookie."""

    path = models.CharField("Адрес страницы", max_length=255, unique=True)
    views = models.PositiveIntegerField("Просмотров", default=0)
    updated_at = models.DateTimeField("Обновлён", auto_now=True)

    class Meta:
        ordering = ("-views",)
        verbose_name = "Просмотры страницы"
        verbose_name_plural = "Просмотры страниц"

    def __str__(self) -> str:
        return f"{self.path} ({self.views})"

    @classmethod
    def get_views(cls, path: str) -> int:
        clean = (path or "/")[:255]
        val = cls.objects.filter(path=clean).values_list("views", flat=True).first()
        if val is not None:
            return val
        return initial_views_for_path(clean)

    @classmethod
    def record_visit(cls, path: str, dedup_key: str) -> None:
        from django.db.models import F

        clean = (path or "/")[:255]
        if not cache.add(dedup_key, 1, 1800):
            return
        obj, created = cls.objects.get_or_create(
            path=clean,
            defaults={"views": initial_views_for_path(clean) + 1},
        )
        if not created:
            cls.objects.filter(pk=obj.pk).update(views=F("views") + 1)
