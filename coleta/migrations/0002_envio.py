import django.db.models.deletion
import django.db.models.functions.datetime
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


def _executar(schema_editor, sql):
    schema_editor.execute(sql)


def aplicar_isolamento(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    _executar(
        schema_editor,
        """
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON TABLE public.coleta_envio
            TO rondimob_web, rondimob_worker
        """,
    )
    _executar(
        schema_editor,
        "ALTER TABLE public.coleta_envio ENABLE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        "ALTER TABLE public.coleta_envio FORCE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        "DROP POLICY IF EXISTS conta_isola ON public.coleta_envio",
    )
    _executar(
        schema_editor,
        """
        CREATE POLICY conta_isola ON public.coleta_envio
        USING (conta_id::text = current_setting('app.conta_id', true))
        WITH CHECK (conta_id::text = current_setting('app.conta_id', true))
        """,
    )


def reverter_isolamento(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    _executar(
        schema_editor,
        "DROP POLICY IF EXISTS conta_isola ON public.coleta_envio",
    )
    _executar(
        schema_editor,
        "ALTER TABLE public.coleta_envio NO FORCE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        "ALTER TABLE public.coleta_envio DISABLE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        "REVOKE ALL ON TABLE public.coleta_envio FROM rondimob_web, rondimob_worker",
    )


class Migration(migrations.Migration):

    dependencies = [
        ("anuncios", "0001_initial"),
        ("coleta", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Envio",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("fato", models.CharField(max_length=16)),
                ("preco_novo", models.DecimalField(decimal_places=2, max_digits=14)),
                (
                    "criado_em",
                    models.DateTimeField(
                        db_default=django.db.models.functions.datetime.Now(),
                        default=django.utils.timezone.now,
                    ),
                ),
                (
                    "anuncio",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="envios",
                        to="anuncios.anuncio",
                    ),
                ),
                (
                    "conta",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="envios",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("fato", "novo")),
                        fields=("conta", "anuncio", "fato"),
                        name="envio_novo_uma_vez",
                    ),
                    models.UniqueConstraint(
                        fields=("conta", "anuncio", "fato", "preco_novo"),
                        name="envio_fato_e_preco",
                    ),
                ]
            },
        ),
        migrations.RunPython(aplicar_isolamento, reverter_isolamento),
    ]
