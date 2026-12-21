"""Pages web : connexion, rôles et parcours commande."""

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core import services
from core.models import Commande
from core.permissions import DIRECTION, GESTIONNAIRE, VENDEUR

pytestmark = pytest.mark.django_db


@pytest.fixture
def navigateur():
    def fabrique(role: str) -> Client:
        utilisateur = User.objects.create_user(f"web_{role}", password="mot-de-passe-de-test")
        utilisateur.groups.add(Group.objects.get(name=role))
        client = Client()
        client.force_login(utilisateur)
        return client

    return fabrique


def test_connexion_obligatoire():
    reponse = Client().get("/produits/")
    assert reponse.status_code == 302
    assert reponse.url.startswith("/connexion/")


def test_page_de_connexion():
    assert Client().get("/connexion/").status_code == 200


def test_tableau_de_bord(navigateur, creer_produit):
    creer_produit(stock=1, seuil_alerte=3)
    reponse = navigateur(VENDEUR).get("/")
    assert reponse.status_code == 200
    assert reponse.context["nb_alertes"] == 1


def test_direction_ne_voit_pas_les_produits(navigateur):
    assert navigateur(DIRECTION).get("/produits/").status_code == 403


def test_recherche_produit(navigateur, creer_produit):
    produit = creer_produit(nom="Lanterne zinc")
    creer_produit(nom="Mug")
    reponse = navigateur(VENDEUR).get("/produits/", {"q": "lanterne"})
    assert [p.pk for p in reponse.context["page"]] == [produit.pk]


def test_creer_et_valider_une_commande(navigateur, creer_produit):
    produit = creer_produit(stock=10)
    vendeur = navigateur(VENDEUR)
    donnees = {
        "client": "",
        "lignes-TOTAL_FORMS": "5", "lignes-INITIAL_FORMS": "0",
        "lignes-MIN_NUM_FORMS": "0", "lignes-MAX_NUM_FORMS": "20",
        "lignes-0-reference": produit.reference.lower(), "lignes-0-quantite": "3",
    }
    reponse = vendeur.post("/commandes/nouvelle/", donnees)
    commande = Commande.objects.get()
    assert reponse.status_code == 302 and reponse.url == f"/commandes/{commande.pk}/"

    vendeur.post(f"/commandes/{commande.pk}/valider/")
    commande.refresh_from_db()
    assert commande.statut == Commande.Statut.VALIDEE
    assert services.stocks([produit.pk])[produit.pk] == 7


def test_commande_trop_grande_affiche_l_erreur(navigateur, creer_produit):
    produit = creer_produit(stock=1)
    donnees = {
        "client": "",
        "lignes-TOTAL_FORMS": "1", "lignes-INITIAL_FORMS": "0",
        "lignes-MIN_NUM_FORMS": "0", "lignes-MAX_NUM_FORMS": "20",
        "lignes-0-reference": produit.reference, "lignes-0-quantite": "5",
    }
    reponse = navigateur(VENDEUR).post("/commandes/nouvelle/", donnees, follow=True)
    assert "Stock insuffisant" in reponse.content.decode()
    assert not Commande.objects.exists()


def test_inventaire_depuis_la_fiche_produit(navigateur, creer_produit):
    produit = creer_produit(stock=10)
    navigateur(GESTIONNAIRE).post(
        f"/produits/{produit.pk}/", {"type": "AJUSTEMENT", "quantite": "6", "commentaire": "inventaire"}
    )
    assert services.stocks([produit.pk])[produit.pk] == 6


def test_vendeur_ne_peut_pas_enregistrer_de_mouvement(navigateur, creer_produit):
    produit = creer_produit(stock=10)
    reponse = navigateur(VENDEUR).post(f"/produits/{produit.pk}/", {"type": "ENTREE", "quantite": "5"})
    assert reponse.status_code == 403


def test_page_alertes(navigateur, creer_produit):
    produit = creer_produit(stock=0, seuil_alerte=2)
    reponse = navigateur(GESTIONNAIRE).get("/alertes/")
    assert [p.pk for p, _ in reponse.context["lignes"]] == [produit.pk]
