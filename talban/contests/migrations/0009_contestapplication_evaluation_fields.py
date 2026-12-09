from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("contests", "0008_alter_contestapplication_payment_method"),
    ]

    operations = [
        migrations.AddField(
            model_name="contestapplication",
            name="evaluation_status",
            field=models.CharField(
                choices=[
                    ("pending", "Ожидает оценивания"),
                    ("completed", "Оценивание завершено"),
                ],
                default="pending",
                max_length=16,
                verbose_name="Статус оценивания",
            ),
        ),
        migrations.AddField(
            model_name="contestapplication",
            name="evaluation_result",
            field=models.CharField(
                blank=True,
                max_length=80,
                verbose_name="Место или результат",
            ),
        ),
        migrations.AddField(
            model_name="contestapplication",
            name="evaluation_comment",
            field=models.TextField(
                blank=True,
                verbose_name="Комментарий оценивания",
            ),
        ),
    ]
