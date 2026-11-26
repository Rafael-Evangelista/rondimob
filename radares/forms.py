import unicodedata

from django import forms
from django.core.exceptions import ValidationError

from radares.models import Alerta, Radar

MENSAGEM_CIDADE = (
    "Informe Santo André, São Bernardo do Campo, São Caetano do Sul ou Diadema."
)
MENSAGEM_FAIXA = "O máximo não pode ser menor que o mínimo."
MENSAGEM_NEGATIVO = "Informe zero ou mais."

_CIDADES = {
    "santo andre": "Santo André",
    "sao bernardo do campo": "São Bernardo do Campo",
    "sao caetano do sul": "São Caetano do Sul",
    "diadema": "Diadema",
}


def _chave(valor):
    texto = unicodedata.normalize("NFKD", valor or "")
    sem_acento = "".join(letra for letra in texto if not unicodedata.combining(letra))
    return " ".join(sem_acento.casefold().split())


def _texto(valor):
    return (valor or "").strip().casefold()


def listar_bairros():
    """Neighborhoods already stored, grouped by the canonical ABCD city."""
    from anuncios.models import Anuncio

    vistos = set()
    consulta = (
        Anuncio.objects.exclude(bairro="")
        .values_list("cidade", "bairro")
        .distinct()
    )
    for cidade, bairro in consulta:
        canonica = _CIDADES.get(_chave(cidade))
        nome = _texto(bairro)
        if canonica and nome:
            vistos.add((canonica, nome, rotulo_bairro(nome)))
    return sorted(vistos, key=lambda par: (par[0], par[2]))


def rotulo_bairro(nome):
    return " ".join(parte[:1].upper() + parte[1:] for parte in (nome or "").split())


class RadarForm(forms.ModelForm):
    class Meta:
        model = Radar
        fields = [
            "imobiliaria",
            "cidade",
            "bairro",
            "tipo",
            "preco_minimo",
            "preco_maximo",
            "area_minima",
            "area_maxima",
            "quartos_minimos",
            "vagas_minimas",
        ]
        labels = {
            "imobiliaria": "Imobiliária anunciante",
            "cidade": "Cidade",
            "bairro": "Bairro",
            "tipo": "Tipo",
            "preco_minimo": "Preço mínimo",
            "preco_maximo": "Preço máximo",
            "area_minima": "Área mínima",
            "area_maxima": "Área máxima",
            "quartos_minimos": "Quartos mínimos",
            "vagas_minimas": "Vagas mínimas",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome in (
            "preco_minimo",
            "preco_maximo",
            "area_minima",
            "area_maxima",
            "quartos_minimos",
            "vagas_minimas",
        ):
            self.fields[nome].required = False
            self.fields[nome].localize = False
        for nome in ("imobiliaria", "bairro", "tipo"):
            self.fields[nome].required = False
        self.fields["cidade"].widget = forms.Select(
            choices=[
                ("", "Escolha a cidade"),
                ("Santo André", "Santo André"),
                ("São Bernardo do Campo", "São Bernardo do Campo"),
                ("São Caetano do Sul", "São Caetano do Sul"),
                ("Diadema", "Diadema"),
            ]
        )
        self.bairros = listar_bairros()
        self._marcar_bairro()

    def _marcar_bairro(self):
        nomes = {nome for _, nome, _rotulo in self.bairros}
        if self.is_bound:
            escolhido = self.data.get("bairro") or ""
            if escolhido == "__outro__":
                self.bairro_escolhido = "__outro__"
                self.bairro_outro = self.data.get("bairro_outro") or ""
                return
            self.bairro_escolhido = escolhido
            self.bairro_outro = ""
            return
        atual = ""
        if self.instance is not None and self.instance.pk:
            atual = self.instance.bairro or ""
        if atual and atual not in nomes:
            self.bairro_escolhido = "__outro__"
            self.bairro_outro = atual
            return
        self.bairro_escolhido = atual
        self.bairro_outro = ""

    def clean_imobiliaria(self):
        return _texto(self.cleaned_data.get("imobiliaria"))

    def clean_bairro(self):
        bruto = self.cleaned_data.get("bairro") or ""
        if bruto == "__outro__":
            livre = (self.data.get("bairro_outro") or "").strip()
            if not livre:
                raise ValidationError("Informe o outro bairro.")
            return _texto(livre)
        return _texto(bruto)

    def clean_tipo(self):
        return _texto(self.cleaned_data.get("tipo"))

    def clean_cidade(self):
        canonica = _CIDADES.get(_chave(self.cleaned_data.get("cidade")))
        if canonica is None:
            raise ValidationError(MENSAGEM_CIDADE)
        return canonica

    def clean(self):
        cleaned = super().clean()
        for nome in ("preco_minimo", "preco_maximo", "area_minima", "area_maxima"):
            valor = cleaned.get(nome)
            if valor is not None and valor < 0:
                self.add_error(nome, MENSAGEM_NEGATIVO)
        self._rejeitar_faixa(cleaned, "preco_minimo", "preco_maximo")
        self._rejeitar_faixa(cleaned, "area_minima", "area_maxima")
        return cleaned

    def _rejeitar_faixa(self, cleaned, minimo, maximo):
        baixo = cleaned.get(minimo)
        alto = cleaned.get(maximo)
        if baixo is not None and alto is not None and alto < baixo:
            self.add_error(maximo, MENSAGEM_FAIXA)

    def save(self, conta):
        radar = super().save(commit=False)
        radar.conta = conta
        radar.save()
        return radar


class AlertaForm(forms.Form):
    aviso_novo = forms.BooleanField(required=False, initial=True)
    aviso_reducao = forms.BooleanField(required=False, initial=True)
    frequencia = forms.ChoiceField(
        choices=Alerta.FREQUENCIAS,
        initial=Alerta.FREQUENCIA_DIARIA,
    )
