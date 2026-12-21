"""Nettoyage du jeu Online Retail II et simulation du stock, sur un petit jeu synthétique."""

import pandas as pd
import pytest

from core import importation, simulation


def brut(*lignes) -> pd.DataFrame:
    colonnes = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price",
                "Customer ID", "Country"]
    df = pd.DataFrame(lignes, columns=colonnes)
    df["InvoiceDate"] = pd.to_datetime(df["InvoiceDate"])
    return df


SOURCE = brut(
    ("489434", "85048", "CANDLE", 12, "2009-12-01 07:45", 6.95, 13085.0, "United Kingdom"),
    ("489434", "85048", "CANDLE", 12, "2009-12-01 07:45", 6.95, 13085.0, "United Kingdom"),
    ("489435", "22041", "CARD", 48, "2009-12-01 07:46", 0.65, None, "France"),
    ("C489449", "85048", "CANDLE", -2, "2009-12-01 10:33", 6.95, 13085.0, "United Kingdom"),
    ("489436", "POST", "POSTAGE", 1, "2009-12-01 09:06", 18.0, 13078.0, "United Kingdom"),
    ("489437", "22041", "CARD", 5, "2009-12-01 09:08", 0.0, 13078.0, "United Kingdom"),
    ("A506401", "B", "Adjust bad debt", 1, "2010-04-29 13:36", -53594.36, None, "United Kingdom"),
    ("489438", "22041", "damaged", -10, "2009-12-01 09:24", 0.65, None, "United Kingdom"),
)


@pytest.fixture
def nettoye():
    return importation.nettoyer(SOURCE)


def test_garde_ventes_et_retours(nettoye):
    lignes, _ = nettoye
    assert list(lignes["facture"]) == ["489434", "489435", "C489449"]


def test_les_factures_c_sont_des_retours_en_quantite_positive(nettoye):
    lignes, _ = nettoye
    retour = lignes[lignes["facture"] == "C489449"].iloc[0]
    assert retour["est_retour"] and retour["quantite"] == 2


def test_rapport_explique_chaque_retrait(nettoye):
    _, rapport = nettoye
    assert rapport.lignes_lues == 8
    assert rapport.retirees["doublons exacts"] == 1
    assert rapport.retirees["ajustements de dettes (factures A)"] == 1
    assert rapport.retirees["codes hors produits (port, frais…)"] == 1
    assert rapport.retirees["prix nul ou négatif"] == 1
    assert rapport.retirees["quantité incohérente avec le type de facture"] == 1


def test_client_et_dates(nettoye):
    lignes, _ = nettoye
    assert lignes.iloc[0]["client"] == "13085"
    assert lignes.iloc[1]["client"] is None
    # 07:45 à Londres en décembre = 07:45 UTC
    assert lignes.iloc[0]["date"] == pd.Timestamp("2009-12-01 07:45", tz="UTC")


def test_catalogue_prix_median_et_description(nettoye):
    lignes, _ = nettoye
    produits = importation.catalogue(lignes).set_index("reference")
    assert produits.loc["85048", "prix_vente"] == 6.95
    assert produits.loc["22041", "nom"] == "CARD"


def test_simulation_reproductible_et_independante_du_sous_ensemble(nettoye):
    lignes, _ = nettoye
    catalogue = importation.catalogue(lignes)
    complet = simulation.enrichir_catalogue(catalogue).set_index("reference")
    seul = simulation.enrichir_catalogue(catalogue.iloc[[0]]).set_index("reference")
    ref = catalogue.iloc[0]["reference"]
    assert complet.loc[ref, "cout_achat"] == seul.loc[ref, "cout_achat"]
    assert 0 < complet.loc[ref, "cout_achat"] < complet.loc[ref, "prix_vente"]


def test_categories_par_mots_cles():
    assert simulation.categorie_de("WHITE HANGING HEART T-LIGHT HOLDER") == "Bougies et lumières"
    assert simulation.categorie_de("PAPER CHAIN KIT 50'S CHRISTMAS") == "Noël"
    assert simulation.categorie_de("???") == "Divers"


def test_stock_simule_jamais_negatif():
    dates = pd.date_range("2010-01-04 10:00", periods=20, freq="7D", tz="UTC")
    lignes = pd.DataFrame({
        "reference": "85048",
        "date": dates,
        "quantite": [5, 30, 2, 0, 50, 1, 1, 1, 80, 3, 3, 3, 3, 3, 40, 1, 1, 1, 1, 1],
        "est_retour": False,
    })
    lignes = lignes[lignes["quantite"] > 0]
    receptions, seuils = simulation.simuler_stock(lignes, {"85048": 14})

    mouvements = [(r.date, r.quantite) for r in receptions] + [
        (d, -q) for d, q in zip(lignes["date"], lignes["quantite"])
    ]
    stock = 0
    for _, quantite in sorted(mouvements):
        stock += quantite
        assert stock >= 0
    assert seuils["85048"] >= 1
