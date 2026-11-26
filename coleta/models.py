import uuid

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Now
from django.utils import timezone

from contas.isolamento import definir_conta


class Falha(models.Model):
    """One recorded collection failure. The listing is not left half-written."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fonte = models.CharField(max_length=32)
    mensagem = models.TextField()
    criada_em = models.DateTimeField(default=timezone.now)


class Envio(models.Model):
    """One listing and one fact already produced. The worker is the only writer.

    A new listing is one fact. A later price reduction is another fact.
    The row does not store a message body.
    """

    FATO_NOVO = "novo"
    FATO_REDUCAO = "reducao"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conta = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="envios",
    )
    anuncio = models.ForeignKey(
        "anuncios.Anuncio",
        on_delete=models.CASCADE,
        related_name="envios",
    )
    fato = models.CharField(max_length=16)
    preco_novo = models.DecimalField(max_digits=14, decimal_places=2)
    criado_em = models.DateTimeField(default=timezone.now, db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["conta", "anuncio", "fato"],
                condition=Q(fato="novo"),
                name="envio_novo_uma_vez",
            ),
            models.UniqueConstraint(
                fields=["conta", "anuncio", "fato", "preco_novo"],
                name="envio_fato_e_preco",
            ),
        ]

    def save(self, **kwargs):
        if self.id is None:
            self.id = uuid.uuid4()
        using = kwargs.get("using")
        with transaction.atomic(using=using):
            definir_conta(self.conta_id, using=using)
            super().save(**kwargs)
