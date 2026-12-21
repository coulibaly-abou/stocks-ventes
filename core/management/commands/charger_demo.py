"""Données de démonstration en une commande.

    python manage.py charger_demo            # extrait de 100 produits (fourni dans data/demo)
    python manage.py charger_demo --complet  # jeu complet (téléchargé si absent)

Crée aussi un compte par rôle (gestionnaire, vendeur, direction) et un administrateur,
avec le mot de passe DEMO_PASSWORD du fichier .env.
"""

import os

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from core.management.commands.import_ventes import EXTRAIT
from core.permissions import DIRECTION, GESTIONNAIRE, VENDEUR

COMPTES = [
    ("gestionnaire", GESTIONNAIRE),
    ("vendeur", VENDEUR),
    ("direction", DIRECTION),
]


class Command(BaseCommand):
    help = "Charge les données de démonstration et crée un compte par rôle."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--complet", action="store_true", help="Jeu complet au lieu de l'extrait.")
        parser.add_argument("--comptes-seulement", action="store_true", help="Crée les comptes sans toucher aux données.")

    def handle(self, *args, **options) -> None:
        mot_de_passe = os.environ.get("DEMO_PASSWORD", "")
        if not mot_de_passe or mot_de_passe == "a-changer":
            raise CommandError("Renseignez DEMO_PASSWORD dans .env.")

        self._creer_comptes(mot_de_passe)
        if options["comptes_seulement"]:
            self.stdout.write(self.style.SUCCESS("Comptes créés : admin, gestionnaire, vendeur, direction."))
            return
        if options["complet"]:
            call_command("import_ventes", "--telecharger", "--remplacer", stdout=self.stdout)
        else:
            call_command("import_ventes", "--fichier", str(EXTRAIT), "--remplacer", stdout=self.stdout)
        call_command("generer_previsions", stdout=self.stdout)
        self.stdout.write(self.style.SUCCESS(
            "Démo prête. Comptes : admin, gestionnaire, vendeur, direction (mot de passe : DEMO_PASSWORD)."
        ))

    def _creer_comptes(self, mot_de_passe: str) -> None:
        for nom, role in COMPTES:
            utilisateur, _ = User.objects.get_or_create(username=nom)
            utilisateur.set_password(mot_de_passe)
            utilisateur.save()
            utilisateur.groups.set([Group.objects.get(name=role)])
        admin, _ = User.objects.get_or_create(username="admin", defaults={"is_staff": True, "is_superuser": True})
        admin.is_staff = admin.is_superuser = True
        admin.set_password(mot_de_passe)
        admin.save()
