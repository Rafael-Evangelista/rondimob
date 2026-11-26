from django.core.management.base import BaseCommand

from coleta.mercado import coletar_mercado


class Command(BaseCommand):
    help = "Grava anúncios de venda do ABCD a partir das páginas públicas de busca."

    def handle(self, *args, **options):
        total = coletar_mercado()
        self.stdout.write(f"coleta mercado gravou {total}")
