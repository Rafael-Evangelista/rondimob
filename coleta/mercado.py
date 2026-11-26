"""Read public QuintoAndar search pages for the ABCD and store the listings.

ZAP, Viva Real and OLX answer 403 from this machine. These pages are the
public search the site itself renders. The function does not run inside the
HTTP request.
"""

import json
import logging
import re
import time
import urllib.error
import urllib.request

from anuncios.gravar import gravar
from coleta.parser import ErroDePayload, analisar

logger = logging.getLogger(__name__)

FONTE = "quintoandar"
META = 200
_ORIGEM = "https://www.quintoandar.com.br"
_FOTO = _ORIGEM + "/img/med/"
_AGENTE = "rondimob/1.0 (monitor de precos do ABCD)"
_NEXT = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>'
)
CIDADES = (
    "santo-andre-sp-brasil",
    "sao-bernardo-do-campo-sp-brasil",
    "sao-caetano-do-sul-sp-brasil",
    "diadema-sp-brasil",
)
CAMINHOS = ("imovel", "casa", "apartamento")


def coletar_mercado(meta=META, pausa=0.4, paginas=4):
    """Store at least ``meta`` sale listings, or every page that still answers."""
    vistos = set()
    gravados = 0
    for caminho in CAMINHOS:
        for cidade in CIDADES:
            if gravados >= meta:
                return gravados
            for pagina in range(1, paginas + 1):
                if gravados >= meta:
                    return gravados
                html = baixar(_url(caminho, cidade, pagina))
                casas = extrair_casas(html)
                if not casas:
                    break
                novos = [casa for casa in casas if str(casa.get("id")) not in vistos]
                if not novos:
                    break
                for casa in novos:
                    vistos.add(str(casa.get("id")))
                    payload = payload_de_casa(casa)
                    if payload is None:
                        continue
                    try:
                        gravar(analisar(payload, FONTE))
                    except ErroDePayload as exc:
                        logger.warning("anúncio ignorado: %s", exc)
                        continue
                    gravados += 1
                    if gravados >= meta:
                        return gravados
                if pausa:
                    time.sleep(pausa)
    return gravados


def extrair_casas(html):
    """Return sale houses embedded in one public search page."""
    if not html:
        return []
    encontrado = _NEXT.search(html)
    if encontrado is None:
        return []
    try:
        dados = json.loads(encontrado.group(1))
    except json.JSONDecodeError:
        return []
    casas = (
        dados.get("props", {})
        .get("pageProps", {})
        .get("initialState", {})
        .get("houses", {})
    )
    if not isinstance(casas, dict):
        return []
    saida = []
    for casa in casas.values():
        if not isinstance(casa, dict):
            continue
        if not casa.get("id") or not casa.get("forSale") or not casa.get("salePrice"):
            continue
        saida.append(casa)
    return saida


def payload_de_casa(casa):
    """Map one embedded house to the recorded payload shape."""
    if not isinstance(casa, dict):
        return None
    identificador = str(casa.get("id") or "").strip()
    preco = casa.get("salePrice")
    if not identificador or preco in (None, ""):
        return None
    endereco = casa.get("address") if isinstance(casa.get("address"), dict) else {}
    fotos = []
    for foto in casa.get("photos") or []:
        nome = ""
        if isinstance(foto, dict):
            nome = str(foto.get("url") or "").strip()
        elif isinstance(foto, str):
            nome = foto.strip()
        if not nome or nome.startswith("http://") or nome.startswith("https://"):
            if nome.startswith("http://") or nome.startswith("https://"):
                fotos.append(nome)
            continue
        fotos.append(_FOTO + nome)
        if len(fotos) == 8:
            break
    bairro = casa.get("neighbourhood") or casa.get("regionName") or ""
    tipo = casa.get("type") or ""
    titulo = str(casa.get("shortSaleDescription") or "").strip()
    if not titulo:
        titulo = " ".join(parte for parte in (str(tipo), "em", str(bairro)) if parte)
    return {
        "id": identificador,
        "url": f"{_ORIGEM}/imovel/{identificador}/comprar",
        "preco": preco,
        "area": casa.get("area"),
        "quartos": casa.get("bedrooms"),
        "banheiros": casa.get("bathrooms"),
        "vagas": casa.get("parkingSpots"),
        "cidade": endereco.get("city") or "",
        "bairro": bairro,
        "tipo": tipo,
        "imobiliaria": "QuintoAndar",
        "titulo": titulo,
        "endereco": endereco.get("address") or "",
        "descricao": titulo,
        "imagens": fotos,
    }


def baixar(url):
    pedido = urllib.request.Request(
        url,
        headers={"User-Agent": _AGENTE, "Accept": "text/html"},
    )
    try:
        with urllib.request.urlopen(pedido, timeout=25) as resposta:
            return resposta.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("página não lida %s: %s", url, exc)
        return ""


def _url(caminho, cidade, pagina):
    base = f"{_ORIGEM}/comprar/{caminho}/{cidade}"
    if pagina <= 1:
        return base
    return f"{base}/{pagina}"
