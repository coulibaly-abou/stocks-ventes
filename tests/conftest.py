from decimal import Decimal
from itertools import count

import pytest
from django.contrib.auth.models import Group, User
from rest_framework.test import APIClient

from core.models import Categorie, Fournisseur, MouvementStock, Produit
from core.permissions import DIRECTION, GESTIONNAIRE, VENDEUR

_numeros = count(1)


@pytest.fixture
def fournisseur(db) -> Fournisseur:
    return Fournisseur.objects.create(nom="Atelier Test", delai_livraison_jours=14)


@pytest.fixture
def categorie(db) -> Categorie:
    return Categorie.objects.create(nom="Décoration")


@pytest.fixture
def creer_produit(categorie, fournisseur):
    """Crée un produit et, si stock > 0, la réception qui lui donne ce stock."""

    def fabrique(stock: int = 10, **champs) -> Produit:
        valeurs = {
            "reference": f"P{next(_numeros):05d}",
            "nom": "Bougie parfumée",
            "categorie": categorie,
            "fournisseur": fournisseur,
            "prix_vente": Decimal("2.50"),
            "cout_achat": Decimal("1.20"),
            "seuil_alerte": 3,
        }
        valeurs.update(champs)
        produit = Produit.objects.create(**valeurs)
        if stock:
            MouvementStock.objects.create(produit=produit, type="ENTREE", quantite=stock)
        return produit

    return fabrique


def _utilisateur(nom: str, role: str | None) -> User:
    utilisateur = User.objects.create_user(nom, password="mot-de-passe-de-test")
    if role:
        utilisateur.groups.add(Group.objects.get(name=role))
    return utilisateur


@pytest.fixture
def client_api():
    """Client API connecté avec le rôle demandé : client_api(GESTIONNAIRE)."""

    def fabrique(role: str | None) -> APIClient:
        client = APIClient()
        client.force_authenticate(_utilisateur(f"u_{role or 'aucun'}_{next(_numeros)}", role))
        return client

    return fabrique


@pytest.fixture
def gestionnaire(db, client_api) -> APIClient:
    return client_api(GESTIONNAIRE)


@pytest.fixture
def vendeur(db, client_api) -> APIClient:
    return client_api(VENDEUR)


@pytest.fixture
def direction(db, client_api) -> APIClient:
    return client_api(DIRECTION)
