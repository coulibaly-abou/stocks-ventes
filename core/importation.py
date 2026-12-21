"""Lecture et nettoyage du jeu Online Retail II (UCI, CC BY 4.0).

Colonnes source : Invoice, StockCode, Description, Quantity, InvoiceDate, Price,
Customer ID, Country. Les factures « C… » sont des annulations, traitées comme des retours.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

URL_SOURCE = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
COLONNES = {
    "Invoice": "facture",
    "StockCode": "reference",
    "Description": "description",
    "Quantity": "quantite",
    "InvoiceDate": "date",
    "Price": "prix",
    "Customer ID": "client",
    "Country": "pays",
}
# Un produit a un code à 5 chiffres, éventuellement suivi d'une ou deux lettres (85123A).
# Les autres codes (POST, M, DOT, BANK CHARGES, AMAZONFEE, gift_…) sont des frais ou des
# écritures comptables, pas des articles.
MOTIF_REFERENCE_PRODUIT = r"^\d{5}[A-Z]{0,2}$"
FUSEAU_SOURCE = "Europe/London"


@dataclass
class Rapport:
    lignes_lues: int = 0
    retirees: dict[str, int] = field(default_factory=dict)

    def retirer(self, motif: str, masque: pd.Series) -> None:
        self.retirees[motif] = self.retirees.get(motif, 0) + int(masque.sum())


def lire_source(chemin: Path) -> pd.DataFrame:
    """Lit le fichier Excel (2 feuilles) ou un CSV (.csv / .csv.gz) déjà converti.

    Après la première lecture d'un .xlsx, une copie .csv.gz est écrite à côté : les relances
    sont alors bien plus rapides.
    """
    chemin = Path(chemin)
    if chemin.suffix == ".xlsx":
        cache = chemin.with_name(chemin.stem.lower() + ".csv.gz")
        if cache.exists():
            logger.info("Lecture du cache %s", cache)
            return _lire_csv(cache)
        logger.info("Lecture de %s (plusieurs minutes)…", chemin)
        feuilles = pd.read_excel(chemin, sheet_name=None, dtype={"Invoice": str, "StockCode": str})
        brut = pd.concat(feuilles.values(), ignore_index=True)
        brut.to_csv(cache, index=False)
        logger.info("Cache écrit : %s", cache)
        return brut
    return _lire_csv(chemin)


def _lire_csv(chemin: Path) -> pd.DataFrame:
    return pd.read_csv(chemin, dtype={"Invoice": str, "StockCode": str}, parse_dates=["InvoiceDate"])


def nettoyer(brut: pd.DataFrame) -> tuple[pd.DataFrame, Rapport]:
    """Renvoie une ligne par article vendu ou retourné, quantités toujours positives.

    Colonnes : facture, reference, description, quantite, date (UTC), prix, client, pays,
    est_retour.
    """
    rapport = Rapport(lignes_lues=len(brut))
    df = brut.rename(columns=COLONNES)[list(COLONNES.values())].copy()
    df["facture"] = df["facture"].astype(str).str.strip()
    df["reference"] = df["reference"].astype(str).str.strip().str.upper()
    df["description"] = df["description"].astype("string").str.strip()
    df["pays"] = df["pays"].astype(str).str.strip()

    doublons = df.duplicated()
    rapport.retirer("doublons exacts", doublons)
    df = df[~doublons]

    ajustements = df["facture"].str.startswith("A")
    rapport.retirer("ajustements de dettes (factures A)", ajustements)
    df = df[~ajustements]

    non_produits = ~df["reference"].str.match(MOTIF_REFERENCE_PRODUIT)
    rapport.retirer("codes hors produits (port, frais…)", non_produits)
    df = df[~non_produits]

    prix_invalides = ~(df["prix"] > 0)
    rapport.retirer("prix nul ou négatif", prix_invalides)
    df = df[~prix_invalides]

    df["est_retour"] = df["facture"].str.startswith("C")
    coherentes = (df["est_retour"] & (df["quantite"] < 0)) | (~df["est_retour"] & (df["quantite"] > 0))
    rapport.retirer("quantité incohérente avec le type de facture", ~coherentes)
    df = df[coherentes].copy()
    df["quantite"] = df["quantite"].abs().astype("int64")

    df["client"] = df["client"].map(lambda v: None if pd.isna(v) else str(int(v)))
    df["date"] = (
        pd.to_datetime(df["date"])
        .dt.tz_localize(FUSEAU_SOURCE, ambiguous=False, nonexistent="shift_forward")
        .dt.tz_convert("UTC")
    )
    # Une facture = une commande : on garde la date, le client et le pays de sa 1re ligne.
    entete = df.groupby("facture", sort=False)[["date", "client", "pays"]].transform("first")
    df[["date", "client", "pays"]] = entete
    # transform() remplace None par NaN : on remet None pour « pas de client ».
    df["client"] = df["client"].astype(object).where(df["client"].notna(), None)
    return df.reset_index(drop=True), rapport


def catalogue(lignes: pd.DataFrame) -> pd.DataFrame:
    """Un produit par référence : description la plus fréquente, prix médian des ventes."""
    ventes = lignes[~lignes["est_retour"]]
    source_prix = ventes if not ventes.empty else lignes
    prix = source_prix.groupby("reference")["prix"].median()
    prix_retours = lignes.groupby("reference")["prix"].median()
    descriptions = (
        lignes.dropna(subset=["description"])
        .groupby("reference")["description"]
        .agg(lambda serie: serie.value_counts().index[0])
    )
    produits = pd.DataFrame({"reference": sorted(lignes["reference"].unique())})
    produits["nom"] = produits["reference"].map(descriptions).fillna("SANS DESCRIPTION")
    produits["prix_vente"] = (
        produits["reference"].map(prix).fillna(produits["reference"].map(prix_retours)).round(2)
    )
    produits["prix_vente"] = produits["prix_vente"].clip(lower=0.01)
    return produits
