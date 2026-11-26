import uuid

from django.conf import settings
from django.db import models, transaction
from django.db.models.functions import Now
from django.utils import timezone

from contas.isolamento import definir_conta


class Radar(models.Model):
    """Filters one account wants to monitor. The id exposed outside is a UUID."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conta = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="radares",
    )
    imobiliaria = models.CharField(max_length=255, blank=True, default="")
    cidade = models.CharField(max_length=64)
    bairro = models.CharField(max_length=255, blank=True, default="")
    tipo = models.CharField(max_length=64, blank=True, default="")
    preco_minimo = models.DecimalField(
        max_digits=12, decimal_places=2, blank=True, null=True
    )
    preco_maximo = models.DecimalField(
        max_digits=12, decimal_places=2, blank=True, null=True
    )
    area_minima = models.DecimalField(
        max_digits=12, decimal_places=2, blank=True, null=True
    )
    area_maxima = models.DecimalField(
        max_digits=12, decimal_places=2, blank=True, null=True
    )
    quartos_minimos = models.PositiveIntegerField(blank=True, null=True)
    vagas_minimas = models.PositiveIntegerField(blank=True, null=True)
    criado_em = models.DateTimeField(default=timezone.now, db_default=Now())

    def save(self, **kwargs):
        if self.id is None:
            self.id = uuid.uuid4()
        using = kwargs.get("using")
        with transaction.atomic(using=using):
            definir_conta(self.conta_id, using=using)
            super().save(**kwargs)

    @property
    def rotulo(self):
        """City, type, and announcing agency, skipping blanks."""
        partes = (self.cidade, self.tipo, self.imobiliaria)
        return " · ".join(parte for parte in partes if parte)


class RadarVisto(models.Model):
    """One fact one radar recorded for one listing. Private to the account."""

    FATO_NOVO = "novo"
    FATO_REDUCAO = "reducao"
    FATO_ALTA = "alta"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conta = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="vistos",
    )
    radar = models.ForeignKey(Radar, on_delete=models.CASCADE, related_name="vistos")
    anuncio = models.ForeignKey(
        "anuncios.Anuncio",
        on_delete=models.CASCADE,
        related_name="vistos",
    )
    fato = models.CharField(max_length=16)
    preco_anterior = models.DecimalField(
        max_digits=14, decimal_places=2, blank=True, null=True
    )
    preco_novo = models.DecimalField(max_digits=14, decimal_places=2)
    diferenca = models.DecimalField(
        max_digits=14, decimal_places=2, blank=True, null=True
    )
    percentual = models.DecimalField(
        max_digits=8, decimal_places=2, blank=True, null=True
    )
    coletado_em = models.DateTimeField()
    criado_em = models.DateTimeField(default=timezone.now, db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["radar", "anuncio", "fato", "preco_novo"],
                name="radar_visto_fato_e_preco",
            )
        ]

    def save(self, **kwargs):
        if self.id is None:
            self.id = uuid.uuid4()
        using = kwargs.get("using")
        with transaction.atomic(using=using):
            definir_conta(self.conta_id, using=using)
            super().save(**kwargs)


class Favorito(models.Model):
    """A saved listing. The id exposed outside is a UUID. It stays until removed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conta = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favoritos",
    )
    anuncio = models.ForeignKey(
        "anuncios.Anuncio",
        on_delete=models.CASCADE,
        related_name="favoritos",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["conta", "anuncio"],
                name="favorito_conta_anuncio",
            )
        ]

    def save(self, **kwargs):
        if self.id is None:
            self.id = uuid.uuid4()
        using = kwargs.get("using")
        with transaction.atomic(using=using):
            definir_conta(self.conta_id, using=using)
            super().save(**kwargs)


class Alerta(models.Model):
    """One notice setup per account. Saving it does not record a send."""

    FREQUENCIA_IMEDIATA = "imediato"
    FREQUENCIA_DIARIA = "diaria"
    FREQUENCIA_SEMANAL = "semanal"
    FREQUENCIAS = [
        (FREQUENCIA_IMEDIATA, "Imediato"),
        (FREQUENCIA_DIARIA, "Diário"),
        (FREQUENCIA_SEMANAL, "Semanal"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conta = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="alerta",
    )
    aviso_novo = models.BooleanField(default=True)
    aviso_reducao = models.BooleanField(default=True)
    frequencia = models.CharField(
        max_length=16,
        choices=FREQUENCIAS,
        default=FREQUENCIA_DIARIA,
    )

    def save(self, **kwargs):
        if self.id is None:
            self.id = uuid.uuid4()
        using = kwargs.get("using")
        with transaction.atomic(using=using):
            definir_conta(self.conta_id, using=using)
            super().save(**kwargs)
