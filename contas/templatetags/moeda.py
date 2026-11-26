from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()

_PORTAIS = {
    "olx": "OLX",
    "zap": "ZAP",
    "viva-real": "Viva Real",
    "quintoandar": "QuintoAndar",
}
_PORTAL_COMO_AGENCIA = {
    "olx",
    "zap",
    "viva-real",
    "viva real",
    "quintoandar",
    "quinto andar",
}


@register.filter
def nome_portal(fonte):
    chave = (fonte or "").strip().casefold()
    return _PORTAIS.get(chave, fonte or "")


@register.filter
def nome_agencia(imobiliaria):
    nome = (imobiliaria or "").strip()
    if not nome or nome.casefold() in _PORTAL_COMO_AGENCIA:
        return ""
    baixo = nome.casefold()
    for prefixo in ("imobiliária ", "imobiliaria "):
        if baixo.startswith(prefixo):
            nome = nome[len(prefixo) :].strip()
            break
    return nome


@register.filter
def reais(valor):
    """Format a decimal as Brazilian currency."""
    if valor is None or valor == "":
        return ""
    try:
        numero = Decimal(valor)
    except (InvalidOperation, TypeError, ValueError):
        return ""
    texto = f"{numero:,.2f}"
    texto = texto.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"
