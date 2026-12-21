from pathlib import Path

from django.db import migrations

SQL = (Path(__file__).resolve().parents[2] / "sql" / "bi_vues_v1.sql").read_text(encoding="utf-8")


class Migration(migrations.Migration):
    dependencies = [("core", "0002_roles")]

    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql="DROP SCHEMA IF EXISTS bi CASCADE;"),
    ]
