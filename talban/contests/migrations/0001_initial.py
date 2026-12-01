import datetime

from django.db import migrations, models
import django.db.models.deletion


def create_demo_contest(apps, schema_editor):
    Contest = apps.get_model("contests", "Contest")
    Nomination = apps.get_model("contests", "Nomination")
    contest, _ = Contest.objects.get_or_create(
        slug="tvorchestvo-bez-granic",
        defaults={
            "title_ru": "Творчество без границ",
            "title_sah": "Творчество без границ",
            "summary_ru": "Демонстрационный дистанционный конкурс рисунков, поделок, литературных работ, видео и презентаций.",
            "summary_sah": "Ойуур, тутуу, суруйуу, видео уонна презентация демо-куонкурс.",
            "starts_on": datetime.date(2026, 11, 20),
            "ends_on": datetime.date(2026, 12, 11),
            "results_on": datetime.date(2026, 12, 15),
            "fee": 250,
            "is_demo": True,
            "is_published": True,
        },
    )
    nominations = [
        ("Рисунок", "Мой край, семейные ценности, будущее или свободная тема."),
        ("Декоративно-прикладное творчество", "Фотографии поделок, макетов и изделий ручной работы."),
        ("Литературное творчество", "Стихотворение, рассказ, сказка, заметка или эссе."),
        ("Видеоролик и анимация", "Выразительное чтение, вокал, танец, репортаж, социальный ролик или мультфильм до 3 минут."),
        ("Мультимедийная презентация", "Презентация до 15 слайдов о малой родине, семье, увлечении или первом проекте."),
    ]
    for order, (name, description) in enumerate(nominations, start=1):
        Nomination.objects.get_or_create(
            contest=contest,
            name_ru=name,
            defaults={"description_ru": description, "order": order},
        )


def remove_demo_contest(apps, schema_editor):
    apps.get_model("contests", "Contest").objects.filter(slug="tvorchestvo-bez-granic", is_demo=True).delete()


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Contest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title_ru", models.CharField(max_length=200, verbose_name="Название по-русски")),
                ("title_sah", models.CharField(blank=True, max_length=200, verbose_name="Название сахалыы")),
                ("slug", models.SlugField(max_length=100, unique=True, verbose_name="Адрес")),
                ("summary_ru", models.TextField(max_length=600, verbose_name="Краткое описание по-русски")),
                ("summary_sah", models.TextField(blank=True, max_length=600, verbose_name="Краткое описание сахалыы")),
                ("starts_on", models.DateField(verbose_name="Начало приёма работ")),
                ("ends_on", models.DateField(verbose_name="Окончание приёма работ")),
                ("results_on", models.DateField(blank=True, null=True, verbose_name="Публикация итогов")),
                ("fee", models.DecimalField(decimal_places=2, default=0, max_digits=8, verbose_name="Оргвзнос, рублей")),
                ("is_demo", models.BooleanField(default=True, verbose_name="Демонстрационный конкурс")),
                ("is_published", models.BooleanField(default=True, verbose_name="Показывать на сайте")),
            ],
            options={"verbose_name": "Конкурс", "verbose_name_plural": "Конкурсы", "ordering": ("-starts_on", "-id")},
        ),
        migrations.CreateModel(
            name="Nomination",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name_ru", models.CharField(max_length=150, verbose_name="Название по-русски")),
                ("name_sah", models.CharField(blank=True, max_length=150, verbose_name="Название сахалыы")),
                ("description_ru", models.TextField(blank=True, verbose_name="Описание")),
                ("order", models.PositiveSmallIntegerField(default=100, verbose_name="Порядок")),
                ("contest", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="nominations", to="contests.contest", verbose_name="Конкурс")),
            ],
            options={"verbose_name": "Номинация", "verbose_name_plural": "Номинации", "ordering": ("order", "id")},
        ),
        migrations.RunPython(create_demo_contest, remove_demo_contest),
    ]
