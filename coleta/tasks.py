"""Recorded collection. Each source is its own task and does not fetch a URL.

The notice task prints one stdout line and records ``Envio`` only after that
print. It does not spend a search and it does not write ``RadarVisto``.
"""

import json
import logging
from pathlib import Path

from celery import shared_task

from anuncios.gravar import gravar
from coleta.models import Falha
from coleta.parser import analisar

logger = logging.getLogger(__name__)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "zap-exemplo.json"
FIXTURE_VIVA_REAL = (
    Path(__file__).resolve().parent / "fixtures" / "viva-real-exemplo.json"
)
FIXTURE_OLX = Path(__file__).resolve().parent / "fixtures" / "olx-exemplo.json"


@shared_task(name="coleta.tasks.coletar_zap", queue="zap")
def coletar_zap(payloads=None):
    """Upsert recorded ZAP payloads. With no argument, read the fixture file."""
    try:
        itens = _carregar(payloads, FIXTURE)
        for item in itens:
            gravar(analisar(item, "zap"))
    except Exception as exc:
        Falha.objects.create(fonte="zap", mensagem=str(exc))
        print(f"coleta zap falha: {exc}", flush=True)
        return None
    print(f"coleta zap gravou {len(itens)}", flush=True)
    return len(itens)


@shared_task(name="coleta.tasks.coletar_viva_real", queue="viva-real")
def coletar_viva_real(payloads=None):
    """Upsert recorded Viva Real payloads. With no argument, read the fixture file."""
    try:
        itens = _carregar(payloads, FIXTURE_VIVA_REAL)
        for item in itens:
            gravar(analisar(item, "viva-real"))
    except Exception as exc:
        Falha.objects.create(fonte="viva-real", mensagem=str(exc))
        print(f"coleta viva-real falha: {exc}", flush=True)
        return None
    print(f"coleta viva-real gravou {len(itens)}", flush=True)
    return len(itens)


@shared_task(name="coleta.tasks.coletar_olx", queue="olx")
def coletar_olx(payloads=None):
    """Upsert recorded OLX payloads. With no argument, read the fixture file."""
    try:
        itens = _carregar(payloads, FIXTURE_OLX)
        for item in itens:
            gravar(analisar(item, "olx"))
    except Exception as exc:
        Falha.objects.create(fonte="olx", mensagem=str(exc))
        print(f"coleta olx falha: {exc}", flush=True)
        return None
    print(f"coleta olx gravou {len(itens)}", flush=True)
    return len(itens)


@shared_task(name="coleta.tasks.coletar_mercado", queue="celery")
def coletar_mercado(meta=200):
    """Store public ABCD sale listings. A failure here does not touch the other queues."""
    from coleta.mercado import coletar_mercado as gravar_mercado

    try:
        total = gravar_mercado(meta=meta)
    except Exception as exc:
        logger.error("coleta mercado falha: %s", exc)
        print(f"coleta mercado falha: {exc}", flush=True)
        return None
    print(f"coleta mercado gravou {total}", flush=True)
    return total


@shared_task(name="coleta.tasks.produzir_avisos", queue="celery")
def produzir_avisos(conta_id=None, frequencia=None):
    """Print one line per pending fact, then record it. One transaction per account."""
    try:
        if conta_id:
            _produzir_conta(conta_id, "imediato")
            return None
        if not frequencia:
            return None
        for cid in _ids_da_frequencia(frequencia):
            try:
                _produzir_conta(cid, frequencia)
            except Exception as exc:
                _registrar(exc)
    except Exception as exc:
        _registrar(exc)
    return None


def _produzir_conta(conta_id, frequencia):
    from django.db import transaction

    from contas.isolamento import definir_conta
    from radares.models import Alerta

    with transaction.atomic():
        definir_conta(conta_id)
        alerta = Alerta.objects.filter(
            conta_id=conta_id,
            frequencia=frequencia,
        ).first()
        if alerta is None:
            return
        for visto in _pendentes(alerta):
            url = visto.anuncio.url
            try:
                print(f"aviso conta={conta_id} link={url}", flush=True)
            except Exception as exc:
                _registrar(exc)
                continue
            _gravar_envio(alerta, visto)


def _pendentes(alerta):
    from radares.models import RadarVisto

    fatos = []
    if alerta.aviso_novo:
        fatos.append(RadarVisto.FATO_NOVO)
    if alerta.aviso_reducao:
        fatos.append(RadarVisto.FATO_REDUCAO)
    if not fatos:
        return []
    vistos = (
        RadarVisto.objects.filter(conta_id=alerta.conta_id, fato__in=fatos)
        .select_related("anuncio")
        .order_by("criado_em", "id")
    )
    escolhidos = []
    ja = set()
    for visto in vistos:
        chave = _chave(visto)
        if chave in ja or _ja_enviado(alerta.conta_id, visto):
            continue
        ja.add(chave)
        escolhidos.append(visto)
    return escolhidos


def _chave(visto):
    if visto.fato == "novo":
        return (visto.anuncio_id, "novo")
    return (visto.anuncio_id, visto.fato, visto.preco_novo)


def _ja_enviado(conta_id, visto):
    from coleta.models import Envio

    consulta = Envio.objects.filter(
        conta_id=conta_id,
        anuncio_id=visto.anuncio_id,
        fato=visto.fato,
    )
    if visto.fato == "novo":
        return consulta.exists()
    return consulta.filter(preco_novo=visto.preco_novo).exists()


def _gravar_envio(alerta, visto):
    from coleta.models import Envio

    Envio.objects.create(
        conta_id=alerta.conta_id,
        anuncio_id=visto.anuncio_id,
        fato=visto.fato,
        preco_novo=visto.preco_novo,
    )


def _ids_da_frequencia(frequencia):
    from django.db import connection

    from radares.models import Alerta

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM public.contas_com_aviso(%s)",
                [frequencia],
            )
            return [linha[0] for linha in cursor.fetchall()]
    return list(
        Alerta.objects.filter(frequencia=frequencia).values_list("conta_id", flat=True)
    )


def _registrar(exc):
    logger.error("aviso falha: %s", exc)


def _carregar(payloads, fixture):
    if payloads is None:
        payloads = json.loads(fixture.read_text(encoding="utf-8"))
    if isinstance(payloads, dict):
        return [payloads]
    return list(payloads)
