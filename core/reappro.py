"""Prévisions à venir d'un produit et quantité à commander au fournisseur."""

import math
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Max

from .models import Prevision, Produit

PERIODE_REVUE_JOURS = 28  # on recommande de quoi tenir jusqu'à la prochaine revue (4 semaines)


@dataclass(frozen=True)
class Reappro:
    previsions: list[Prevision]
    demande_hebdo_prevue: Decimal
    couverture_jours: int
    quantite_a_commander: int


def previsions_a_venir(produit: Produit) -> list[Prevision]:
    """Les 4 semaines prévues lors du dernier calcul (origine la plus récente)."""
    derniere = produit.previsions.aggregate(origine=Max("origine"))["origine"]
    if derniere is None:
        return []
    return list(produit.previsions.filter(origine=derniere).order_by("horizon"))


def calculer_reappro(produit: Produit, stock: int) -> Reappro:
    """Quantité = demande prévue pendant (délai fournisseur + période de revue)
    + stock de sécurité (seuil d'alerte) - stock actuel, arrondie au supérieur, jamais < 0."""
    previsions = previsions_a_venir(produit)
    couverture = produit.fournisseur.delai_livraison_jours + PERIODE_REVUE_JOURS
    if not previsions:
        return Reappro([], Decimal("0"), couverture, 0)

    demande_hebdo = sum((p.quantite_prevue for p in previsions), Decimal("0")) / len(previsions)
    besoin = demande_hebdo / 7 * couverture + produit.seuil_alerte - stock
    quantite = max(0, math.ceil(besoin))
    return Reappro(previsions, demande_hebdo.quantize(Decimal("0.01")), couverture, quantite)
