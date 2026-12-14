import datetime

from django.db import migrations


def extend_current_contest(apps, schema_editor):
    Contest = apps.get_model("contests", "Contest")
    Contest.objects.filter(slug="tvorchestvo-bez-granic").update(
        ends_on=datetime.date(2027, 1, 15),
        results_on=None,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("contests", "0016_contestapplication_award_package_attempts_and_more"),
    ]

    operations = [
        migrations.RunPython(extend_current_contest, migrations.RunPython.noop),
    ]
