"""Données absentes d'Online Retail II, simulées avec une graine fixe (voir README).

Chaque produit tire ses valeurs d'un générateur aléatoire initialisé par (graine, référence) :
le résultat ne dépend ni de l'ordre des lignes ni du sous-ensemble importé.
"""

import math
import zlib
from dataclasses import dataclass
from datetime import timedelta

import numpy as np
import pandas as pd

GRAINE = 2026
PERIODE_REVUE_SEMAINES = 4
TAUX_COUT_MIN, TAUX_COUT_MAX = 0.45, 0.70

FOURNISSEURS = [
    ("Atelier Nord", 3),
    ("Bristol Gifts", 5),
    ("Carterie Lumière", 7),
    ("Deco Import", 10),
    ("Est Céramiques", 14),
    ("Fabrique du Sud", 14),
    ("Global Home Asia", 21),
    ("Harbour Trading", 28),
]

# Première règle qui correspond (mot présent dans la description) → catégorie
REGLES_CATEGORIES = [
    ("Noël", ("CHRISTMAS", "XMAS", "ADVENT", "SANTA", "REINDEER", "SNOWFLAKE")),
    ("Bougies et lumières", ("CANDLE", "T-LIGHT", "LIGHT", "LANTERN", "TEALIGHT")),
    ("Sacs", ("BAG", "TOTE", "SHOPPER")),
    ("Cuisine et vaisselle", ("MUG", "CUP", "PLATE", "BOWL", "JAR", "TEA", "CAKE", "BAKING",
                              "LUNCH BOX", "BOTTLE", "SPOON", "NAPKIN", "APRON")),
    ("Papeterie et cartes", ("CARD", "WRAP", "NOTEBOOK", "PEN", "PENCIL", "STICKER",
                              "PAPER", "ENVELOPE", "TAPE", "CALENDAR")),
    ("Jeux et enfants", ("TOY", "GAME", "DOLL", "CHILDREN", "KIDS", "PLAYHOUSE", "SPACEBOY")),
    ("Bijoux et accessoires", ("NECKLACE", "BRACELET", "EARRINGS", "RING", "HAIR", "PURSE")),
    ("Jardin", ("GARDEN", "PLANT", "FLOWER POT", "WATERING")),
    ("Décoration", ("HEART", "SIGN", "FRAME", "CLOCK", "DECORATION", "HANGING", "MIRROR",
                    "VINTAGE", "ORNAMENT", "WALL", "CUSHION", "DOORMAT", "BUNTING")),
]
CATEGORIE_PAR_DEFAUT = "Divers"


def generateur(reference: str, graine: int = GRAINE) -> np.random.Generator:
    return np.random.default_rng([graine, zlib.crc32(reference.encode())])


def categorie_de(description: str) -> str:
    texte = (description or "").upper()
    for categorie, mots in REGLES_CATEGORIES:
        if any(mot in texte for mot in mots):
            return categorie
    return CATEGORIE_PAR_DEFAUT


def enrichir_catalogue(produits: pd.DataFrame, graine: int = GRAINE) -> pd.DataFrame:
    """Ajoute categorie, fournisseur (index dans FOURNISSEURS) et cout_achat."""
    resultat = produits.copy()
    tirages = [generateur(ref, graine) for ref in resultat["reference"]]
    resultat["categorie"] = resultat["nom"].map(categorie_de)
    resultat["fournisseur"] = [int(rng.integers(len(FOURNISSEURS))) for rng in tirages]
    taux = [rng.uniform(TAUX_COUT_MIN, TAUX_COUT_MAX) for rng in tirages]
    resultat["cout_achat"] = (resultat["prix_vente"] * pd.Series(taux, index=resultat.index)).round(2)
    resultat["cout_achat"] = resultat["cout_achat"].clip(lower=0.01)
    return resultat


@dataclass(frozen=True)
class Reception:
    reference: str
    date: pd.Timestamp
    quantite: int
    commentaire: str


def _lundi(date: pd.Timestamp) -> pd.Timestamp:
    return (date - timedelta(days=date.weekday())).normalize() + timedelta(hours=6)


def simuler_stock(
    lignes: pd.DataFrame, delais_jours: dict[str, int]
) -> tuple[list[Reception], dict[str, int]]:
    """Politique de réapprovisionnement hebdomadaire (point de commande / niveau cible).

    Par produit : demande hebdo moyenne d, délai L (jours) du fournisseur.
      seuil  = max(1, ceil(d * L / 7))           point de commande = seuil d'alerte
      cible  = seuil + ceil(d * 4)                niveau visé après réception
    Chaque lundi : arrivée des commandes fournisseur ; si le stock ne couvre pas les ventes
    de la semaine, réception d'urgence ; en fin de semaine, si stock + en commande <= seuil,
    commande de (cible - stock - en commande), livrée L jours plus tard.

    Renvoie les réceptions (mouvements ENTREE) et le seuil d'alerte de chaque produit.
    """
    lignes = lignes.assign(
        semaine=lignes["date"].map(_lundi),
        signe=lignes["est_retour"].map({True: 1, False: -1}),
    )
    fin = lignes["semaine"].max()
    receptions: list[Reception] = []
    seuils: dict[str, int] = {}

    for reference, groupe in lignes.groupby("reference", sort=True):
        ventes = groupe.loc[~groupe["est_retour"]].groupby("semaine")["quantite"].sum()
        retours = groupe.loc[groupe["est_retour"]].groupby("semaine")["quantite"].sum()
        debut = groupe["semaine"].min()
        semaines = pd.date_range(debut, fin, freq="7D")
        demande = ventes.sum() / max(len(semaines), 1)
        delai = delais_jours[reference]
        seuil = max(1, math.ceil(demande * delai / 7))
        cible = seuil + math.ceil(demande * PERIODE_REVUE_SEMAINES)
        seuils[reference] = seuil
        receptions.extend(
            _simuler_produit(reference, semaines, ventes, retours, seuil, cible, delai)
        )
    return receptions, seuils


def _simuler_produit(reference, semaines, ventes, retours, seuil, cible, delai) -> list[Reception]:
    resultat = []
    premiere = semaines[0] - timedelta(days=1)
    stock = cible
    if stock > 0:
        resultat.append(Reception(reference, premiere, stock, "Stock initial simulé"))
    en_commande: dict[pd.Timestamp, int] = {}
    for semaine in semaines:
        arrivee = en_commande.pop(semaine, 0)
        if arrivee:
            stock += arrivee
            resultat.append(Reception(reference, semaine, arrivee, "Réception fournisseur simulée"))
        vendu = int(ventes.get(semaine, 0))
        if vendu > stock:
            manque = vendu - stock
            stock += manque
            resultat.append(Reception(reference, semaine, manque, "Réception d'urgence simulée"))
        stock += int(retours.get(semaine, 0)) - vendu
        attendu = sum(en_commande.values())
        if stock + attendu <= seuil:
            # Livrée au plus tôt le lundi suivant : la semaine en cours est déjà écoulée.
            livraison = semaine + timedelta(weeks=max(1, math.ceil(delai / 7)))
            quantite = cible - stock - attendu
            if quantite > 0:
                en_commande[livraison] = en_commande.get(livraison, 0) + quantite
    return resultat
