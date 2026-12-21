"""Rôle PostgreSQL bi_reader : lecture seule sur le schéma bi, rien d'autre.

Le mot de passe n'est pas dans le dépôt : la commande `configurer_bi_reader` le pose à
partir de BI_READER_PASSWORD (.env) à chaque démarrage du conteneur.
"""

from django.db import migrations

CREER = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_reader') THEN
        CREATE ROLE bi_reader NOLOGIN;
    END IF;
END
$$;
GRANT USAGE ON SCHEMA bi TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA bi TO bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA bi GRANT SELECT ON TABLES TO bi_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bi_reader;
"""

RETIRER = """
REVOKE ALL ON ALL TABLES IN SCHEMA bi FROM bi_reader;
REVOKE USAGE ON SCHEMA bi FROM bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA bi REVOKE SELECT ON TABLES FROM bi_reader;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0003_vues_bi")]

    operations = [migrations.RunSQL(sql=CREER, reverse_sql=RETIRER)]
