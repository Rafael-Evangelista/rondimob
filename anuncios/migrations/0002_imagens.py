from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("anuncios", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="anuncio",
            name="imagens",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
