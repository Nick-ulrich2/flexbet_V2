"""Utilitaire CLI pour copier la base SQLite locale vers PostgreSQL / Supabase.

Exemple d'utilisation :
    python scripts/migrate_sqlite_to_postgres.py \
        --source sqlite:///data/betting_v2.db \
        --target postgresql+psycopg://user:password@host:5432/betting_v2
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from app.core.config import normalize_database_url
from app.db.database import get_engine, init_database

# Ordre respectant strictement les clés étrangères (parents avant enfants).
TABLES_IN_ORDER = [
    "tenants",
    "users",
    "matches",
    "odds_snapshots",
    "promotions",
    "casino_games",
    "player_events",
    "model_registry",
    "player_churn_scores",
    "scrape_jobs",
    "campaigns",
    "email_schedules",
    "revoked_tokens",
]


def copy_sqlite_to_postgres(source_url: str, target_url: str, batch_size: int = 1000) -> dict[str, int]:
    """Initialise le schéma cible puis copie toutes les lignes par lots sans saturer la mémoire."""
    src_norm = normalize_database_url(source_url)
    dst_norm = normalize_database_url(target_url)
    init_database(dst_norm)

    src_engine = get_engine(src_norm)
    dst_engine = get_engine(dst_norm)
    copied: dict[str, int] = {}

    with src_engine.connect() as src_conn, dst_engine.begin() as dst_conn:
        for table in TABLES_IN_ORDER:
            result = src_conn.execute(text(f"SELECT * FROM {table}")).mappings()
            total_for_table = 0
            stmt = None
            while True:
                batch = [dict(r) for r in result.fetchmany(batch_size)]
                if not batch:
                    break
                if stmt is None:
                    cols = list(batch[0].keys())
                    col_list = ", ".join(cols)
                    val_list = ", ".join(f":{c}" for c in cols)
                    stmt = text(f"INSERT INTO {table} ({col_list}) VALUES ({val_list}) ON CONFLICT DO NOTHING")
                dst_conn.execute(stmt, batch)
                total_for_table += len(batch)
            copied[table] = total_for_table

    return copied


def main() -> None:
    parser = argparse.ArgumentParser(description="Migre les données SQLite locales vers PostgreSQL/Supabase.")
    parser.add_argument("--source", default="sqlite:///data/betting_v2.db", help="URL SQLite source")
    parser.add_argument("--target", required=True, help="URL PostgreSQL cible")
    args = parser.parse_args()

    stats = copy_sqlite_to_postgres(args.source, args.target)
    print("Migration terminée :")
    for table, count in stats.items():
        print(f"  - {table}: {count} ligne(s) lue(s)")


if __name__ == "__main__":
    main()
