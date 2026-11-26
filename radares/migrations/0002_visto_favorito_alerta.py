import django.db.models.deletion
import django.db.models.functions.datetime
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


def _executar(schema_editor, sql):
    schema_editor.execute(sql)


def _isolar(schema_editor, tabela):
    _executar(
        schema_editor,
        f"""
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON TABLE public.{tabela}
            TO rondimob_web, rondimob_worker
        """,
    )
    _executar(
        schema_editor,
        f"ALTER TABLE public.{tabela} ENABLE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        f"ALTER TABLE public.{tabela} FORCE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        f"DROP POLICY IF EXISTS conta_isola ON public.{tabela}",
    )
    _executar(
        schema_editor,
        f"""
        CREATE POLICY conta_isola ON public.{tabela}
        USING (conta_id::text = current_setting('app.conta_id', true))
        WITH CHECK (conta_id::text = current_setting('app.conta_id', true))
        """,
    )


def _desisolar(schema_editor, tabela):
    _executar(
        schema_editor,
        f"DROP POLICY IF EXISTS conta_isola ON public.{tabela}",
    )
    _executar(
        schema_editor,
        f"ALTER TABLE public.{tabela} NO FORCE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        f"ALTER TABLE public.{tabela} DISABLE ROW LEVEL SECURITY",
    )
    _executar(
        schema_editor,
        f"REVOKE ALL ON TABLE public.{tabela} FROM rondimob_web, rondimob_worker",
    )


def aplicar_isolamento(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for tabela in ("radares_radarvisto", "radares_favorito", "radares_alerta"):
        _isolar(schema_editor, tabela)
    _executar(
        schema_editor,
        """
        CREATE OR REPLACE FUNCTION public.contas_com_aviso(p_frequencia text)
        RETURNS SETOF uuid
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public
        AS $$
            SELECT a.conta_id
            FROM public.radares_alerta AS a
            WHERE a.frequencia = p_frequencia;
        $$;
        """,
    )
    _executar(
        schema_editor,
        "REVOKE ALL ON FUNCTION public.contas_com_aviso(text) FROM PUBLIC",
    )
    _executar(
        schema_editor,
        "GRANT EXECUTE ON FUNCTION public.contas_com_aviso(text) TO rondimob_worker",
    )


def reverter_isolamento(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    _executar(
        schema_editor,
        "DROP FUNCTION IF EXISTS public.contas_com_aviso(text)",
    )
    for tabela in ("radares_alerta", "radares_favorito", "radares_radarvisto"):
        _desisolar(schema_editor, tabela)


class Migration(migrations.Migration):

    dependencies = [
        ("anuncios", "0001_initial"),
        ("radares", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="RadarVisto",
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
                (
                    "preco_anterior",
                    models.DecimalField(
                        blank=True, decimal_places=2, max_digits=14, null=True
                    ),
                ),
                ("preco_novo", models.DecimalField(decimal_places=2, max_digits=14)),
                (
                    "diferenca",
                    models.DecimalField(
                        blank=True, decimal_places=2, max_digits=14, null=True
                    ),
                ),
                (
                    "percentual",
                    models.DecimalField(
                        blank=True, decimal_places=2, max_digits=8, null=True
                    ),
                ),
                ("coletado_em", models.DateTimeField()),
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
                        related_name="vistos",
                        to="anuncios.anuncio",
                    ),
                ),
                (
                    "conta",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vistos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "radar",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vistos",
                        to="radares.radar",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("radar", "anuncio", "fato", "preco_novo"),
                        name="radar_visto_fato_e_preco",
                    )
                ]
            },
        ),
        migrations.CreateModel(
            name="Favorito",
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
                (
                    "anuncio",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="favoritos",
                        to="anuncios.anuncio",
                    ),
                ),
                (
                    "conta",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="favoritos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("conta", "anuncio"),
                        name="favorito_conta_anuncio",
                    )
                ]
            },
        ),
        migrations.CreateModel(
            name="Alerta",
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
                ("aviso_novo", models.BooleanField(default=True)),
                ("aviso_reducao", models.BooleanField(default=True)),
                (
                    "frequencia",
                    models.CharField(default="diaria", max_length=16),
                ),
                (
                    "conta",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="alerta",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.RunPython(aplicar_isolamento, reverter_isolamento),
    ]
