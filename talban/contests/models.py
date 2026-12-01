from django.db import models
from django.urls import reverse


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
    is_demo = models.BooleanField("Демонстрационный конкурс", default=True)
    is_published = models.BooleanField("Показывать на сайте", default=True)

    objects = ContestQuerySet.as_manager()

    class Meta:
        ordering = ("-starts_on", "-id")
        verbose_name = "Конкурс"
        verbose_name_plural = "Конкурсы"

    def __str__(self):
        return self.title_ru

    def get_absolute_url(self):
        return reverse("contests:detail", args=[self.slug])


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
