from django.db import migrations, models


def populate_operator_details(apps, schema_editor):
    SiteSettings = apps.get_model("core", "SiteSettings")
    for site in SiteSettings.objects.all():
        updated = []
        if not site.operator_name or site.operator_name == "ИП [ФИО]":
            site.operator_name = "ИП Кузьмина Ангелина Афанасьевна"
            updated.append("operator_name")
        if not site.operator_inn or site.operator_inn == "[ИНН]":
            site.operator_inn = "141002587200"
            updated.append("operator_inn")
        if not site.operator_ogrnip or site.operator_ogrnip == "[ОГРНИП]":
            site.operator_ogrnip = "326140000073542"
            updated.append("operator_ogrnip")
        if not site.operator_address:
            site.operator_address = "г. Якутск"
            updated.append("operator_address")
        if not site.operator_email:
            site.operator_email = "skazki_82@mail.ru"
            updated.append("operator_email")
        if updated:
            site.save(update_fields=updated)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_sitesettings_google_verification_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="operator_address",
            field=models.CharField(blank=True, default="г. Якутск", max_length=200, verbose_name="Адрес организатора"),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="operator_email",
            field=models.EmailField(blank=True, default="skazki_82@mail.ru", max_length=254, verbose_name="E-mail организатора и по вопросам ПДн"),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="operator_inn",
            field=models.CharField(blank=True, default="141002587200", max_length=30, verbose_name="ИНН организатора"),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="operator_name",
            field=models.CharField(blank=True, default="ИП Кузьмина Ангелина Афанасьевна", help_text="Показывается на странице «О сайте» и в правовых документах.", max_length=200, verbose_name="Организатор конкурсов (ИП / ФИО)"),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="operator_ogrnip",
            field=models.CharField(blank=True, default="326140000073542", max_length=30, verbose_name="ОГРНИП организатора"),
        ),
        migrations.RunPython(populate_operator_details, noop),
    ]
