from django.db import migrations


REMOVED_NOMINATIONS = (
    "Вокальное и музыкальное творчество",
    "Хореографическое творчество",
)


def remove_nominations(apps, schema_editor):
    Nomination = apps.get_model("contests", "Nomination")
    ContestApplication = apps.get_model("contests", "ContestApplication")
    qs = Nomination.objects.filter(name_ru__in=REMOVED_NOMINATIONS)
    if qs.exists():
        ContestApplication.objects.filter(nomination__in=qs).update(nomination=None)
        qs.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("contests", "0013_alter_contestapplication_payment_method"),
    ]

    operations = [
        migrations.RunPython(remove_nominations, migrations.RunPython.noop),
    ]
