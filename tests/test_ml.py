"""Variables de prévision (pas de fuite du futur) et génération des prévisions en base."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from django.core.management import call_command

from core.models import Commande, LigneCommande, Prevision
from ml import features as F


def serie(quantites: list[float], produit_id: int = 1) -> pd.DataFrame:
    semaines = pd.date_range("2010-01-04", periods=len(quantites), freq="7D")
    return pd.DataFrame({"produit_id": produit_id, "reference": f"R{produit_id}", "semaine": semaines,
                         "quantite": quantites})


def test_derniere_semaine_complete():
    assert F.derniere_semaine_complete(date(2011, 12, 9)) == date(2011, 11, 28)  # vendredi
    assert F.derniere_semaine_complete(date(2011, 12, 11)) == date(2011, 12, 5)  # dimanche


def test_series_denses_completent_par_des_zeros():
    ventes = serie([5.0, 7.0]).iloc[[0]]
    dense = F.series_denses(ventes, date(2010, 1, 18))
    assert dense["quantite"].tolist() == [5.0, 0.0, 0.0]


def test_variables_n_utilisent_que_le_passe():
    jeu = F.construire(serie([float(i) for i in range(1, 21)]))
    ligne = jeu[(jeu["origine"] == pd.Timestamp("2010-03-01")) & (jeu["horizon"] == 2)].iloc[0]
    # Semaine 2010-03-01 = 9e semaine → quantité 9
    assert ligne["retard_0"] == 9 and ligne["retard_3"] == 6
    assert ligne["moy_4"] == np.mean([6, 7, 8, 9])
    assert ligne["cible"] == 11
    assert ligne["semaine"] == pd.Timestamp("2010-03-15")


def test_reference_moyenne_4_semaines():
    jeu = F.construire(serie([4.0, 8.0, 0.0, 4.0, 10.0]))
    assert F.prevision_reference(jeu.iloc[:1])[0] == 4.0


def test_mae_et_wape():
    reel, prevu = np.array([10.0, 0.0, 30.0]), np.array([12.0, 1.0, 27.0])
    assert F.mae(reel, prevu) == 2.0
    assert F.wape(reel, prevu) == pytest.approx(6 / 40)


@pytest.mark.django_db
def test_generer_previsions_sans_modele_utilise_la_reference(creer_produit, settings, tmp_path):
    settings.ML_MODELS_DIR = tmp_path
    produit = creer_produit(stock=500)
    debut = datetime(2011, 9, 5, 10, tzinfo=timezone.utc)
    for semaine in range(12):
        commande = Commande.objects.create(
            date=debut + timedelta(weeks=semaine), statut=Commande.Statut.VALIDEE
        )
        LigneCommande.objects.create(
            commande=commande, produit=produit, quantite=10, prix_unitaire=1, cout_unitaire=1
        )

    call_command("generer_previsions")

    previsions = Prevision.objects.filter(produit=produit).order_by("horizon")
    assert [p.horizon for p in previsions] == [1, 2, 3, 4]
    assert all(p.quantite_prevue == 10 and p.version_modele == "moyenne_4s" for p in previsions)
