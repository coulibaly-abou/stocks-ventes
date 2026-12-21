"""Règles métier du stock et des commandes (critères d'acceptation du cahier des charges)."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core import services
from core.models import Commande, LigneCommande, MouvementStock, Produit
from core.services import LigneDemandee

pytestmark = pytest.mark.django_db


def stock(produit: Produit) -> int:
    return services.stocks([produit.pk])[produit.pk]


def etat_base() -> tuple[int, int, int]:
    return Commande.objects.count(), LigneCommande.objects.count(), MouvementStock.objects.count()


class TestStock:
    def test_le_stock_est_la_somme_des_mouvements(self, creer_produit):
        produit = creer_produit(stock=10)
        services.enregistrer_mouvement(produit.pk, "SORTIE", 3)
        services.enregistrer_mouvement(produit.pk, "RETOUR", 1)
        assert stock(produit) == 8
        assert Produit.objects.avec_stock().get(pk=produit.pk).stock == 8

    def test_produit_sans_mouvement_a_un_stock_nul(self, creer_produit):
        assert stock(creer_produit(stock=0)) == 0

    def test_alerte_quand_stock_inferieur_ou_egal_au_seuil(self, creer_produit):
        en_alerte = creer_produit(stock=3, seuil_alerte=3)
        creer_produit(stock=4, seuil_alerte=3)
        creer_produit(stock=0, seuil_alerte=3, actif=False)
        assert list(Produit.objects.en_alerte()) == [en_alerte]


class TestMouvements:
    def test_reception_augmente_le_stock(self, creer_produit):
        produit = creer_produit(stock=0)
        services.enregistrer_mouvement(produit.pk, "ENTREE", 12)
        assert stock(produit) == 12

    def test_sortie_superieure_au_stock_refusee(self, creer_produit):
        produit = creer_produit(stock=2)
        with pytest.raises(ValidationError, match="Stock insuffisant"):
            services.enregistrer_mouvement(produit.pk, "SORTIE", 3)
        assert stock(produit) == 2

    def test_inventaire_enregistre_l_ecart(self, creer_produit):
        produit = creer_produit(stock=10)
        mouvement = services.enregistrer_mouvement(produit.pk, "AJUSTEMENT", stock_compte=7)
        assert mouvement.quantite == -3
        assert stock(produit) == 7

    def test_inventaire_sans_ecart_refuse(self, creer_produit):
        produit = creer_produit(stock=5)
        with pytest.raises(ValidationError):
            services.enregistrer_mouvement(produit.pk, "AJUSTEMENT", stock_compte=5)

    @pytest.mark.parametrize("quantite", [0, -2, None])
    def test_quantite_invalide_refusee(self, creer_produit, quantite):
        produit = creer_produit()
        with pytest.raises(ValidationError):
            services.enregistrer_mouvement(produit.pk, "ENTREE", quantite)

    def test_type_inconnu_refuse(self, creer_produit):
        with pytest.raises(ValidationError):
            services.enregistrer_mouvement(creer_produit().pk, "VOL", 1)

    def test_la_base_refuse_un_signe_incoherent(self, creer_produit):
        produit = creer_produit()
        with pytest.raises(IntegrityError), transaction.atomic():
            MouvementStock.objects.create(produit=produit, type="SORTIE", quantite=5)


class TestCommandes:
    def test_creation_en_brouillon_sans_toucher_au_stock(self, creer_produit):
        produit = creer_produit(stock=10)
        commande = services.creer_commande([LigneDemandee(produit.pk, 4)])
        assert commande.statut == Commande.Statut.BROUILLON
        assert stock(produit) == 10

    def test_commande_superieure_au_stock_refusee_sans_modifier_la_base(self, creer_produit):
        produit = creer_produit(stock=5)
        avant = etat_base()
        with pytest.raises(ValidationError, match="Stock insuffisant"):
            services.creer_commande([LigneDemandee(produit.pk, 6)])
        assert etat_base() == avant

    def test_validation_sort_le_stock_et_fige_les_prix(self, creer_produit):
        produit = creer_produit(stock=10, prix_vente=Decimal("2.50"))
        commande = services.creer_commande([LigneDemandee(produit.pk, 4)])
        Produit.objects.filter(pk=produit.pk).update(prix_vente=Decimal("3.00"))

        services.valider_commande(commande.pk)

        commande.refresh_from_db()
        assert commande.statut == Commande.Statut.VALIDEE
        assert stock(produit) == 6
        assert commande.lignes.get().prix_unitaire == Decimal("3.00")
        assert commande.mouvements.get().quantite == -4

    def test_validation_refusee_si_le_stock_a_baisse_entre_temps(self, creer_produit):
        produit = creer_produit(stock=5)
        commande = services.creer_commande([LigneDemandee(produit.pk, 5)])
        services.enregistrer_mouvement(produit.pk, "SORTIE", 1)
        avant = etat_base()

        with pytest.raises(ValidationError, match="Stock insuffisant"):
            services.valider_commande(commande.pk)

        commande.refresh_from_db()
        assert commande.statut == Commande.Statut.BROUILLON
        assert etat_base() == avant

    def test_meme_produit_sur_deux_lignes_cumule(self, creer_produit):
        produit = creer_produit(stock=5)
        with pytest.raises(ValidationError):
            services.creer_commande([LigneDemandee(produit.pk, 3), LigneDemandee(produit.pk, 3)])

    def test_annuler_une_commande_validee_remet_le_stock(self, creer_produit):
        produit = creer_produit(stock=10)
        commande = services.creer_commande([LigneDemandee(produit.pk, 4)])
        services.valider_commande(commande.pk)

        services.annuler_commande(commande.pk)

        commande.refresh_from_db()
        assert commande.statut == Commande.Statut.ANNULEE
        assert stock(produit) == 10
        assert commande.mouvements.filter(type="RETOUR").get().quantite == 4

    def test_annuler_un_brouillon_ne_touche_pas_au_stock(self, creer_produit):
        produit = creer_produit(stock=10)
        commande = services.creer_commande([LigneDemandee(produit.pk, 4)])
        services.annuler_commande(commande.pk)
        assert stock(produit) == 10
        assert not commande.mouvements.exists()

    def test_on_ne_valide_pas_deux_fois(self, creer_produit):
        commande = services.creer_commande([LigneDemandee(creer_produit().pk, 1)])
        services.valider_commande(commande.pk)
        with pytest.raises(ValidationError):
            services.valider_commande(commande.pk)

    def test_on_n_annule_pas_deux_fois(self, creer_produit):
        commande = services.creer_commande([LigneDemandee(creer_produit().pk, 1)])
        services.annuler_commande(commande.pk)
        with pytest.raises(ValidationError):
            services.annuler_commande(commande.pk)

    def test_commande_vide_refusee(self):
        with pytest.raises(ValidationError):
            services.creer_commande([])

    def test_produit_inactif_refuse(self, creer_produit):
        produit = creer_produit(actif=False)
        with pytest.raises(ValidationError, match="plus en vente"):
            services.creer_commande([LigneDemandee(produit.pk, 1)])

    def test_client_inconnu_refuse(self, creer_produit):
        with pytest.raises(ValidationError):
            services.creer_commande([LigneDemandee(creer_produit().pk, 1)], client_id=999)

    def test_total_de_la_commande(self, creer_produit):
        a = creer_produit(prix_vente=Decimal("2.50"))
        b = creer_produit(prix_vente=Decimal("1.10"))
        commande = services.creer_commande([LigneDemandee(a.pk, 3), LigneDemandee(b.pk, 2)])
        assert str(commande.total) == "9.70"
