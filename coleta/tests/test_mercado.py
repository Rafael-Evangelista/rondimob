import json

from django.test import TestCase

from anuncios.gravar import gravar
from anuncios.models import Anuncio
from coleta.mercado import extrair_casas, payload_de_casa
from coleta.parser import analisar


def _casa():
    return {
        "id": "100",
        "forSale": True,
        "salePrice": 320000,
        "area": 80,
        "bedrooms": 3,
        "bathrooms": 2,
        "parkingSpots": 1,
        "type": "Casa",
        "neighbourhood": "Centro",
        "address": {"address": "Rua das Flores", "city": "Santo André"},
        "shortSaleDescription": "Casa à venda no Centro",
        "photos": [
            {"url": "100-a.jpg"},
            {"url": "100-b.jpg"},
            "https://exemplo.invalid/pronta.jpg",
        ],
    }


class MercadoTests(TestCase):
    def test_payload_keeps_place_price_and_photos(self):
        payload = payload_de_casa(_casa())

        self.assertEqual(payload["id"], "100")
        self.assertEqual(payload["preco"], 320000)
        self.assertEqual(payload["cidade"], "Santo André")
        self.assertEqual(payload["bairro"], "Centro")
        self.assertEqual(payload["endereco"], "Rua das Flores")
        self.assertEqual(payload["quartos"], 3)
        self.assertEqual(
            payload["imagens"],
            [
                "https://www.quintoandar.com.br/img/med/100-a.jpg",
                "https://www.quintoandar.com.br/img/med/100-b.jpg",
                "https://exemplo.invalid/pronta.jpg",
            ],
        )

    def test_page_without_sale_price_is_ignored(self):
        casa = _casa()
        casa["forSale"] = False
        html = (
            '<script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(
                {
                    "props": {
                        "pageProps": {
                            "initialState": {"houses": {"100": casa, "ruim": 1}}
                        }
                    }
                }
            )
            + "</script>"
        )

        self.assertEqual(extrair_casas(html), [])
        self.assertEqual(extrair_casas(""), [])

    def test_recorded_listing_stores_the_photos(self):
        payload = payload_de_casa(_casa())
        gravar(analisar(payload, "quintoandar"))
        anuncio = Anuncio.objects.get()

        self.assertEqual(anuncio.fonte, "quintoandar")
        self.assertEqual(anuncio.cidade, "santo andré")
        self.assertEqual(anuncio.tipo, "casa")
        self.assertEqual(anuncio.imagens[0], payload["imagens"][0])
        self.assertEqual(len(anuncio.imagens), 3)
