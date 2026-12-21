#!/bin/sh
# Attend PostgreSQL, applique les migrations et les fichiers statiques, puis lance la commande.
set -e

python - <<'EOF'
import os, time
import psycopg

for tentative in range(30):
    try:
        psycopg.connect(
            dbname=os.environ["POSTGRES_DB"],
            user=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            host=os.environ.get("POSTGRES_HOST", "db"),
            port=os.environ.get("POSTGRES_PORT", "5432"),
        ).close()
        break
    except psycopg.OperationalError:
        print("PostgreSQL pas encore prêt…", flush=True)
        time.sleep(1)
else:
    raise SystemExit("PostgreSQL injoignable après 30 s")
EOF

if [ "${SKIP_MIGRATIONS:-0}" != "1" ]; then
    python manage.py migrate --noinput
    python manage.py configurer_bi_reader
    python manage.py collectstatic --noinput -v 0
fi

exec "$@"
