"""Deux validations simultanées ne doivent pas vendre le même article (select_for_update)."""

import threading

import pytest
from django.core.exceptions import ValidationError
from django.db import connection

from core import services
from core.services import LigneDemandee


@pytest.mark.django_db(transaction=True)
def test_deux_ventes_simultanees_ne_prennent_pas_le_meme_article(creer_produit):
    produit = creer_produit(stock=1)
    commandes = [services.creer_commande([LigneDemandee(produit.pk, 1)]) for _ in range(2)]
    depart = threading.Barrier(2)
    resultats: list[str] = []

    def valider(commande_id: int) -> None:
        depart.wait()
        try:
            services.valider_commande(commande_id)
            resultats.append("validée")
        except ValidationError:
            resultats.append("refusée")
        finally:
            connection.close()

    fils = [threading.Thread(target=valider, args=(c.pk,)) for c in commandes]
    for f in fils:
        f.start()
    for f in fils:
        f.join(timeout=20)

    assert sorted(resultats) == ["refusée", "validée"]
    assert services.stocks([produit.pk])[produit.pk] == 0
