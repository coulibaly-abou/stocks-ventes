"""Commandes manage.py et entraînement, de bout en bout sur de petits jeux synthétiques."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command

from core import services
from core.models import Commande, LigneCommande, MouvementStock, Produit
from ml import train

pytestmark = pytest.mark.django_db


@pytest.fixture
def fichier_source(tmp_path):
    """CSV au format Online Retail II : 2 produits sur 20 semaines, 1 retour, 1 frais de port."""
    lignes = []
    debut = datetime(2011, 1, 3, 10)
    for semaine in range(20):
        date = (debut + timedelta(weeks=semaine)).strftime("%Y-%m-%d %H:%M")
        lignes.append((f"5{semaine:05d}", "85123A", "WHITE HANGING HEART T-LIGHT HOLDER", 6, date, 2.55, 17850.0, "United Kingdom"))
        lignes.append((f"5{semaine:05d}", "22423", "REGENCY CAKESTAND 3 TIER", 2, date, 12.75, 17850.0, "United Kingdom"))
    lignes.append(("C600000", "85123A", "WHITE HANGING HEART T-LIGHT HOLDER", -3, "2011-02-01 12:00", 2.55, 17850.0, "United Kingdom"))
    lignes.append(("600001", "POST", "POSTAGE", 1, "2011-02-01 12:00", 18.0, None, "France"))
    colonnes = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
    chemin = tmp_path / "source.csv"
    pd.DataFrame(lignes, columns=colonnes).to_csv(chemin, index=False)
    return chemin


def test_import_ventes(fichier_source):
    call_command("import_ventes", "--fichier", str(fichier_source), "--remplacer")

    assert Produit.objects.count() == 2
    assert Commande.objects.filter(type="VENTE").count() == 20
    assert Commande.objects.filter(type="RETOUR").count() == 1
    assert LigneCommande.objects.count() == 41
    for produit in Produit.objects.all():
        assert services.stocks([produit.pk])[produit.pk] >= 0
        assert produit.cout_achat < produit.prix_vente
    assert MouvementStock.objects.filter(type="ENTREE").exists()


def test_import_refuse_une_base_deja_remplie(fichier_source):
    call_command("import_ventes", "--fichier", str(fichier_source), "--remplacer")
    with pytest.raises(CommandError, match="--remplacer"):
        call_command("import_ventes", "--fichier", str(fichier_source))


def test_import_fichier_absent(tmp_path):
    with pytest.raises(CommandError, match="introuvable"):
        call_command("import_ventes", "--fichier", str(tmp_path / "absent.csv"))


def test_charger_demo_cree_un_compte_par_role(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "demo-mot-de-passe-test")
    call_command("charger_demo", "--comptes-seulement")
    for nom, role in [("gestionnaire", "Gestionnaire"), ("vendeur", "Vendeur"), ("direction", "Direction")]:
        utilisateur = User.objects.get(username=nom)
        assert utilisateur.check_password("demo-mot-de-passe-test")
        assert list(utilisateur.groups.values_list("name", flat=True)) == [role]
    assert User.objects.get(username="admin").is_superuser


def test_charger_demo_exige_un_mot_de_passe(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "a-changer")
    with pytest.raises(CommandError):
        call_command("charger_demo")


def test_charger_demo_avec_donnees(monkeypatch, fichier_source):
    monkeypatch.setenv("DEMO_PASSWORD", "demo-mot-de-passe-test")
    monkeypatch.setattr("core.management.commands.charger_demo.EXTRAIT", fichier_source)
    call_command("charger_demo")
    assert Produit.objects.count() == 2


def test_configurer_bi_reader_sans_mot_de_passe(monkeypatch, capsys):
    monkeypatch.setenv("BI_READER_PASSWORD", "")
    call_command("configurer_bi_reader")
    assert "reste sans connexion" in capsys.readouterr().out


def test_entrainement_compare_a_la_reference(creer_produit, monkeypatch, tmp_path):
    """Ventes hebdomadaires saisonnières de 3 produits, 2010-2011 : le script tourne de bout en bout."""
    monkeypatch.setattr(train, "DOSSIER_MODELES", tmp_path)
    monkeypatch.setattr(train, "NB_PRODUITS", 3)
    produits = [creer_produit(stock=0) for _ in range(3)]
    debut = datetime(2010, 1, 4, 10, tzinfo=timezone.utc)
    commandes, lignes = [], []
    for semaine in range(100):
        commandes.append(Commande(date=debut + timedelta(weeks=semaine), statut="VALIDEE"))
    Commande.objects.bulk_create(commandes)
    for semaine, commande in enumerate(Commande.objects.order_by("date")):
        for rang, produit in enumerate(produits):
            quantite = 20 + 10 * rang + (15 if semaine % 52 > 40 else 0) + semaine % 3
            lignes.append(LigneCommande(commande=commande, produit=produit, quantite=quantite,
                                        prix_unitaire=1, cout_unitaire=1))
    LigneCommande.objects.bulk_create(lignes)

    from django.db import connection

    rapport = train.executer(connection, "test")

    assert (tmp_path / "model_test.joblib").exists()
    assert (tmp_path / "rapport_test.json").exists()
    assert rapport["retenu"] == (rapport["test"]["lightgbm"]["wape"] < rapport["test"]["reference_moyenne_4s"]["wape"])
    assert set(rapport["test"]["lightgbm"]["par_horizon"]) == {"1", "2", "3", "4"}
