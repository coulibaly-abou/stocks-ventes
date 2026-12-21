"""Charge Online Retail II dans PostgreSQL, avec le stock et les coûts simulés.

    python manage.py import_ventes --telecharger --remplacer
    python manage.py import_ventes --fichier data/demo/online_retail_ii_extrait.csv.gz --remplacer
"""

import logging
import time
import urllib.request
import zipfile
from datetime import timedelta
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core import importation, simulation
from core.models import Categorie, Client, Commande, Fournisseur, MouvementStock, Produit

logger = logging.getLogger(__name__)

FICHIER_PAR_DEFAUT = settings.BASE_DIR / "data" / "raw" / "online_retail_II.xlsx"
EXTRAIT = settings.BASE_DIR / "data" / "demo" / "online_retail_ii_extrait.csv.gz"
JOURS_INACTIVITE = 90  # un produit non vendu depuis 90 jours n'est plus actif
TABLES = [
    "core_prevision",
    "core_mouvementstock",
    "core_lignecommande",
    "core_commande",
    "core_client",
    "core_produit",
    "core_fournisseur",
    "core_categorie",
]


class Command(BaseCommand):
    help = "Importe les ventes Online Retail II et simule stock, coûts et fournisseurs."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--fichier", type=Path, default=FICHIER_PAR_DEFAUT)
        parser.add_argument("--telecharger", action="store_true", help="Télécharge le jeu UCI si absent.")
        parser.add_argument("--remplacer", action="store_true", help="Vide les tables métier avant import.")
        parser.add_argument("--graine", type=int, default=simulation.GRAINE)
        parser.add_argument(
            "--ecrire-extrait",
            type=int,
            metavar="N",
            help="Écrit aussi l'extrait de démo (N produits les plus vendus) dans data/demo/.",
        )

    def handle(self, *args, **options) -> None:
        debut = time.monotonic()
        fichier: Path = options["fichier"]
        if not fichier.exists():
            if not options["telecharger"]:
                raise CommandError(f"{fichier} introuvable. Ajoutez --telecharger.")
            self._telecharger(fichier)

        brut = importation.lire_source(fichier)
        if options["ecrire_extrait"]:
            self._ecrire_extrait(brut, options["ecrire_extrait"])

        lignes, rapport = importation.nettoyer(brut)
        self.stdout.write(f"{rapport.lignes_lues} lignes lues, {len(lignes)} gardées.")
        for motif, nombre in rapport.retirees.items():
            self.stdout.write(f"  - retirées ({motif}) : {nombre}")

        produits = simulation.enrichir_catalogue(importation.catalogue(lignes), options["graine"])
        delais = {
            ref: simulation.FOURNISSEURS[idx][1]
            for ref, idx in zip(produits["reference"], produits["fournisseur"])
        }
        receptions, seuils = simulation.simuler_stock(lignes, delais)
        produits["seuil_alerte"] = produits["reference"].map(seuils).fillna(0).astype(int)
        derniere_vente = lignes.loc[~lignes["est_retour"]].groupby("reference")["date"].max()
        limite = lignes["date"].max() - timedelta(days=JOURS_INACTIVITE)
        produits["actif"] = produits["reference"].map(derniere_vente).ge(limite).fillna(False)

        with transaction.atomic():
            self._preparer_tables(options["remplacer"])
            self._ecrire(produits, lignes, receptions)
        with connection.cursor() as curseur:
            curseur.execute("ANALYZE")
        self.stdout.write(self.style.SUCCESS(f"Import terminé en {time.monotonic() - debut:.0f} s."))

    # --- étapes ------------------------------------------------------------------------

    def _telecharger(self, fichier: Path) -> None:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        archive = fichier.parent / "online_retail_ii.zip"
        self.stdout.write(f"Téléchargement de {importation.URL_SOURCE}…")
        urllib.request.urlretrieve(importation.URL_SOURCE, archive)  # noqa: S310 (URL fixe https)
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(fichier.parent)
        if not fichier.exists():
            raise CommandError(f"Archive téléchargée mais {fichier.name} absent.")

    def _ecrire_extrait(self, brut: pd.DataFrame, nombre: int) -> None:
        ventes = brut[brut["Quantity"] > 0]
        top = ventes.groupby("StockCode")["Quantity"].sum().nlargest(nombre).index
        extrait = brut[brut["StockCode"].isin(top)]
        EXTRAIT.parent.mkdir(parents=True, exist_ok=True)
        extrait.to_csv(EXTRAIT, index=False)
        self.stdout.write(f"Extrait écrit : {EXTRAIT} ({len(extrait)} lignes).")

    def _preparer_tables(self, remplacer: bool) -> None:
        if remplacer:
            with connection.cursor() as curseur:
                curseur.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        elif Commande.objects.exists() or Produit.objects.exists():
            raise CommandError("La base contient déjà des données : relancez avec --remplacer.")

    def _ecrire(self, produits: pd.DataFrame, lignes: pd.DataFrame, receptions) -> None:
        categories = {
            nom: Categorie.objects.create(nom=nom).pk for nom in sorted(produits["categorie"].unique())
        }
        fournisseurs = [
            Fournisseur.objects.create(
                nom=nom,
                email=f"commandes@{nom.lower().replace(' ', '-')}.example",
                delai_livraison_jours=delai,
            ).pk
            for nom, delai in simulation.FOURNISSEURS
        ]
        objets = Produit.objects.bulk_create(
            Produit(
                reference=p.reference,
                nom=p.nom[:200],
                categorie_id=categories[p.categorie],
                fournisseur_id=fournisseurs[p.fournisseur],
                prix_vente=round(p.prix_vente, 2),
                cout_achat=round(p.cout_achat, 2),
                seuil_alerte=int(p.seuil_alerte),
                actif=bool(p.actif),
            )
            for p in produits.itertuples()
        )
        id_produit = {p.reference: p.pk for p in objets}
        couts = dict(zip(produits["reference"], produits["cout_achat"].round(2)))

        clients = lignes.dropna(subset=["client"]).groupby("client")["pays"].first()
        id_client = {
            c.code: c.pk
            for c in Client.objects.bulk_create(Client(code=code, pays=pays) for code, pays in clients.items())
        }
        self.stdout.write(f"{len(objets)} produits, {len(id_client)} clients.")

        id_commande = self._copier_commandes(lignes, id_client)
        self._copier_lignes_et_sorties(lignes, id_commande, id_produit, couts)
        self._copier_receptions(receptions, id_produit)

    def _copier_commandes(self, lignes: pd.DataFrame, id_client: dict) -> dict[str, int]:
        factures = lignes.groupby("facture", sort=False).agg(
            date=("date", "first"), client=("client", "first"), retour=("est_retour", "first")
        )
        with connection.cursor() as curseur:
            with curseur.cursor.copy(
                "COPY core_commande (numero, client_id, date, statut, type) FROM STDIN"
            ) as copie:
                for numero, f in factures.iterrows():
                    copie.write_row((
                        numero,
                        id_client.get(f.client) if f.client else None,
                        f.date.to_pydatetime(),
                        Commande.Statut.VALIDEE,
                        Commande.Type.RETOUR if f.retour else Commande.Type.VENTE,
                    ))
            curseur.execute("SELECT numero, id FROM core_commande WHERE numero IS NOT NULL")
            correspondance = dict(curseur.fetchall())
        self.stdout.write(f"{len(correspondance)} commandes (factures).")
        return correspondance

    def _copier_lignes_et_sorties(self, lignes, id_commande, id_produit, couts) -> None:
        commande_ids = lignes["facture"].map(id_commande).tolist()
        produit_ids = lignes["reference"].map(id_produit).tolist()
        cout_unitaires = lignes["reference"].map(couts).tolist()
        dates = [d.to_pydatetime() for d in lignes["date"]]
        lignes_valeurs = list(zip(
            commande_ids, produit_ids, lignes["quantite"].tolist(), lignes["prix"].round(2).tolist(),
            cout_unitaires, lignes["est_retour"].tolist(), dates,
        ))
        with connection.cursor() as curseur:
            with curseur.cursor.copy(
                "COPY core_lignecommande (commande_id, produit_id, quantite, prix_unitaire, cout_unitaire)"
                " FROM STDIN"
            ) as copie:
                for commande, produit, quantite, prix, cout, _retour, _date in lignes_valeurs:
                    copie.write_row((commande, produit, quantite, prix, cout))
            with curseur.cursor.copy(
                "COPY core_mouvementstock (produit_id, type, quantite, date, commande_id, commentaire)"
                " FROM STDIN"
            ) as copie:
                for commande, produit, quantite, _prix, _cout, retour, date in lignes_valeurs:
                    if retour:
                        copie.write_row((produit, MouvementStock.Type.RETOUR, quantite, date, commande,
                                         "Retour importé (facture C)"))
                    else:
                        copie.write_row((produit, MouvementStock.Type.SORTIE, -quantite, date, commande,
                                         "Vente importée"))
        self.stdout.write(f"{len(lignes_valeurs)} lignes de commande et autant de mouvements.")

    def _copier_receptions(self, receptions, id_produit) -> None:
        with connection.cursor() as curseur:
            with curseur.cursor.copy(
                "COPY core_mouvementstock (produit_id, type, quantite, date, commentaire) FROM STDIN"
            ) as copie:
                for r in receptions:
                    copie.write_row((id_produit[r.reference], MouvementStock.Type.ENTREE, r.quantite,
                                     r.date.to_pydatetime(), r.commentaire))
        self.stdout.write(f"{len(receptions)} réceptions simulées.")
