"""Entraîne LightGBM sur les 50 produits les plus vendus et le compare à la moyenne 4 semaines.

    python -m ml.train            # écrit ml/models/model_v1.joblib et rapport_v1.json

Découpage par date de la semaine prévue (jamais aléatoire) :
    entraînement < DEBUT_VALIDATION <= validation < DEBUT_TEST <= test <= dernière semaine complète
Le modèle n'est « retenu » que s'il bat la référence (WAPE) sur le test.
"""

import argparse
import json
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path

import joblib
import lightgbm as lgb
import pandas as pd

from ml import features as F

logger = logging.getLogger("ml.train")

DOSSIER_MODELES = Path(__file__).resolve().parent / "models"
NB_PRODUITS = 50
DEBUT_VALIDATION = pd.Timestamp("2011-06-06")
DEBUT_TEST = pd.Timestamp("2011-09-05")
GRAINE = 2026
PARAMETRES = {
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 20,
    "feature_fraction": 0.9,
    "bagging_fraction": 0.9,
    "bagging_freq": 1,
    "seed": GRAINE,
    "deterministic": True,
    "force_row_wise": True,
    "verbose": -1,
}
OBJECTIFS = ("l1", "tweedie")


def produits_les_plus_vendus(ventes: pd.DataFrame, retours: pd.DataFrame, nombre: int) -> list[str]:
    """Références du top N en quantité nette (ventes - retours), sur l'entraînement seulement."""
    avant = lambda df: df[df["semaine"] < DEBUT_VALIDATION]  # noqa: E731
    net = avant(ventes).groupby("reference")["quantite"].sum().sub(
        avant(retours).groupby("reference")["quantite"].sum(), fill_value=0
    )
    return [str(r) for r in net.nlargest(nombre).index]


def entrainer(jeu_entrainement: pd.DataFrame, jeu_validation: pd.DataFrame, objectif: str) -> lgb.Booster:
    donnees = lgb.Dataset(F.matrice(jeu_entrainement), jeu_entrainement["cible"],
                          categorical_feature=F.VARIABLES_CATEGORIELLES)
    validation = lgb.Dataset(F.matrice(jeu_validation), jeu_validation["cible"], reference=donnees)
    return lgb.train(
        {**PARAMETRES, "objective": objectif, "metric": "l1"},
        donnees,
        num_boost_round=2000,
        valid_sets=[validation],
        callbacks=[lgb.early_stopping(100, verbose=False)],
    )


def predire(modele: lgb.Booster, jeu: pd.DataFrame):
    return modele.predict(F.matrice(jeu), num_iteration=modele.best_iteration or None).clip(min=0)


def mesures(jeu: pd.DataFrame, prevu) -> dict:
    reel = jeu["cible"].to_numpy()
    resultat = {"mae": F.mae(reel, prevu), "wape": F.wape(reel, prevu), "n": int(len(jeu))}
    par_horizon = {}
    for h in F.HORIZONS:
        masque = (jeu["horizon"] == h).to_numpy()
        par_horizon[str(h)] = {"mae": F.mae(reel[masque], prevu[masque]), "wape": F.wape(reel[masque], prevu[masque])}
    resultat["par_horizon"] = par_horizon
    return resultat


def executer(connexion, version: str) -> dict:
    ventes, retours, fin = F.charger(connexion)
    produits = produits_les_plus_vendus(ventes, retours, NB_PRODUITS)
    dense = F.series_denses(ventes[ventes["reference"].isin(produits)], fin)
    jeu = F.construire(dense)

    entrainement = jeu[jeu["semaine"] < DEBUT_VALIDATION]
    validation = jeu[(jeu["semaine"] >= DEBUT_VALIDATION) & (jeu["semaine"] < DEBUT_TEST)]
    test = jeu[jeu["semaine"] >= DEBUT_TEST]
    logger.info("Lignes : entraînement %d, validation %d, test %d", len(entrainement), len(validation), len(test))

    # Choix de l'objectif sur la validation (jamais sur le test)
    candidats = {}
    for objectif in OBJECTIFS:
        modele = entrainer(entrainement, validation, objectif)
        candidats[objectif] = (F.wape(validation["cible"].to_numpy(), predire(modele, validation)), modele)
        logger.info("Validation %s : WAPE %.3f (%d arbres)", objectif, candidats[objectif][0], modele.best_iteration)
    objectif = min(candidats, key=lambda o: candidats[o][0])
    iterations = candidats[objectif][1].best_iteration

    # Réentraînement sur entraînement + validation, puis évaluation unique sur le test
    avant_test = jeu[jeu["semaine"] < DEBUT_TEST]
    final = lgb.train(
        {**PARAMETRES, "objective": objectif},
        lgb.Dataset(F.matrice(avant_test), avant_test["cible"], categorical_feature=F.VARIABLES_CATEGORIELLES),
        num_boost_round=iterations,
    )
    reference = mesures(test, F.prevision_reference(test))
    lightgbm = mesures(test, predire(final, test))
    retenu = lightgbm["wape"] < reference["wape"]

    rapport = {
        "version": f"lgbm_{version}",
        "date_entrainement": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "produits": produits,
        "objectif": objectif,
        "iterations": iterations,
        "periodes": {
            "entrainement": f"< {DEBUT_VALIDATION.date()}",
            "validation": f"{DEBUT_VALIDATION.date()} -> {(DEBUT_TEST - pd.Timedelta(days=1)).date()}",
            "test": f"{DEBUT_TEST.date()} -> {fin + pd.Timedelta(days=6)}",
        },
        "test": {"reference_moyenne_4s": reference, "lightgbm": lightgbm},
        "retenu": retenu,
    }
    DOSSIER_MODELES.mkdir(exist_ok=True)
    joblib.dump(
        {**rapport, "modele": final, "variables": F.VARIABLES, "debut_test": DEBUT_TEST.date().isoformat()},
        DOSSIER_MODELES / f"model_{version}.joblib",
    )
    (DOSSIER_MODELES / f"rapport_{version}.json").write_text(json.dumps(rapport, indent=2, ensure_ascii=False), encoding="utf-8")
    return rapport


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", default="v1")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.db import connection

    rapport = executer(connection, arguments.version)
    ref, mod = rapport["test"]["reference_moyenne_4s"], rapport["test"]["lightgbm"]
    print(f"Test ({rapport['periodes']['test']}), {len(rapport['produits'])} produits :")
    print(f"  moyenne 4 semaines : MAE {ref['mae']:.1f}  WAPE {ref['wape']:.1%}")
    print(f"  LightGBM ({rapport['objectif']})  : MAE {mod['mae']:.1f}  WAPE {mod['wape']:.1%}")
    print("  => modèle retenu" if rapport["retenu"] else "  => modèle NON retenu : la référence reste utilisée")


if __name__ == "__main__":
    main()
