import uuid
from urllib.parse import urlparse

from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from contas.cota import pode_configurar_alerta, pode_favoritar
from radares.forms import AlertaForm, RadarForm
from radares.models import Alerta, Favorito, Radar, RadarVisto
from radares.pesquisa import agendar_aviso_imediato, executar_pesquisa


def novo(request):
    if not request.user.is_authenticated:
        return redirect("entrar")
    if request.method == "POST":
        form = RadarForm(request.POST)
        if form.is_valid():
            form.save(request.user)
            return redirect("area")
    else:
        form = RadarForm()
    return render(
        request,
        "radares/novo.html",
        {
            "form": form,
            "titulo": "Novo radar",
            "acao": "/area/radares/novo/",
            "botao": "Criar radar",
        },
    )


def editar(request, radar_id):
    if not request.user.is_authenticated:
        return redirect("entrar")
    radar = get_object_or_404(Radar, pk=radar_id, conta=request.user)
    if request.method == "POST":
        form = RadarForm(request.POST, instance=radar)
        if form.is_valid():
            form.save(request.user)
            return redirect("area")
    else:
        form = RadarForm(instance=radar)
    return render(
        request,
        "radares/novo.html",
        {
            "form": form,
            "titulo": "Editar radar",
            "acao": f"/area/radares/{radar.id}/",
            "botao": "Salvar",
        },
    )


@require_POST
def pesquisar(request, radar_id):
    if not request.user.is_authenticated:
        return redirect("entrar")
    radar = get_object_or_404(Radar, pk=radar_id, conta=request.user)
    if not executar_pesquisa(request.user, radar):
        return redirect("/area/?recusada=1")
    agendar_aviso_imediato(request.user)
    return redirect("area")


@require_POST
def favoritar(request):
    if not request.user.is_authenticated:
        return redirect("entrar")
    anuncio_id = _uuid(request.POST.get("anuncio"))
    if anuncio_id is None or not _favorito_aceito(request.user, anuncio_id):
        return redirect(_voltar_a_area(request))
    Favorito.objects.get_or_create(conta=request.user, anuncio_id=anuncio_id)
    return redirect(_voltar_a_area(request))


@require_POST
def remover_favorito(request, favorito_id):
    if not request.user.is_authenticated:
        return redirect("entrar")
    favorito = Favorito.objects.filter(pk=favorito_id, conta=request.user).first()
    if favorito is None:
        return redirect(_voltar_a_area(request))
    favorito.delete()
    return redirect(_voltar_a_area(request))


def _voltar_a_area(request):
    """Keep the area page and its filters after a favorite change."""
    partes = urlparse(request.META.get("HTTP_REFERER") or "")
    if partes.scheme not in ("", "http", "https"):
        return "/area/"
    if partes.netloc and partes.netloc != request.get_host():
        return "/area/"
    if partes.path != "/area/":
        return "/area/"
    if not partes.query:
        return "/area/"
    return f"/area/?{partes.query}"


def alerta(request):
    if not request.user.is_authenticated:
        return redirect("entrar")
    atual = Alerta.objects.filter(conta=request.user).first()
    if request.method == "POST":
        enviado = AlertaForm(request.POST)
        if not pode_configurar_alerta(request.user):
            return render(
                request,
                "radares/alerta.html",
                {"form": _formulario_alerta(atual)},
            )
        if not enviado.is_valid():
            return render(
                request,
                "radares/alerta.html",
                {"form": enviado},
            )
        gravado = atual or Alerta(conta=request.user)
        gravado.aviso_novo = enviado.cleaned_data["aviso_novo"]
        gravado.aviso_reducao = enviado.cleaned_data["aviso_reducao"]
        gravado.frequencia = enviado.cleaned_data["frequencia"]
        gravado.save()
        atual = gravado
    return render(
        request,
        "radares/alerta.html",
        {"form": _formulario_alerta(atual)},
    )


def _formulario_alerta(alerta):
    if alerta is None:
        return AlertaForm()
    return AlertaForm(
        initial={
            "aviso_novo": alerta.aviso_novo,
            "aviso_reducao": alerta.aviso_reducao,
            "frequencia": alerta.frequencia,
        }
    )


def _favorito_aceito(conta, anuncio_id):
    if not pode_favoritar(conta):
        return False
    return RadarVisto.objects.filter(conta=conta, anuncio_id=anuncio_id).exists()


def _uuid(valor):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError, AttributeError):
        return None
