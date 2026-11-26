from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from django.test import Client, TestCase

from anuncios.models import Anuncio
from coleta.models import Envio
from contas.cota import ativar_plano, pode_pesquisar
from contas.models import Conta
from radares.models import Alerta, Favorito, Radar, RadarVisto
from radares.pesquisa import executar_pesquisa

SENHA = "senha-segura"
INSTANTE = datetime(2026, 3, 10, 15, 0, tzinfo=timezone.utc)
INSTANTE_NOVO = datetime(2026, 3, 11, 15, 0, tzinfo=timezone.utc)


def _criar(**kwargs):
    dados = {
        "email": "ana@exemplo.com",
        "password": SENHA,
        "tipo": Conta.TIPO_CORRETOR,
        "nome": "Ana Lima",
        "telefone": "11987654321",
        "creci": "123456-SP",
    }
    dados.update(kwargs)
    return Conta.objects.create_user(**dados)


def _entrar(cliente, conta):
    resposta = cliente.post("/entrar/", {"email": conta.email, "senha": SENHA})
    if resposta.status_code != 302:
        raise AssertionError(resposta.status_code)
    return resposta


def _anuncio(**kwargs):
    dados = {
        "fonte": "zap",
        "identificador_externo": "ext-1",
        "url": "https://exemplo.invalid/anuncio/1",
        "preco": Decimal("650000.00"),
        "cidade": "santo andré",
        "bairro": "centro",
        "tipo": "apartamento",
        "imobiliaria": "alfa",
        "area": Decimal("70.00"),
        "quartos": 2,
        "vagas": 1,
        "coletado_em": INSTANTE,
    }
    dados.update(kwargs)
    return Anuncio.objects.create(**dados)


def _radar(conta, **kwargs):
    dados = {"conta": conta, "cidade": "Santo André"}
    dados.update(kwargs)
    return Radar.objects.create(**dados)


class PesquisaTests(TestCase):
    def test_new_listing_spends_once_and_is_not_new_again(self):
        conta = _criar()
        _entrar(self.client, conta)
        radar = _radar(
            conta,
            tipo="apartamento",
            preco_maximo=Decimal("800000"),
        )
        anuncio = _anuncio()
        outro = _anuncio(
            identificador_externo="ext-fora",
            url="https://exemplo.invalid/anuncio/fora",
            cidade="diadema",
        )
        texto = _anuncio(
            identificador_externo="ext-texto",
            url="https://exemplo.invalid/anuncio/texto",
            tipo="casa",
        )
        numero = _anuncio(
            identificador_externo="ext-numero",
            url="https://exemplo.invalid/anuncio/numero",
            preco=Decimal("900000.00"),
        )
        primeira = self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        self.assertRedirects(primeira, "/area/")
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 1)
        visto = RadarVisto.objects.get()
        self.assertEqual(visto.fato, RadarVisto.FATO_NOVO)
        self.assertEqual(visto.anuncio, anuncio)
        self.assertEqual(visto.radar, radar)
        self.assertEqual(visto.preco_novo, Decimal("650000.00"))
        self.assertIsNone(visto.preco_anterior)
        self.assertEqual(visto.coletado_em, anuncio.coletado_em)
        self.assertFalse(RadarVisto.objects.filter(anuncio=outro).exists())
        self.assertFalse(RadarVisto.objects.filter(anuncio=texto).exists())
        self.assertFalse(RadarVisto.objects.filter(anuncio=numero).exists())

        segunda = self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        self.assertRedirects(segunda, "/area/")
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 2)
        self.assertEqual(RadarVisto.objects.filter(fato=RadarVisto.FATO_NOVO).count(), 1)
        area = self.client.get("/area/")
        self.assertContains(area, "Novos: 1")
        self.assertContains(area, "Oportunidades: 1")
        self.assertContains(area, anuncio.url)
        self.assertEqual(area.content.decode().count("<p>novo</p>"), 1)
        self.assertNotContains(area, outro.url)

    def test_same_transaction_rolls_the_spend_back_when_the_row_fails(self):
        conta = _criar(email="atomica@exemplo.com")
        radar = _radar(conta)
        _anuncio(identificador_externo="ext-atomica")
        with patch(
            "radares.pesquisa.RadarVisto.objects.create",
            side_effect=RuntimeError("falha"),
        ):
            with self.assertRaises(RuntimeError):
                executar_pesquisa(conta, radar)
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 0)
        self.assertEqual(RadarVisto.objects.count(), 0)

    def test_price_drop_records_difference_percent_and_date(self):
        conta = _criar(email="queda@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        anuncio = _anuncio(identificador_externo="ext-queda")
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        anuncio.preco = Decimal("600000.00")
        anuncio.coletado_em = INSTANTE_NOVO
        anuncio.save(update_fields=["preco", "coletado_em"])
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        queda = RadarVisto.objects.get(fato=RadarVisto.FATO_REDUCAO)
        self.assertEqual(queda.preco_anterior, Decimal("650000.00"))
        self.assertEqual(queda.preco_novo, Decimal("600000.00"))
        self.assertEqual(queda.diferenca, Decimal("-50000.00"))
        self.assertEqual(queda.percentual, Decimal("-7.69"))
        self.assertEqual(queda.coletado_em, INSTANTE_NOVO)
        area = self.client.get("/area/")
        self.assertContains(area, "-50000.00")
        self.assertContains(area, "-7.69")
        self.assertContains(area, "11/03/2026")
        self.assertContains(area, "Reduções: 1")
        self.assertContains(area, "Oportunidades: 1")
        anuncio.preco = Decimal("550000.00")
        anuncio.save(update_fields=["preco"])
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        seguinte = RadarVisto.objects.get(
            fato=RadarVisto.FATO_REDUCAO,
            preco_novo=Decimal("550000.00"),
        )
        self.assertEqual(seguinte.preco_anterior, Decimal("600000.00"))
        self.assertEqual(seguinte.diferenca, Decimal("-50000.00"))

    def test_price_rise_is_stored_and_is_not_a_drop(self):
        conta = _criar(email="alta@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        anuncio = _anuncio(identificador_externo="ext-alta")
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        anuncio.preco = Decimal("700000.00")
        anuncio.coletado_em = INSTANTE_NOVO
        anuncio.save(update_fields=["preco", "coletado_em"])
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        alta = RadarVisto.objects.get(fato=RadarVisto.FATO_ALTA)
        self.assertEqual(alta.preco_anterior, Decimal("650000.00"))
        self.assertEqual(alta.preco_novo, Decimal("700000.00"))
        self.assertEqual(alta.diferenca, Decimal("50000.00"))
        area = self.client.get("/area/")
        self.assertContains(area, "alta")
        self.assertContains(area, "Novos: 1")
        self.assertContains(area, "Reduções: 0")
        self.assertContains(area, "Oportunidades: 1")
        self.assertEqual(RadarVisto.objects.filter(fato=RadarVisto.FATO_REDUCAO).count(), 0)

    def test_previous_price_zero_leaves_the_percent_empty(self):
        conta = _criar(email="zero@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        anuncio = _anuncio(
            identificador_externo="ext-zero",
            preco=Decimal("0.00"),
        )
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        anuncio.preco = Decimal("100.00")
        anuncio.save(update_fields=["preco"])
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        alta = RadarVisto.objects.get(fato=RadarVisto.FATO_ALTA)
        self.assertEqual(alta.diferenca, Decimal("100.00"))
        self.assertIsNone(alta.percentual)

    def test_refused_search_keeps_rows_and_quota(self):
        conta = _criar(email="recusa@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        anuncio = _anuncio(identificador_externo="ext-recusa")
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        conta.pesquisas_gratis_usadas = 10
        conta.save(update_fields=["pesquisas_gratis_usadas"])
        anuncio.preco = Decimal("600000.00")
        anuncio.save(update_fields=["preco"])
        recusa = self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        self.assertRedirects(recusa, "/area/?recusada=1")
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 10)
        self.assertEqual(RadarVisto.objects.count(), 1)
        self.assertFalse(pode_pesquisar(conta))
        area = self.client.get("/area/?recusada=1")
        self.assertContains(area, "Uma pesquisa nova foi recusada.")
        self.assertContains(area, anuncio.url)
        self.assertContains(area, "Novos: 1")

        paga = _criar(email="paga-recusa@exemplo.com")
        ativar_plano(paga, Conta.PLANO_PADRAO)
        paga.pesquisas_mes_usadas = 30
        paga.save(update_fields=["pesquisas_mes_usadas"])
        _entrar(self.client, paga)
        radar_pago = _radar(paga)
        guardado = _anuncio(
            identificador_externo="ext-paga",
            url="https://exemplo.invalid/anuncio/paga",
        )
        RadarVisto.objects.create(
            conta=paga,
            radar=radar_pago,
            anuncio=guardado,
            fato=RadarVisto.FATO_NOVO,
            preco_novo=guardado.preco,
            coletado_em=guardado.coletado_em,
        )
        usadas = paga.pesquisas_mes_usadas
        recusa_paga = self.client.post(f"/area/radares/{radar_pago.id}/pesquisar/")
        self.assertRedirects(recusa_paga, "/area/?recusada=1")
        paga.refresh_from_db()
        self.assertEqual(paga.pesquisas_mes_usadas, usadas)
        self.assertEqual(RadarVisto.objects.filter(conta=paga).count(), 1)
        area_paga = self.client.get("/area/?recusada=1")
        self.assertContains(area_paga, "Uma pesquisa nova foi recusada.")
        self.assertContains(area_paga, "Resultados")
        self.assertContains(area_paga, guardado.url)
        favorito = self.client.post("/area/favoritos/", {"anuncio": str(guardado.id)})
        self.assertRedirects(favorito, "/area/")
        self.assertEqual(Favorito.objects.filter(conta=paga).count(), 1)
        aviso = self.client.post(
            "/area/alerta/",
            {"aviso_novo": "on", "aviso_reducao": "on", "frequencia": "semanal"},
        )
        self.assertEqual(aviso.status_code, 200)
        self.assertEqual(
            Alerta.objects.get(conta=paga).frequencia,
            Alerta.FREQUENCIA_SEMANAL,
        )
        paga.refresh_from_db()
        self.assertEqual(paga.pesquisas_mes_usadas, usadas)

    def test_reopen_does_not_spend(self):
        conta = _criar(email="reabre@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        anuncio = _anuncio(identificador_externo="ext-reabre")
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 1)
        with patch("radares.pesquisa.aceitar_pesquisa") as aceitar:
            area = self.client.get("/area/")
            self.client.get("/")
        aceitar.assert_not_called()
        self.assertContains(area, f'href="{anuncio.url}"')
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 1)
        self.assertEqual(Envio.objects.count(), 0)

    def test_filters_keep_matches_and_an_empty_account_is_zero(self):
        conta = _criar(email="filtro@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        outro_radar = _radar(conta, cidade="Diadema")
        centro = _anuncio(
            identificador_externo="ext-centro",
            url="https://exemplo.invalid/centro",
            bairro="centro",
            tipo="apartamento",
            preco=Decimal("400000.00"),
            area=Decimal("50.00"),
            quartos=2,
        )
        casa = _anuncio(
            identificador_externo="ext-casa",
            url="https://exemplo.invalid/casa",
            bairro="jardim",
            tipo="casa",
            fonte="olx",
            imobiliaria="Beta",
            preco=Decimal("900000.00"),
            area=Decimal("120.00"),
            quartos=4,
        )
        portal = _anuncio(
            identificador_externo="ext-portal",
            url="https://exemplo.invalid/portal",
            fonte="quintoandar",
            imobiliaria="quintoandar",
            bairro="campestre",
            tipo="apartamento",
            preco=Decimal("700000.00"),
            area=Decimal("40.00"),
            quartos=2,
        )
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        casa.preco = Decimal("800000.00")
        casa.save(update_fields=["preco"])
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        RadarVisto.objects.create(
            conta=conta,
            radar=outro_radar,
            anuncio=centro,
            fato=RadarVisto.FATO_NOVO,
            preco_novo=centro.preco,
            coletado_em=centro.coletado_em,
        )
        por_bairro = self.client.get("/area/", {"bairro": "CENTRO"})
        self.assertContains(por_bairro, centro.url)
        self.assertNotContains(por_bairro, casa.url)
        por_preco = self.client.get("/area/", {"preco_max": "500000"})
        self.assertContains(por_preco, centro.url)
        self.assertNotContains(por_preco, casa.url)
        por_preco_min = self.client.get("/area/", {"preco_min": "500000"})
        self.assertContains(por_preco_min, casa.url)
        self.assertNotContains(por_preco_min, centro.url)
        por_tipo = self.client.get("/area/", {"tipo": "Casa"})
        self.assertContains(por_tipo, casa.url)
        self.assertNotContains(por_tipo, centro.url)
        por_quartos = self.client.get("/area/", {"quartos": "3"})
        self.assertContains(por_quartos, casa.url)
        self.assertNotContains(por_quartos, centro.url)
        por_area = self.client.get("/area/", {"area_min": "100"})
        self.assertContains(por_area, casa.url)
        self.assertNotContains(por_area, centro.url)
        por_area_max = self.client.get("/area/", {"area_max": "80"})
        self.assertContains(por_area_max, centro.url)
        self.assertNotContains(por_area_max, casa.url)
        por_radar = self.client.get("/area/", {"radar": str(outro_radar.id)})
        self.assertContains(por_radar, centro.url)
        self.assertNotContains(por_radar, casa.url)
        por_fonte = self.client.get("/area/", {"fonte": "OLX"})
        self.assertContains(por_fonte, casa.url)
        self.assertNotContains(por_fonte, centro.url)
        self.assertContains(por_fonte, 'value="olx" selected')
        self.assertContains(por_fonte, "QuintoAndar")
        por_agencia = self.client.get("/area/", {"imobiliaria": "beta"})
        self.assertContains(por_agencia, casa.url)
        self.assertNotContains(por_agencia, centro.url)
        self.assertNotContains(por_agencia, portal.url)
        self.assertContains(por_agencia, 'value="beta" selected')
        bloco_agencia = (
            por_agencia.content.decode()
            .split('id="filtro-imobiliaria"', 1)[1]
            .split("</select>", 1)[0]
        )
        self.assertNotIn("quintoandar", bloco_agencia)
        self.assertIn("Alfa", bloco_agencia)
        self.assertIn("Beta", bloco_agencia)
        so_novos = self.client.get("/area/", {"somente_novos": "1"})
        self.assertContains(so_novos, "<p>novo</p>")
        self.assertNotContains(so_novos, "<p>reducao</p>")
        so_queda = self.client.get("/area/", {"somente_reducao": "1"})
        self.assertContains(so_queda, "<p>reducao</p>")
        self.assertNotContains(so_queda, "<p>novo</p>")
        self.assertNotContains(so_queda, "<p>alta</p>")

        vazia = _criar(email="vazia@exemplo.com")
        cliente = Client()
        _entrar(cliente, vazia)
        area = cliente.get("/area/")
        self.assertContains(area, "Novos: 0")
        self.assertContains(area, "Reduções: 0")
        self.assertContains(area, "Oportunidades: 0")
        self.assertContains(area, "Nenhum anúncio gravado combina com este radar.")
        self.assertNotContains(area, "<article>")
        self.assertNotContains(area, centro.url)
        self.assertNotContains(area, casa.url)

    def test_other_account_stays_hidden(self):
        dona = _criar(email="dona@exemplo.com")
        radar = _radar(dona)
        anuncio = _anuncio(identificador_externo="ext-dona", url="https://exemplo.invalid/dona")
        RadarVisto.objects.create(
            conta=dona,
            radar=radar,
            anuncio=anuncio,
            fato=RadarVisto.FATO_NOVO,
            preco_novo=anuncio.preco,
            coletado_em=anuncio.coletado_em,
        )
        Favorito.objects.create(conta=dona, anuncio=anuncio)
        Alerta.objects.create(conta=dona, frequencia=Alerta.FREQUENCIA_SEMANAL)
        Envio.objects.create(
            conta=dona,
            anuncio=anuncio,
            fato=Envio.FATO_NOVO,
            preco_novo=anuncio.preco,
        )
        ana = _criar(email="ana-outra@exemplo.com")
        _entrar(self.client, ana)
        radar_ana = _radar(ana)
        area = self.client.get("/area/")
        self.assertNotContains(area, anuncio.url)
        self.assertContains(area, "Novos: 0")
        self.assertContains(area, "Oportunidades: 0")
        aviso = self.client.get("/area/alerta/")
        self.assertNotContains(aviso, 'value="semanal" selected')
        self.assertContains(aviso, 'value="diaria" selected')
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        self.assertEqual(RadarVisto.objects.filter(conta=dona).count(), 1)
        self.assertEqual(RadarVisto.objects.filter(conta=ana).count(), 0)
        ana.refresh_from_db()
        self.assertEqual(ana.pesquisas_gratis_usadas, 0)
        self.client.post(f"/area/radares/{radar_ana.id}/pesquisar/")
        ana.refresh_from_db()
        self.assertEqual(ana.pesquisas_gratis_usadas, 1)
        self.assertEqual(RadarVisto.objects.filter(conta=dona).count(), 1)
        self.assertEqual(Favorito.objects.filter(conta=dona).count(), 1)
        self.assertEqual(Alerta.objects.get(conta=dona).frequencia, Alerta.FREQUENCIA_SEMANAL)
        self.assertEqual(Envio.objects.filter(conta=dona).count(), 1)
        self.assertEqual(Envio.objects.filter(conta=ana).count(), 0)


class FavoritoTests(TestCase):
    def test_favorite_points_at_the_listing_and_refused_cases_write_nothing(self):
        conta = _criar(email="favorito@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        anuncio = _anuncio(identificador_externo="ext-fav", url="https://exemplo.invalid/fav")
        self.client.post(f"/area/radares/{radar.id}/pesquisar/")
        conta.refresh_from_db()
        usadas = conta.pesquisas_gratis_usadas
        gravado = self.client.post("/area/favoritos/", {"anuncio": str(anuncio.id)})
        self.assertRedirects(gravado, "/area/")
        favorito = Favorito.objects.get()
        self.assertIsNotNone(favorito.id)
        self.assertEqual(favorito.anuncio_id, anuncio.id)
        self.assertEqual(favorito.conta, conta)
        area = self.client.get("/area/")
        self.assertContains(area, f'href="{anuncio.url}"')
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, usadas)
        self.assertEqual(Envio.objects.count(), 0)

        removido = self.client.post(f"/area/favoritos/{favorito.id}/remover/")
        self.assertRedirects(removido, "/area/")
        self.assertEqual(Favorito.objects.count(), 0)
        vazio = self.client.get("/area/")
        self.assertContains(vazio, "Favoritos")
        self.assertNotContains(vazio, f'action="/area/favoritos/{favorito.id}/remover/"')

        invisivel = _anuncio(
            identificador_externo="ext-invisivel",
            url="https://exemplo.invalid/invisivel",
        )
        recusado = self.client.post("/area/favoritos/", {"anuncio": str(invisivel.id)})
        self.assertRedirects(recusado, "/area/")
        self.assertEqual(Favorito.objects.count(), 0)

        self.client.post("/area/favoritos/", {"anuncio": str(anuncio.id)})
        self.assertEqual(Favorito.objects.count(), 1)
        conta.pesquisas_gratis_usadas = 10
        conta.save(update_fields=["pesquisas_gratis_usadas"])
        bloqueado = self.client.post("/area/favoritos/", {"anuncio": str(anuncio.id)})
        self.assertRedirects(bloqueado, "/area/")
        self.assertEqual(Favorito.objects.filter(conta=conta).count(), 1)


class AlertaTests(TestCase):
    def test_alert_defaults_to_daily_and_a_refused_gate_does_not_save(self):
        conta = _criar(email="alerta@exemplo.com")
        _entrar(self.client, conta)
        formulario = self.client.get("/area/alerta/")
        self.assertContains(formulario, "Anúncios novos")
        self.assertContains(formulario, "Redução de preço")
        self.assertContains(formulario, 'value="diaria" selected')
        self.assertContains(formulario, "checked")
        self.assertEqual(Alerta.objects.count(), 0)

        salvo = self.client.post(
            "/area/alerta/",
            {"frequencia": "imediato"},
        )
        self.assertEqual(salvo.status_code, 200)
        alerta = Alerta.objects.get(conta=conta)
        self.assertFalse(alerta.aviso_novo)
        self.assertFalse(alerta.aviso_reducao)
        self.assertEqual(alerta.frequencia, Alerta.FREQUENCIA_IMEDIATA)
        self.assertEqual(Envio.objects.count(), 0)
        self.assertContains(salvo, 'value="imediato" selected')
        conta.refresh_from_db()
        self.assertEqual(conta.pesquisas_gratis_usadas, 0)

        outra = _criar(email="alerta-b@exemplo.com")
        Alerta.objects.create(
            conta=outra,
            aviso_novo=True,
            aviso_reducao=True,
            frequencia=Alerta.FREQUENCIA_SEMANAL,
        )
        conta.pesquisas_gratis_usadas = 10
        conta.save(update_fields=["pesquisas_gratis_usadas"])
        bloqueado = self.client.post(
            "/area/alerta/",
            {"aviso_novo": "on", "aviso_reducao": "on", "frequencia": "semanal"},
        )
        self.assertEqual(bloqueado.status_code, 200)
        alerta.refresh_from_db()
        self.assertFalse(alerta.aviso_novo)
        self.assertEqual(alerta.frequencia, Alerta.FREQUENCIA_IMEDIATA)
        self.assertEqual(
            Alerta.objects.get(conta=outra).frequencia,
            Alerta.FREQUENCIA_SEMANAL,
        )
        self.assertEqual(Envio.objects.count(), 0)
        self.assertContains(bloqueado, 'value="imediato" selected')


class PaginacaoTests(TestCase):
    def test_area_splits_found_listings_and_keeps_the_totals(self):
        conta = _criar(email="pagina@exemplo.com")
        _entrar(self.client, conta)
        radar = _radar(conta)
        for indice in range(14):
            anuncio = _anuncio(
                identificador_externo=f"ext-{indice}",
                url=f"https://exemplo.invalid/anuncio/{indice}",
                bairro="vila" if indice == 0 else "centro",
            )
            RadarVisto.objects.create(
                conta=conta,
                radar=radar,
                anuncio=anuncio,
                fato=RadarVisto.FATO_NOVO,
                preco_novo=anuncio.preco,
                coletado_em=anuncio.coletado_em,
                criado_em=datetime(2026, 3, 1, 0, indice, tzinfo=timezone.utc),
            )

        primeira = self.client.get("/area/")
        self.assertContains(primeira, "Novos: 14")
        self.assertContains(primeira, "Página 1 de 2")
        self.assertContains(primeira, ">Próxima</a>")
        self.assertNotContains(primeira, ">Anterior</a>")
        self.assertContains(primeira, "https://exemplo.invalid/anuncio/13")
        self.assertNotContains(primeira, "https://exemplo.invalid/anuncio/0")
        self.assertEqual(primeira.content.count(b'class="listing"'), 12)
        self.assertNotContains(primeira, "recusada=1")

        segunda = self.client.get("/area/?pagina=2&bairro=centro&recusada=1")
        self.assertContains(segunda, "Página 2 de 2")
        self.assertContains(segunda, 'href="/area/?bairro=centro&amp;pagina=1"')
        self.assertContains(segunda, ">Anterior</a>")
        self.assertNotContains(segunda, ">Próxima</a>")
        self.assertNotContains(segunda, "recusada=1")
        self.assertContains(segunda, "https://exemplo.invalid/anuncio/1")
        self.assertNotContains(segunda, "https://exemplo.invalid/anuncio/13")
        self.assertNotContains(segunda, "https://exemplo.invalid/anuncio/0")
        self.assertContains(segunda, "Novos: 14")

        so_vila = self.client.get("/area/?bairro=vila")
        self.assertContains(so_vila, "https://exemplo.invalid/anuncio/0")
        self.assertNotContains(so_vila, "Página 1 de")
        self.assertEqual(so_vila.content.count(b'class="listing"'), 1)

        invalida = self.client.get("/area/?pagina=0")
        self.assertContains(invalida, "Página 1 de 2")
        self.assertRedirects(
            self.client.post(
                "/area/favoritos/",
                {
                    "anuncio": str(
                        RadarVisto.objects.get(
                            anuncio__identificador_externo="ext-1"
                        ).anuncio_id
                    )
                },
                HTTP_REFERER="http://testserver/area/?bairro=centro&pagina=2",
            ),
            "/area/?bairro=centro&pagina=2",
        )
