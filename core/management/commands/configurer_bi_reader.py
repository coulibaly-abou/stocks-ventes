"""Active la connexion du rôle bi_reader avec le mot de passe BI_READER_PASSWORD (.env)."""

import os

from django.core.management.base import BaseCommand
from django.db import connection
from psycopg import sql


class Command(BaseCommand):
    help = "Pose le mot de passe du compte PostgreSQL bi_reader (lecture seule, schéma bi)."

    def handle(self, *args, **options) -> None:
        mot_de_passe = os.environ.get("BI_READER_PASSWORD", "")
        if not mot_de_passe or mot_de_passe == "a-changer":
            self.stdout.write(self.style.WARNING("BI_READER_PASSWORD absent : bi_reader reste sans connexion."))
            return
        connection.ensure_connection()
        with connection.connection.cursor() as curseur:
            curseur.execute(
                sql.SQL("ALTER ROLE bi_reader WITH LOGIN PASSWORD {}").format(sql.Literal(mot_de_passe))
            )
        self.stdout.write(self.style.SUCCESS("bi_reader peut se connecter (lecture seule sur bi)."))
