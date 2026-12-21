"""Séries hebdomadaires et variables de prévision, partagées par l'entraînement et Django.

Une ligne = (produit, origine t, horizon h). Toutes les variables ne dépendent que des
semaines <= t : la prévision de t + h n'utilise rien de ce qui suit l'origine.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd

HORIZONS = (1, 2, 3, 4)
NB_RETARDS = 8
VERSION_REFERENCE = "moyenne_4s"
# Le produit est identifié par sa référence (stable d'un import à l'autre), pas par son id.
VARIABLES = [
    "reference",
    "horizon",
    *[f"retard_{k}" for k in range(NB_RETARDS)],
    "moy_4",
    "moy_8",
    "moy_12",
    "ecart_type_4",
    "an_passe",
    "semaine_annee",
    "mois",
]
VARIABLES_CATEGORIELLES = ["reference"]

SQL_HEBDO = """
SELECT l.produit_id,
       p.reference,
       DATE_TRUNC('week', c.date AT TIME ZONE 'Europe/Paris')::date AS semaine,
       SUM(l.quantite) AS quantite
FROM core_lignecommande l
JOIN core_commande c ON c.id = l.commande_id
JOIN core_produit p ON p.id = l.produit_id
WHERE c.statut = 'VALIDEE' AND c.type = '{type}'
GROUP BY 1, 2, 3
"""
SQL_VENTES_HEBDO = SQL_HEBDO.format(type="VENTE")
SQL_RETOURS_HEBDO = SQL_HEBDO.format(type="RETOUR")

SQL_DERNIER_JOUR = "SELECT MAX(date AT TIME ZONE 'Europe/Paris')::date FROM core_commande"


def derniere_semaine_complete(dernier_jour: date) -> date:
    """Lundi de la dernière semaine terminée (la semaine du dernier jour est partielle,
    sauf si ce jour est un dimanche)."""
    lundi = dernier_jour - timedelta(days=dernier_jour.weekday())
    return lundi if dernier_jour.weekday() == 6 else lundi - timedelta(days=7)


def lire(connexion, requete: str) -> pd.DataFrame:
    with connexion.cursor() as curseur:
        curseur.execute(requete)
        colonnes = [c[0] for c in curseur.description]
        return pd.DataFrame(curseur.fetchall(), columns=colonnes)


def charger(connexion) -> tuple[pd.DataFrame, pd.DataFrame, date]:
    """Ventes brutes et retours par produit et semaine, et lundi de la dernière semaine complète."""
    ventes = lire(connexion, SQL_VENTES_HEBDO)
    retours = lire(connexion, SQL_RETOURS_HEBDO)
    with connexion.cursor() as curseur:
        curseur.execute(SQL_DERNIER_JOUR)
        (dernier_jour,) = curseur.fetchone()
    for df in (ventes, retours):
        df["semaine"] = pd.to_datetime(df["semaine"])
        df["quantite"] = df["quantite"].astype(float)
    return ventes, retours, derniere_semaine_complete(dernier_jour)


def series_denses(ventes: pd.DataFrame, fin: date) -> pd.DataFrame:
    """Complète par des zéros : chaque produit a une ligne par semaine, de sa 1re vente à `fin`."""
    fin = pd.Timestamp(fin)
    ventes = ventes[ventes["semaine"] <= fin]
    morceaux = []
    for (produit_id, reference), groupe in ventes.groupby(["produit_id", "reference"]):
        semaines = pd.date_range(groupe["semaine"].min(), fin, freq="7D")
        serie = groupe.set_index("semaine")["quantite"].reindex(semaines, fill_value=0.0)
        morceaux.append(pd.DataFrame({
            "produit_id": produit_id, "reference": reference, "semaine": semaines, "quantite": serie.values,
        }))
    if not morceaux:
        return pd.DataFrame(columns=["produit_id", "reference", "semaine", "quantite"])
    return pd.concat(morceaux, ignore_index=True)


def construire(dense: pd.DataFrame, avec_cible: bool = True) -> pd.DataFrame:
    """Variables pour chaque (produit, origine, horizon). `cible` = ventes de la semaine prévue."""
    dense = dense.sort_values(["produit_id", "semaine"]).reset_index(drop=True)
    groupe = dense.groupby("produit_id")["quantite"]
    base = dense[["produit_id", "reference", "semaine"]].rename(columns={"semaine": "origine"}).copy()
    for k in range(NB_RETARDS):
        base[f"retard_{k}"] = groupe.shift(k)
    for fenetre in (4, 8, 12):
        base[f"moy_{fenetre}"] = groupe.transform(lambda s, f=fenetre: s.rolling(f, min_periods=f).mean())
    base["ecart_type_4"] = groupe.transform(lambda s: s.rolling(4, min_periods=4).std())

    lignes = []
    for h in HORIZONS:
        bloc = base.copy()
        bloc["horizon"] = h
        bloc["semaine"] = bloc["origine"] + pd.Timedelta(weeks=h)
        # Même semaine un an avant la semaine prévue : t + h - 52, connue si h <= 52
        bloc["an_passe"] = groupe.shift(52 - h)
        bloc["semaine_annee"] = bloc["semaine"].dt.isocalendar().week.astype(int)
        bloc["mois"] = bloc["semaine"].dt.month
        if avec_cible:
            bloc["cible"] = groupe.shift(-h)
        lignes.append(bloc)
    jeu = pd.concat(lignes, ignore_index=True)
    jeu = jeu.dropna(subset=["moy_4"])
    if avec_cible:
        jeu = jeu.dropna(subset=["cible"])
    return jeu.reset_index(drop=True)


def prevision_reference(jeu: pd.DataFrame) -> np.ndarray:
    """Référence du cahier des charges : moyenne des 4 dernières semaines, pour chaque horizon."""
    return jeu["moy_4"].to_numpy()


def mae(reel: np.ndarray, prevu: np.ndarray) -> float:
    return float(np.mean(np.abs(reel - prevu)))


def wape(reel: np.ndarray, prevu: np.ndarray) -> float:
    total = np.sum(np.abs(reel))
    return float(np.sum(np.abs(reel - prevu)) / total) if total else float("nan")


def matrice(jeu: pd.DataFrame) -> pd.DataFrame:
    x = jeu[VARIABLES].copy()
    x["reference"] = x["reference"].astype("category")
    return x
