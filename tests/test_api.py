"""API du cahier des charges : routes, rôles et codes de retour."""

from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from core import services
from core.models import Commande, Prevision
from core.services import LigneDemandee

pytestmark = pytest.mark.django_db


class TestAcces:
    def test_connexion_obligatoire(self):
        assert APIClient().get("/api/produits/").status_code == 403

    def test_utilisateur_sans_role_refuse(self, client_api):
        assert client_api(None).get("/api/produits/").status_code == 403

    def test_vendeur_consulte_le_stock_mais_ne_cree_pas_de_produit(self, vendeur, categorie, fournisseur):
        assert vendeur.get("/api/produits/").status_code == 200
        reponse = vendeur.post("/api/produits/", {"reference": "X", "nom": "X"})
        assert reponse.status_code == 403

    def test_vendeur_ne_voit_pas_les_mouvements(self, vendeur):
        assert vendeur.get("/api/mouvements/").status_code == 403

    def test_direction_n_a_pas_acces_aux_commandes(self, direction):
        assert direction.get("/api/commandes/").status_code == 403


class TestProduits:
    def test_lister_avec_stock_et_alerte(self, gestionnaire, creer_produit):
        creer_produit(stock=2, seuil_alerte=3)
        produit = gestionnaire.get("/api/produits/").data["results"][0]
        assert produit["stock"] == 2
        assert produit["en_alerte"] is True

    def test_creer_un_produit(self, gestionnaire, categorie, fournisseur):
        reponse = gestionnaire.post(
            "/api/produits/",
            {
                "reference": "85123A",
                "nom": "Coeur blanc",
                "categorie": categorie.pk,
                "fournisseur": fournisseur.pk,
                "prix_vente": "2.55",
                "cout_achat": "1.30",
                "seuil_alerte": 5,
            },
        )
        assert reponse.status_code == 201
        assert reponse.data["stock"] == 0

    def test_reference_unique(self, gestionnaire, creer_produit, categorie, fournisseur):
        existant = creer_produit()
        reponse = gestionnaire.post(
            "/api/produits/",
            {"reference": existant.reference, "nom": "Doublon", "categorie": categorie.pk,
             "fournisseur": fournisseur.pk, "prix_vente": "1", "cout_achat": "1"},
        )
        assert reponse.status_code == 400

    def test_prix_positif(self, gestionnaire, categorie, fournisseur):
        reponse = gestionnaire.post(
            "/api/produits/",
            {"reference": "NEG", "nom": "Prix nul", "categorie": categorie.pk,
             "fournisseur": fournisseur.pk, "prix_vente": "0", "cout_achat": "1"},
        )
        assert reponse.status_code == 400

    def test_supprimer_un_produit_utilise_renvoie_409(self, gestionnaire, creer_produit):
        produit = creer_produit(stock=5)
        assert gestionnaire.delete(f"/api/produits/{produit.pk}/").status_code == 409


class TestCommandes:
    def test_creer_puis_valider(self, vendeur, creer_produit):
        produit = creer_produit(stock=10)
        creation = vendeur.post(
            "/api/commandes/", {"lignes": [{"produit": produit.pk, "quantite": 4}]}, format="json"
        )
        assert creation.status_code == 201
        assert creation.data["statut"] == "BROUILLON"

        validation = vendeur.post(f"/api/commandes/{creation.data['id']}/valider/")
        assert validation.status_code == 200
        assert validation.data["statut"] == "VALIDEE"
        assert services.stocks([produit.pk])[produit.pk] == 6

    def test_commande_superieure_au_stock_renvoie_400_sans_rien_creer(self, vendeur, creer_produit):
        produit = creer_produit(stock=2)
        reponse = vendeur.post(
            "/api/commandes/", {"lignes": [{"produit": produit.pk, "quantite": 3}]}, format="json"
        )
        assert reponse.status_code == 400
        assert "Stock insuffisant" in str(reponse.data)
        assert Commande.objects.count() == 0

    def test_annuler_une_commande_validee(self, vendeur, creer_produit):
        produit = creer_produit(stock=10)
        commande = services.creer_commande([LigneDemandee(produit.pk, 4)])
        services.valider_commande(commande.pk)
        reponse = vendeur.post(f"/api/commandes/{commande.pk}/annuler/")
        assert reponse.status_code == 200
        assert reponse.data["statut"] == "ANNULEE"
        assert services.stocks([produit.pk])[produit.pk] == 10

    def test_valider_deux_fois_renvoie_400(self, vendeur, creer_produit):
        commande = services.creer_commande([LigneDemandee(creer_produit().pk, 1)])
        vendeur.post(f"/api/commandes/{commande.pk}/valider/")
        assert vendeur.post(f"/api/commandes/{commande.pk}/valider/").status_code == 400

    def test_commande_inexistante_renvoie_404(self, vendeur):
        assert vendeur.post("/api/commandes/999/valider/").status_code == 404

    def test_commande_non_supprimable(self, vendeur, creer_produit):
        commande = services.creer_commande([LigneDemandee(creer_produit().pk, 1)])
        assert vendeur.delete(f"/api/commandes/{commande.pk}/").status_code == 405


class TestMouvements:
    def test_reception(self, gestionnaire, creer_produit):
        produit = creer_produit(stock=0)
        reponse = gestionnaire.post(
            "/api/mouvements/", {"produit": produit.pk, "type": "ENTREE", "quantite": 20}
        )
        assert reponse.status_code == 201
        assert services.stocks([produit.pk])[produit.pk] == 20

    def test_inventaire(self, gestionnaire, creer_produit):
        produit = creer_produit(stock=10)
        reponse = gestionnaire.post(
            "/api/mouvements/", {"produit": produit.pk, "type": "AJUSTEMENT", "stock_compte": 8}
        )
        assert reponse.status_code == 201
        assert reponse.data["quantite"] == -2

    def test_sortie_trop_grande_renvoie_400(self, gestionnaire, creer_produit):
        produit = creer_produit(stock=1)
        reponse = gestionnaire.post(
            "/api/mouvements/", {"produit": produit.pk, "type": "SORTIE", "quantite": 5}
        )
        assert reponse.status_code == 400


class TestAlertesEtPrevisions:
    def test_alertes(self, gestionnaire, creer_produit):
        en_alerte = creer_produit(stock=1, seuil_alerte=3)
        creer_produit(stock=50, seuil_alerte=3)
        references = [p["reference"] for p in gestionnaire.get("/api/alertes/").data["results"]]
        assert references == [en_alerte.reference]

    def test_prevision_et_quantite_a_commander(self, gestionnaire, creer_produit):
        produit = creer_produit(stock=10, seuil_alerte=5)
        for horizon in range(1, 5):
            Prevision.objects.create(
                produit=produit,
                origine=date(2011, 12, 5),
                semaine=date(2011, 12, 5 + 7 * horizon) if horizon < 4 else date(2012, 1, 2),
                horizon=horizon,
                quantite_prevue=Decimal("14"),
                version_modele="moyenne_4s",
            )
        reponse = gestionnaire.get(f"/api/previsions/{produit.pk}/")
        assert reponse.status_code == 200
        assert len(reponse.data["previsions"]) == 4
        # 14/semaine = 2/jour ; couverture = 14 (délai) + 28 = 42 j → 84 + 5 (seuil) - 10 = 79
        assert reponse.data["quantite_a_commander"] == 79

    def test_prevision_reservee_au_gestionnaire(self, vendeur, creer_produit):
        assert vendeur.get(f"/api/previsions/{creer_produit().pk}/").status_code == 403


class TestExports:
    def test_export_ventes_csv(self, direction, creer_produit):
        produit = creer_produit(stock=10)
        services.valider_commande(services.creer_commande([LigneDemandee(produit.pk, 2)]).pk)
        reponse = direction.get("/api/export/ventes.csv")
        contenu = b"".join(reponse.streaming_content).decode()
        assert reponse.status_code == 200
        assert contenu.splitlines()[0].startswith("numero;date;type")
        assert produit.reference in contenu

    def test_export_stock_refuse_au_vendeur(self, vendeur):
        assert vendeur.get("/api/export/stock.csv").status_code == 403
