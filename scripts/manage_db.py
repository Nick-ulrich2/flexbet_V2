"""Outil CLI simple pour initialiser et inspecter la base de données V2."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.db.database import get_connection, init_database, list_table_names


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestion de la base V2 multi-tenant (SQLAlchemy)")
    parser.add_argument("--init", action="store_true", help="Applique les migrations et insère les marques par défaut.")
    parser.add_argument("--status", action="store_true", help="Affiche l'état des tables et des marques enregistrées.")
    args = parser.parse_args()

    settings = get_settings()
    if args.init or not args.status:
        db_url = init_database(settings.database_url)
        print(f"Base initialisée : {db_url}")

    if args.status:
        with get_connection(settings.database_url) as conn:
            migs = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
            tenants = conn.execute("SELECT slug, name, domain, currency FROM tenants ORDER BY slug").fetchall()
        tables = list_table_names(settings.database_url)
        print(f"Migrations appliquées : {migs}")
        print(f"Tables ({len(tables)}) : {', '.join(tables)}")
        print("Plateformes enregistrées :")
        for t in tenants:
            print(f"  - {t['slug']} : {t['name']} ({t['domain']} · {t['currency']})")


if __name__ == "__main__":
    main()
