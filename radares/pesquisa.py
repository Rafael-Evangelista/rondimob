"""One accepted search of one radar against the stored corpus."""

import logging
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.core.validators import DecimalValidator
from django.db import transaction

from anuncios.models import Anuncio
from contas.cota import aceitar_pesquisa
from contas.isolamento import definir_conta
from radares.models import Alerta, RadarVisto

logger = logging.getLogger(__name__)
_FUSO_PERCENTUAL = Decimal("0.01")
_CABE_DIFERENCA = DecimalValidator(14, 2)
_CABE_PERCENTUAL = DecimalValidator(8, 2)


def executar_pesquisa(conta, radar):
    """Spend one search and record what this radar saw, in one transaction.

    A refused gate writes no ``RadarVisto`` and does not spend.
    """
    if radar.conta_id != conta.pk:
        return False
    with transaction.atomic():
        definir_conta(conta.pk)
        if not aceitar_pesquisa(conta):
            return False
        _gravar_vistos(radar, conta)
        return True


def agendar_aviso_imediato(conta):
    """Enqueue the notice after the search transaction commits."""
    alerta = Alerta.objects.filter(
        conta=conta,
        frequencia=Alerta.FREQUENCIA_IMEDIATA,
    ).first()
    if alerta is None or not (alerta.aviso_novo or alerta.aviso_reducao):
        return
    conta_id = str(conta.pk)

    def enviar():
        from coleta.tasks import produzir_avisos

        try:
            produzir_avisos.delay(conta_id)
        except Exception as exc:
            logger.error("aviso falha: %s", exc)

    transaction.on_commit(enviar)


_ORDEM_PORTAL = {"zap": 0, "viva-real": 1, "olx": 2, "quintoandar": 3}


def _rotulo(nome):
    return " ".join(parte[:1].upper() + parte[1:] for parte in (nome or "").split())


def opcoes_de_filtro(vistos):
    """Platforms and real agencies present in the stored rows."""
    from contas.templatetags.moeda import nome_agencia, nome_portal

    fontes = {
        (visto.anuncio.fonte or "").strip().casefold()
        for visto in vistos
        if (visto.anuncio.fonte or "").strip()
    }
    agencias = {
        (visto.anuncio.imobiliaria or "").strip().casefold()
        for visto in vistos
        if nome_agencia(visto.anuncio.imobiliaria)
    }
    portais = [
        (fonte, nome_portal(fonte))
        for fonte in sorted(
            fontes,
            key=lambda fonte: (_ORDEM_PORTAL.get(fonte, 99), nome_portal(fonte)),
        )
    ]
    casas = [
        (nome, _rotulo(nome_agencia(nome)))
        for nome in sorted(agencias, key=lambda nome: _rotulo(nome_agencia(nome)))
    ]
    return portais, casas


def filtrar_vistos(vistos, filtros):
    """Keep rows that match the area query. A blank value does not filter."""
    radar = str(filtros.get("radar") or "").strip()
    bairro = str(filtros.get("bairro") or "").strip().casefold()
    tipo = str(filtros.get("tipo") or "").strip().casefold()
    fonte = str(filtros.get("fonte") or "").strip().casefold()
    imobiliaria = str(filtros.get("imobiliaria") or "").strip().casefold()
    preco_min = _decimal(filtros.get("preco_min"))
    preco_max = _decimal(filtros.get("preco_max"))
    area_min = _decimal(filtros.get("area_min"))
    area_max = _decimal(filtros.get("area_max"))
    quartos = _inteiro(filtros.get("quartos"))
    somente_novos = _marcado(filtros.get("somente_novos"))
    somente_reducao = _marcado(filtros.get("somente_reducao"))
    escolhidos = []
    for visto in vistos:
        anuncio = visto.anuncio
        if radar and str(visto.radar_id) != radar:
            continue
        if bairro and (anuncio.bairro or "").casefold() != bairro:
            continue
        if tipo and (anuncio.tipo or "").casefold() != tipo:
            continue
        if fonte and (anuncio.fonte or "").casefold() != fonte:
            continue
        if imobiliaria and (anuncio.imobiliaria or "").casefold() != imobiliaria:
            continue
        if preco_min is not None and visto.preco_novo < preco_min:
            continue
        if preco_max is not None and visto.preco_novo > preco_max:
            continue
        if area_min is not None and (anuncio.area is None or anuncio.area < area_min):
            continue
        if area_max is not None and (anuncio.area is None or anuncio.area > area_max):
            continue
        if quartos is not None and (anuncio.quartos is None or anuncio.quartos < quartos):
            continue
        if somente_novos and visto.fato != RadarVisto.FATO_NOVO:
            continue
        if somente_reducao and visto.fato != RadarVisto.FATO_REDUCAO:
            continue
        escolhidos.append(visto)
    return escolhidos


def _gravar_vistos(radar, conta):
    for anuncio in Anuncio.objects.all().order_by("id"):
        if not _combina(radar, anuncio):
            continue
        ultimo = (
            RadarVisto.objects.filter(radar=radar, anuncio=anuncio)
            .order_by("-criado_em", "-id")
            .first()
        )
        if ultimo is None:
            _criar(radar, conta, anuncio, RadarVisto.FATO_NOVO, None)
            continue
        if anuncio.preco == ultimo.preco_novo:
            continue
        fato = (
            RadarVisto.FATO_REDUCAO
            if anuncio.preco < ultimo.preco_novo
            else RadarVisto.FATO_ALTA
        )
        _criar(radar, conta, anuncio, fato, ultimo.preco_novo)


def _criar(radar, conta, anuncio, fato, anterior):
    if RadarVisto.objects.filter(
        radar=radar,
        anuncio=anuncio,
        fato=fato,
        preco_novo=anuncio.preco,
    ).exists():
        return
    diferenca = None
    percentual = None
    if anterior is not None:
        bruto = anuncio.preco - anterior
        diferenca = _ou_nulo(bruto, _CABE_DIFERENCA)
        percentual = _ou_nulo(_percentual(bruto, anterior), _CABE_PERCENTUAL)
    RadarVisto.objects.create(
        conta=conta,
        radar=radar,
        anuncio=anuncio,
        fato=fato,
        preco_anterior=anterior,
        preco_novo=anuncio.preco,
        diferenca=diferenca,
        percentual=percentual,
        coletado_em=anuncio.coletado_em,
    )


def _ou_nulo(valor, validador):
    if valor is None:
        return None
    try:
        validador(valor)
    except ValidationError:
        return None
    return valor


def _percentual(diferenca, anterior):
    if anterior is None or anterior == 0:
        return None
    bruto = (diferenca / anterior) * Decimal(100)
    return bruto.quantize(_FUSO_PERCENTUAL, rounding=ROUND_HALF_UP)


def _combina(radar, anuncio):
    if not _texto(radar.cidade, anuncio.cidade):
        return False
    if not _texto(radar.bairro, anuncio.bairro):
        return False
    if not _texto(radar.tipo, anuncio.tipo):
        return False
    if not _texto(radar.imobiliaria, anuncio.imobiliaria):
        return False
    if radar.preco_minimo is not None and anuncio.preco < radar.preco_minimo:
        return False
    if radar.preco_maximo is not None and anuncio.preco > radar.preco_maximo:
        return False
    if radar.area_minima is not None and (
        anuncio.area is None or anuncio.area < radar.area_minima
    ):
        return False
    if radar.area_maxima is not None and (
        anuncio.area is None or anuncio.area > radar.area_maxima
    ):
        return False
    if radar.quartos_minimos is not None and (
        anuncio.quartos is None or anuncio.quartos < radar.quartos_minimos
    ):
        return False
    if radar.vagas_minimas is not None and (
        anuncio.vagas is None or anuncio.vagas < radar.vagas_minimas
    ):
        return False
    return True


def _texto(filtro, valor):
    if not str(filtro or "").strip():
        return True
    return str(filtro).casefold() == str(valor or "").casefold()


def _decimal(valor):
    texto = str(valor or "").strip()
    if not texto:
        return None
    try:
        return Decimal(texto)
    except Exception:
        return None


def _inteiro(valor):
    texto = str(valor or "").strip()
    if not texto:
        return None
    try:
        return int(texto)
    except (TypeError, ValueError):
        return None


def _marcado(valor):
    return str(valor or "").strip() not in {"", "0", "false", "False"}
