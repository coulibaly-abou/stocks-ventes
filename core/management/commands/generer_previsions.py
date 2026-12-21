"""Calcule et enregistre les prévisions hebdomadaires (table Prevision).

    python manage.py generer_previsions

1. Période de test : prévisions de la référence (tous les produits) et du modèle (ses 50
   produits), pour comparer réel et prévu dans Power BI.
2. Les 4 semaines qui suivent la dernière semaine complète : modèle s'il est retenu et que
   le produit fait partie de son périmètre, sinon moyenne des 4 dernières semaines.
"""

from datetime import date
from decimal import Decimal

import joblib
import pandas as pd
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from core.models import Prevision, Produit
from ml import features as F

TAILLE_LOT = 5000


class Command(BaseCommand):
    help = "Génère les prévisions sur 4 semaines à partir de ml/models/model_<version>.joblib."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--modele", default="v1", help="Version du fichier model_<version>.joblib")

    def handle(self, *args, **options) -> None:
        chemin = settings.ML_MODELS_DIR / f"model_{options['modele']}.joblib"
        modele = joblib.load(chemin) if chemin.exists() else None
        if modele is None:
            self.stdout.write(self.style.WARNING(f"{chemin.name} absent : référence seule."))

        ventes, _retours, fin = F.charger(connection)
        if ventes.empty:
            self.stdout.write(self.style.WARNING("Aucune vente : rien à prévoir."))
            return
        jeu_complet = F.construire(F.series_denses(ventes, fin), avec_cible=False)

        previsions = []
        if modele is not None:
            debut_test = pd.Timestamp(modele["debut_test"])
            test = jeu_complet[(jeu_complet["semaine"] >= debut_test) & (jeu_complet["semaine"] <= pd.Timestamp(fin))]
            previsions += self._lignes(test, F.prevision_reference(test), F.VERSION_REFERENCE)
            test_modele = test[test["reference"].isin(modele["produits"])]
            previsions += self._lignes(test_modele, self._predire(modele, test_modele), modele["version"])

        avenir = jeu_complet[jeu_complet["origine"] == pd.Timestamp(fin)]
        avenir = avenir[avenir["produit_id"].isin(Produit.objects.filter(actif=True).values_list("pk", flat=True))]
        par_modele = (
            avenir["reference"].isin(modele["produits"]) if modele and modele["retenu"]
            else pd.Series(False, index=avenir.index)
        )
        previsions += self._lignes(avenir[~par_modele], F.prevision_reference(avenir[~par_modele]), F.VERSION_REFERENCE)
        if par_modele.any():
            previsions += self._lignes(avenir[par_modele], self._predire(modele, avenir[par_modele]), modele["version"])

        with transaction.atomic():
            Prevision.objects.all().delete()
            Prevision.objects.bulk_create(previsions, batch_size=TAILLE_LOT)
        self.stdout.write(self.style.SUCCESS(
            f"{len(previsions)} prévisions enregistrées (dernière semaine complète : {fin}, "
            f"modèle {'retenu' if modele and modele['retenu'] else 'non utilisé'})."
        ))

    @staticmethod
    def _predire(modele: dict, jeu: pd.DataFrame):
        # Aucun produit du périmètre du modèle dans ces données (ex. extrait partiel)
        if jeu.empty:
            return []
        return modele["modele"].predict(F.matrice(jeu)).clip(min=0)

    @staticmethod
    def _lignes(jeu: pd.DataFrame, valeurs, version: str) -> list[Prevision]:
        return [
            Prevision(
                produit_id=int(produit),
                origine=_jour(origine),
                semaine=_jour(semaine),
                horizon=int(horizon),
                quantite_prevue=Decimal(str(round(float(valeur), 2))),
                version_modele=version,
            )
            for produit, origine, semaine, horizon, valeur in zip(
                jeu["produit_id"], jeu["origine"], jeu["semaine"], jeu["horizon"], valeurs
            )
        ]


def _jour(horodatage: pd.Timestamp) -> date:
    return horodatage.date()
