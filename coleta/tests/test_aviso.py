import io
from contextlib import redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from anuncios.models import Anuncio
from coleta.models import Envio, Falha
from coleta.tasks import coletar_zap, produzir_avisos
from config.settings import (
    CELERY_BEAT_SCHEDULE,
    CELERY_TASK_ROUTES,
    CELERY_TIMEZONE,
)
from contas.models import Conta
from radares.models import Alerta, Radar, RadarVisto

SENHA = "senha-segura"
INSTANTE = datetime(2026, 3, 10, 15, 0, tzinfo=timezone.utc)


def _criar(email):
    return Conta.objects.create_user(
        email=email,
        password=SENHA,
        tipo=Conta.TIPO_CORRETOR,
        nome="Ana Lima",
    )


def _entrar(cliente, conta):
    resposta = cliente.post("/entrar/", {"email": conta.email, "senha": SENHA})
    if resposta.status_code != 302:
        raise AssertionError(resposta.status_code)


def _anuncio(externo, url, preco):
    return Anuncio.objects.create(
        fonte="zap",
        identificador_externo=externo,
        url=url,
        preco=preco,
        cidade="santo andré",
        bairro="centro",
        tipo="apartamento",
        imobiliaria="alfa",
        coletado_em=INSTANTE,
    )


def _visto(conta, radar, anuncio, fato, anterior=None):
    diferenca = None if anterior is None else anuncio.preco - anterior
    return RadarVisto.objects.create(
        conta=conta,
        radar=radar,
        anuncio=anuncio,
        fato=fato,
        preco_anterior=anterior,
        preco_novo=anuncio.preco,
        diferenca=diferenca,
        coletado_em=anuncio.coletado_em,
    )


def _linhas(saida):
    return [
        linha
        for linha in saida.getvalue().splitlines()
        if linha.startswith("aviso ")
    ]


class AvisoTests(TestCase):
    def test_notice_once_per_listing_and_fact(self):
        conta = _criar("aviso@exemplo.com")
        _entrar(self.client, conta)
        radar = Radar.objects.create(conta=conta, cidade="Santo André")
        anuncio = _anuncio(
            "ext-aviso",
            "https://exemplo.invalid/aviso",
            Decimal("650000.00"),
        )
        self.client.post(
            "/area/alerta/",
            {
                "aviso_novo": "on",
                "aviso_reducao": "on",
                "frequencia": "diaria",
            },
        )
        self.assertEqual(Envio.objects.count(), 0)
        with patch("coleta.tasks.produzir_avisos.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        delay.assert_not_called()
        self.assertEqual(Envio.objects.count(), 0)
        self.assertEqual(RadarVisto.objects.filter(fato=RadarVisto.FATO_NOVO).count(), 1)

        Envio.objects.create(
            conta=conta,
            anuncio=anuncio,
            fato=Envio.FATO_NOVO,
            preco_novo=anuncio.preco,
        )
        queda = _anuncio(
            "ext-queda",
            "https://exemplo.invalid/queda",
            Decimal("500000.00"),
        )
        _visto(conta, radar, queda, RadarVisto.FATO_REDUCAO, Decimal("600000.00"))

        saida = io.StringIO()
        with redirect_stdout(saida):
            produzir_avisos(frequencia="diaria")
        self.assertEqual(
            _linhas(saida),
            ["aviso conta=%s link=%s" % (conta.pk, queda.url)],
        )
        self.assertEqual(Envio.objects.filter(fato=Envio.FATO_NOVO).count(), 1)
        self.assertEqual(Envio.objects.filter(fato=Envio.FATO_REDUCAO).count(), 1)
        self.assertEqual(
            Envio.objects.get(fato=Envio.FATO_REDUCAO).preco_novo,
            Decimal("500000.00"),
        )

        repetida = io.StringIO()
        with redirect_stdout(repetida):
            produzir_avisos(frequencia="diaria")
        self.assertEqual(_linhas(repetida), [])
        self.assertEqual(Envio.objects.count(), 2)

        queda.preco = Decimal("450000.00")
        queda.save(update_fields=["preco"])
        _visto(conta, radar, queda, RadarVisto.FATO_REDUCAO, Decimal("500000.00"))
        outra = io.StringIO()
        with redirect_stdout(outra):
            produzir_avisos(frequencia="diaria")
        self.assertEqual(
            _linhas(outra),
            ["aviso conta=%s link=%s" % (conta.pk, queda.url)],
        )
        self.assertEqual(Envio.objects.filter(fato=Envio.FATO_REDUCAO).count(), 2)

        alerta = Alerta.objects.get(conta=conta)
        alerta.aviso_novo = False
        alerta.aviso_reducao = False
        alerta.save()
        novo = _anuncio(
            "ext-mudo",
            "https://exemplo.invalid/mudo",
            Decimal("100000.00"),
        )
        _visto(conta, radar, novo, RadarVisto.FATO_NOVO)
        mudo = io.StringIO()
        with redirect_stdout(mudo):
            produzir_avisos(frequencia="diaria")
        self.assertEqual(_linhas(mudo), [])
        self.assertFalse(Envio.objects.filter(anuncio=novo).exists())
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_print_failure_writes_no_envio_and_keeps_the_site_up(self):
        conta = _criar("falha-aviso@exemplo.com")
        radar = Radar.objects.create(conta=conta, cidade="Santo André")
        anuncio = _anuncio(
            "ext-falha",
            "https://exemplo.invalid/falha",
            Decimal("650000.00"),
        )
        seguinte = _anuncio(
            "ext-segue",
            "https://exemplo.invalid/segue",
            Decimal("640000.00"),
        )
        Alerta.objects.create(conta=conta, frequencia=Alerta.FREQUENCIA_DIARIA)
        _visto(conta, radar, anuncio, RadarVisto.FATO_NOVO)
        _visto(conta, radar, seguinte, RadarVisto.FATO_NOVO)
        real = print
        estado = {"n": 0}

        def falha_ao_imprimir(*args, **kwargs):
            texto = args[0] if args else ""
            if str(texto).startswith("aviso conta="):
                estado["n"] += 1
                if estado["n"] == 1:
                    raise OSError("quebrado")
            return real(*args, **kwargs)

        saida = io.StringIO()
        with redirect_stdout(saida):
            with patch("builtins.print", side_effect=falha_ao_imprimir):
                with self.assertLogs("coleta.tasks", level="ERROR") as logs:
                    produzir_avisos(frequencia="diaria")
        self.assertFalse(Envio.objects.filter(anuncio=anuncio).exists())
        self.assertEqual(Envio.objects.get().anuncio, seguinte)
        self.assertEqual(
            _linhas(saida),
            ["aviso conta=%s link=%s" % (conta.pk, seguinte.url)],
        )
        self.assertEqual(Falha.objects.count(), 0)
        self.assertTrue(any("quebrado" in mensagem for mensagem in logs.output))
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_immediate_search_enqueues_after_commit_without_inserting_envio(self):
        conta = _criar("imediato@exemplo.com")
        _entrar(self.client, conta)
        radar = Radar.objects.create(conta=conta, cidade="Santo André")
        anuncio = _anuncio(
            "ext-imediato",
            "https://exemplo.invalid/imediato",
            Decimal("650000.00"),
        )
        self.client.post(
            "/area/alerta/",
            {"aviso_novo": "on", "aviso_reducao": "on", "frequencia": "imediato"},
        )
        with patch("coleta.tasks.produzir_avisos.delay") as delay:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                resposta = self.client.post(f"/area/radares/{radar.id}/pesquisar/")
            delay.assert_not_called()
            self.assertEqual(len(callbacks), 1)
            callbacks[0]()
        self.assertEqual(resposta.status_code, 302)
        delay.assert_called_once_with(str(conta.pk))
        self.assertEqual(Envio.objects.count(), 0)
        self.assertEqual(RadarVisto.objects.count(), 1)
        saida = io.StringIO()
        with redirect_stdout(saida):
            produzir_avisos(str(conta.pk))
        self.assertEqual(
            _linhas(saida),
            ["aviso conta=%s link=%s" % (conta.pk, anuncio.url)],
        )
        self.assertEqual(Envio.objects.get().anuncio, anuncio)

    def test_two_radars_marking_the_same_listing_print_once(self):
        conta = _criar("dois-radares@exemplo.com")
        primeiro = Radar.objects.create(conta=conta, cidade="Santo André")
        segundo = Radar.objects.create(conta=conta, cidade="Santo André")
        anuncio = _anuncio(
            "ext-dois",
            "https://exemplo.invalid/dois",
            Decimal("650000.00"),
        )
        Alerta.objects.create(conta=conta, frequencia=Alerta.FREQUENCIA_DIARIA)
        _visto(conta, primeiro, anuncio, RadarVisto.FATO_NOVO)
        _visto(conta, segundo, anuncio, RadarVisto.FATO_NOVO)
        saida = io.StringIO()
        with redirect_stdout(saida):
            produzir_avisos(frequencia="diaria")
        self.assertEqual(
            _linhas(saida),
            ["aviso conta=%s link=%s" % (conta.pk, anuncio.url)],
        )
        self.assertEqual(Envio.objects.count(), 1)

    def test_collection_does_not_spend_or_write_a_seen_row(self):
        conta = _criar("coleta-aviso@exemplo.com")
        antes = conta.pesquisas_gratis_usadas
        with redirect_stdout(io.StringIO()):
            coletar_zap()
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, antes)
        self.assertEqual(RadarVisto.objects.count(), 0)
        self.assertEqual(Envio.objects.count(), 0)


class AgendaTests(SimpleTestCase):
    def test_beat_runs_daily_and_monday_at_eight_in_sao_paulo(self):
        self.assertEqual(CELERY_TIMEZONE, "America/Sao_Paulo")
        diario = CELERY_BEAT_SCHEDULE["avisos-diarios"]
        semanal = CELERY_BEAT_SCHEDULE["avisos-semanais"]
        self.assertEqual(diario["task"], "coleta.tasks.produzir_avisos")
        self.assertEqual(semanal["task"], "coleta.tasks.produzir_avisos")
        self.assertEqual(diario["kwargs"], {"frequencia": "diaria"})
        self.assertEqual(semanal["kwargs"], {"frequencia": "semanal"})
        self.assertEqual(set(diario["schedule"].hour), {8})
        self.assertEqual(set(diario["schedule"].minute), {0})
        self.assertEqual(set(semanal["schedule"].hour), {8})
        self.assertEqual(set(semanal["schedule"].minute), {0})
        self.assertEqual(set(semanal["schedule"].day_of_week), {1})
        self.assertIn(3, set(diario["schedule"].day_of_week))
        self.assertEqual(
            CELERY_TASK_ROUTES["coleta.tasks.coletar_zap"],
            {"queue": "zap"},
        )
        self.assertEqual(
            CELERY_TASK_ROUTES["coleta.tasks.coletar_viva_real"],
            {"queue": "viva-real"},
        )
        self.assertEqual(
            CELERY_TASK_ROUTES["coleta.tasks.coletar_olx"],
            {"queue": "olx"},
        )
        self.assertEqual(
            CELERY_TASK_ROUTES["coleta.tasks.produzir_avisos"],
            {"queue": "celery"},
        )
