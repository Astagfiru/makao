import datetime

from django.db import migrations, models


def update_live_contest(apps, schema_editor):
    Contest = apps.get_model("contests", "Contest")
    Contest.objects.filter(slug="tvorchestvo-bez-granic").update(
        starts_on=datetime.date(2026, 12, 7),
        ends_on=datetime.date(2026, 12, 23),
        summary_ru=(
            "Дистанционный творческий конкурс для дошкольников, школьников, студентов, педагогов и всех желающих. "
            "10 номинаций. Конкурс посвящён Году культуры в Республике Саха (Якутия)."
        ),
        summary_sah=(
            "Оҕо саадын иитиллээччилэригэр, оскуола үөрэнээччилэригэр, устудьуоннарга, учууталларга уонна "
            "баҕалаахтарга барыларыгар аналлаах дистанционнай айар куонкурус. 10 номинация. "
            "Куонкурус Саха Өрөспүүбүлүкэтин култуура сылыгар аналлаах."
        ),
    )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("contests", "0004_activate_initial_contest"),
    ]

    operations = [
        migrations.RunPython(update_live_contest, noop),
        migrations.AlterField(
            model_name="contestapplication",
            name="applicant_type",
            field=models.CharField(
                choices=[
                    ("representative", "Родитель или законный представитель ребёнка (до 14 лет)"),
                    ("self", "Заявитель подаёт за себя (14 лет и старше)"),
                ],
                max_length=20,
                verbose_name="Статус заявителя",
            ),
        ),
        migrations.RemoveField(
            model_name="contest",
            name="is_demo",
        ),
    ]
