from django.db import migrations


def hide_demo_contests(apps, schema_editor):
    Contest = apps.get_model("contests", "Contest")
    Contest.objects.filter(is_demo=True).update(is_published=False)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("contests", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(hide_demo_contests, noop),
    ]
