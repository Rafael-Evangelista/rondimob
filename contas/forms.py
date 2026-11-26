import re

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from contas.models import Conta, normalizar_email

MENSAGEM_TIPO = "Escolha corretor ou imobiliária."
MENSAGEM_CRECI = "Informe o CRECI no formato número e UF."
MENSAGEM_CNPJ = (
    "Informe um CNPJ com 14 dígitos e dígitos verificadores válidos."
)
MENSAGEM_EMAIL_EM_USO = "Este e-mail já está em uso."

_UFS = frozenset(
    {
        "AC",
        "AL",
        "AP",
        "AM",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MT",
        "MS",
        "MG",
        "PA",
        "PB",
        "PR",
        "PE",
        "PI",
        "RJ",
        "RN",
        "RS",
        "RO",
        "RR",
        "SC",
        "SP",
        "SE",
        "TO",
    }
)
_CRECI_RE = re.compile(r"^(\d+)[\s./\-]*([FJ])?[\s./\-]*([A-Z]{2})$")
_PESOS_CNPJ_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_PESOS_CNPJ_2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def normalizar_creci(valor):
    """Digits, an optional F or J, and a Brazilian UF. Separators are optional."""
    texto = (valor or "").strip().upper()
    correspondencia = _CRECI_RE.fullmatch(texto)
    if correspondencia is None:
        return None
    numero, letra, uf = correspondencia.groups()
    if uf not in _UFS:
        return None
    if letra:
        return f"{numero}-{letra}-{uf}"
    return f"{numero}-{uf}"


def _digito_cnpj(base, pesos):
    soma = sum(int(digito) * peso for digito, peso in zip(base, pesos))
    resto = soma % 11
    if resto < 2:
        return "0"
    return str(11 - resto)


def normalizar_cnpj(valor):
    """14 digits and official check digits. Punctuation is ignored."""
    bruto = re.sub(r"[^0-9A-Za-z]", "", valor or "")
    if not bruto.isdigit() or len(bruto) != 14:
        return None
    if len(set(bruto)) == 1:
        return None
    primeiro = _digito_cnpj(bruto[:12], _PESOS_CNPJ_1)
    segundo = _digito_cnpj(bruto[:12] + primeiro, _PESOS_CNPJ_2)
    if bruto[12:] != primeiro + segundo:
        return None
    return bruto


class CriarContaForm(forms.Form):
    tipo = forms.ChoiceField(
        label="Tipo",
        choices=Conta.TIPO_CHOICES,
        widget=forms.RadioSelect,
        error_messages={
            "required": MENSAGEM_TIPO,
            "invalid_choice": MENSAGEM_TIPO,
        },
    )
    nome = forms.CharField(
        label="Nome",
        required=False,
        max_length=255,
        widget=forms.TextInput(
            attrs={"autocomplete": "name", "data-obrigatorio": "1"}
        ),
    )
    email = forms.EmailField(
        label="E-mail",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
        error_messages={
            "required": "Informe o e-mail.",
            "invalid": "Informe um e-mail válido.",
        },
    )
    telefone = forms.CharField(
        label="Telefone",
        max_length=40,
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
        error_messages={"required": "Informe o telefone."},
    )
    senha = forms.CharField(
        label="Senha",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "new-password", "minlength": "8"}
        ),
        error_messages={"required": "Informe a senha."},
    )
    creci = forms.CharField(
        label="CRECI",
        required=False,
        max_length=64,
        widget=forms.TextInput(
            attrs={"placeholder": "123456-SP", "data-sempre-opcional": "1"}
        ),
    )
    razao_social = forms.CharField(
        label="Razão social",
        required=False,
        max_length=255,
        widget=forms.TextInput(
            attrs={"autocomplete": "organization", "data-obrigatorio": "1"}
        ),
    )
    cnpj = forms.CharField(
        label="CNPJ",
        required=False,
        max_length=32,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "data-obrigatorio": "1"}),
    )
    responsavel = forms.CharField(
        label="Responsável",
        required=False,
        max_length=255,
        widget=forms.TextInput(attrs={"autocomplete": "name", "data-obrigatorio": "1"}),
    )

    def clean_email(self):
        email = normalizar_email(self.cleaned_data.get("email"))
        if email and Conta.objects.filter(email=email).exists():
            raise forms.ValidationError(MENSAGEM_EMAIL_EM_USO)
        return email

    def _validar_telefone(self, cleaned):
        if "telefone" in self.errors:
            return
        digitos = re.sub(r"\D", "", cleaned.get("telefone") or "")
        if len(digitos) < 10 or len(digitos) > 11:
            self.add_error("telefone", "Informe o telefone com DDD.")
            return
        cleaned["telefone"] = digitos

    def _exigir_texto(self, campo, mensagem):
        if campo in self.errors:
            return ""
        valor = (self.cleaned_data.get(campo) or "").strip()
        if not valor:
            self.add_error(campo, mensagem)
            return ""
        self.cleaned_data[campo] = valor
        return valor

    def clean(self):
        cleaned = super().clean()
        tipo = cleaned.get("tipo")
        if tipo == Conta.TIPO_CORRETOR:
            self._exigir_texto("nome", "Informe o nome.")
            self._validar_telefone(cleaned)
            if "creci" not in self.errors:
                bruto = (cleaned.get("creci") or "").strip()
                if not bruto:
                    cleaned["creci"] = ""
                else:
                    creci = normalizar_creci(bruto)
                    if creci is None:
                        self.add_error("creci", MENSAGEM_CRECI)
                    else:
                        cleaned["creci"] = creci
            cleaned["razao_social"] = ""
            cleaned["cnpj"] = ""
            cleaned["responsavel"] = ""
        elif tipo == Conta.TIPO_IMOBILIARIA:
            self._exigir_texto("razao_social", "Informe a razão social.")
            self._exigir_texto("responsavel", "Informe o responsável.")
            self._validar_telefone(cleaned)
            if "cnpj" not in self.errors:
                cnpj = normalizar_cnpj(cleaned.get("cnpj"))
                if cnpj is None:
                    self.add_error("cnpj", MENSAGEM_CNPJ)
                else:
                    cleaned["cnpj"] = cnpj
            cleaned["nome"] = ""
            cleaned["creci"] = ""

        senha = cleaned.get("senha")
        if senha and "senha" not in self.errors:
            candidato = Conta(email=cleaned.get("email") or "")
            try:
                validate_password(senha, candidato)
            except ValidationError as exc:
                self.add_error("senha", exc)
        return cleaned

    def save(self):
        dados = self.cleaned_data
        return Conta.objects.create_user(
            email=dados["email"],
            password=dados["senha"],
            tipo=dados["tipo"],
            nome=dados.get("nome") or "",
            telefone=dados.get("telefone") or "",
            creci=dados.get("creci") or "",
            razao_social=dados.get("razao_social") or "",
            cnpj=dados.get("cnpj") or "",
            responsavel=dados.get("responsavel") or "",
        )


class EntrarForm(forms.Form):
    email = forms.EmailField(
        label="E-mail",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "username"}),
        error_messages={
            "required": "Informe o e-mail.",
            "invalid": "Informe um e-mail válido.",
        },
    )
    senha = forms.CharField(
        label="Senha",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        error_messages={"required": "Informe a senha."},
    )

    def clean_email(self):
        return normalizar_email(self.cleaned_data.get("email"))


class RecuperarSenhaForm(forms.Form):
    email = forms.EmailField(
        label="E-mail",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
        error_messages={
            "required": "Informe o e-mail.",
            "invalid": "Informe um e-mail válido.",
        },
    )

    def clean_email(self):
        return normalizar_email(self.cleaned_data.get("email"))


class DefinirSenhaForm(forms.Form):
    senha = forms.CharField(
        label="Senha",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "new-password", "minlength": "8"}
        ),
        error_messages={"required": "Informe a senha."},
    )

    def __init__(self, conta, *args, **kwargs):
        self.conta = conta
        super().__init__(*args, **kwargs)

    def clean_senha(self):
        senha = self.cleaned_data["senha"]
        validate_password(senha, self.conta)
        return senha

    def save(self):
        self.conta.set_password(self.cleaned_data["senha"])
        self.conta.save(update_fields=["password"])
        return self.conta
