from pathlib import Path

from django.db import migrations

DOSSIER_SQL = Path(__file__).resolve().parents[2] / "sql"


def lire(nom: str) -> str:
    return (DOSSIER_SQL / nom).read_text(encoding="utf-8")


def vue_v1() -> str:
    """Retour arrière : la définition de fait_previsions dans bi_vues_v1.sql."""
    v1 = lire("bi_vues_v1.sql")
    return v1[v1.index("CREATE OR REPLACE VIEW bi.fait_previsions"):]


class Migration(migrations.Migration):
    dependencies = [("core", "0004_bi_reader")]

    operations = [
        migrations.RunSQL(sql=lire("bi_fait_previsions_v2.sql"), reverse_sql=vue_v1()),
    ]
