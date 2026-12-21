"""Vues du schéma bi : CA de contrôle et compte bi_reader en lecture seule."""

from decimal import Decimal

import pytest
from django.db import connection

from core import services
from core.models import Commande
from core.services import LigneDemandee

pytestmark = pytest.mark.django_db


def requete(sql: str, params=None):
    with connection.cursor() as curseur:
        curseur.execute(sql, params)
        return curseur.fetchall()


@pytest.fixture
def ventes(creer_produit):
    a = creer_produit(stock=20, prix_vente=Decimal("2.50"), cout_achat=Decimal("1.00"))
    b = creer_produit(stock=20, prix_vente=Decimal("4.00"), cout_achat=Decimal("3.00"))
    validee = services.creer_commande([LigneDemandee(a.pk, 4), LigneDemandee(b.pk, 1)])
    services.valider_commande(validee.pk)  # CA 14.00
    annulee = services.creer_commande([LigneDemandee(a.pk, 2)])
    services.valider_commande(annulee.pk)
    services.annuler_commande(annulee.pk)  # exclue du CA
    services.creer_commande([LigneDemandee(b.pk, 3)])  # brouillon : exclu
    retour = Commande.objects.create(
        statut=Commande.Statut.VALIDEE, type=Commande.Type.RETOUR, numero="C1"
    )
    retour.lignes.create(produit=a, quantite=1, prix_unitaire=Decimal("2.50"), cout_unitaire=Decimal("1.00"))
    return a, b


def test_ca_de_fait_ventes_egal_a_la_requete_de_controle(ventes):
    (ca_vue,) = requete("SELECT SUM(quantite * prix_unitaire) FROM bi.fait_ventes")[0]
    (ca_controle,) = requete(
        """
        SELECT SUM(CASE WHEN c.type = 'RETOUR' THEN -1 ELSE 1 END * l.quantite * l.prix_unitaire)
        FROM core_lignecommande l JOIN core_commande c ON c.id = l.commande_id
        WHERE c.statut = 'VALIDEE'
        """
    )[0]
    assert ca_vue == ca_controle == Decimal("11.50")  # 14.00 - 2.50 de retour


def test_marge(ventes):
    (marge,) = requete(
        "SELECT SUM(quantite * prix_unitaire) - SUM(quantite * cout_unitaire) FROM bi.fait_ventes"
    )[0]
    assert marge == Decimal("11.50") - Decimal("6.00")


def test_stock_jour_coherent_avec_le_stock_actuel(ventes):
    a, _ = ventes
    (dernier,) = requete(
        "SELECT stock_fin_jour FROM bi.fait_stock_jour WHERE produit_id = %s ORDER BY date DESC LIMIT 1",
        [a.pk],
    )[0]
    assert dernier == services.stocks([a.pk])[a.pk]


def test_dim_produit_signale_les_alertes(creer_produit):
    produit = creer_produit(stock=2, seuil_alerte=3)
    (alerte,) = requete("SELECT en_alerte FROM bi.dim_produit WHERE produit_id = %s", [produit.pk])[0]
    assert alerte is True


def test_bi_reader_lit_bi_mais_pas_les_tables_metier():
    droits = dict(
        requete(
            """
            SELECT 'bi', has_table_privilege('bi_reader', 'bi.fait_ventes', 'SELECT')
            UNION ALL
            SELECT 'public', has_table_privilege('bi_reader', 'public.core_produit', 'SELECT')
            UNION ALL
            SELECT 'ecriture', has_table_privilege('bi_reader', 'bi.fait_ventes', 'INSERT')
            """
        )
    )
    assert droits == {"bi": True, "public": False, "ecriture": False}
