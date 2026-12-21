"""Couche base de données unifiée via SQLAlchemy (SQLite WAL en dev, PostgreSQL/Supabase en prod)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from app.core.config import PROJECT_ROOT, normalize_database_url

# Note technique : les identifiants internes `ten_primebet_zw` et `ten_wandabet` sont
# volontairement figés pour ne pas casser les clés étrangères ni les données déjà en base
# (y compris Plateforme Bet 2). Seuls les noms affichés (`name`, `slug`) sont utilisés en UI.
DEFAULT_TENANTS = [
    {
        "id": "ten_primebet_zw",
        "slug": "plateforme-bet-1",
        "name": "Plateforme Bet 1",
        "domain": "bet-platform-1.local",
        "country_code": "ZW",
        "currency": "USD",
        "primary_color": "#B10036",
        "secondary_color": "#18181B",
        "logo_path": "assets/brands/koraiq_pdf.png",
        "payment_methods": ["EcoCash", "OneMoney", "InnBucks", "Omari"],
        "scraper_adapter": "legal_sports_feed",
    },
    {
        "id": "ten_wandabet",
        "slug": "plateforme-bet-2",
        "name": "Plateforme Bet 2",
        "domain": "bet-platform-2.local",
        "country_code": "ZW",
        "currency": "USD",
        "primary_color": "#18181B",
        "secondary_color": "#B10036",
        "logo_path": "assets/brands/wandabet_placeholder.png",
        "payment_methods": ["EcoCash", "InnBucks"],
        "scraper_adapter": "legal_sports_feed",
    },
]

_ENGINE_CACHE: dict[str, Engine] = {}
# Ignore tout '?' contenu à l'intérieur d'un littéral SQL entre apostrophes.
_QMARK_OR_LITERAL_PATTERN = re.compile(r"'(?:''|[^'])*'|(\?)")


def _prepare_sql_and_params(
    sql: str,
    params: Sequence[Any] | dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Convertit les placeholders '?' en paramètres nommés compatibles SQLAlchemy/Postgres."""
    if not params:
        return sql, {}
    if isinstance(params, dict):
        return sql, params

    idx = 0
    param_dict: dict[str, Any] = {}

    def _replace(match: re.Match[str]) -> str:
        nonlocal idx
        if match.group(1) is None:
            return match.group(0)
        key = f"p{idx}"
        param_dict[key] = params[idx]
        idx += 1
        return f":{key}"

    bound_sql = _QMARK_OR_LITERAL_PATTERN.sub(_replace, sql)
    if idx != len(params):
        raise ValueError(f"Nombre de paramètres ({len(params)}) != placeholders ({idx}) dans SQL.")
    return bound_sql, param_dict


def _split_sql_statements(sql_script: str) -> list[str]:
    """Découpe proprement un script .sql multi-instructions sans dépendre d'executescript SQLite."""
    lines = [
        line for line in sql_script.splitlines() if not line.lstrip().startswith("--")
    ]
    cleaned = "\n".join(lines)
    return [stmt.strip() for stmt in cleaned.split(";") if stmt.strip()]


def get_engine(db_target: str | Path) -> Engine:
    """Retourne un Engine SQLAlchemy mis en cache pour SQLite ou PostgreSQL/Supabase."""
    url = normalize_database_url(db_target)
    if url in _ENGINE_CACHE:
        return _ENGINE_CACHE[url]

    if url.startswith("sqlite:///"):
        sqlite_file = Path(url[len("sqlite:///") :])
        sqlite_file.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 10.0},
            poolclass=NullPool,
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode = WAL;")
            cursor.execute("PRAGMA synchronous = NORMAL;")
            cursor.execute("PRAGMA foreign_keys = ON;")
            cursor.close()
    else:
        engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            future=True,
        )

    _ENGINE_CACHE[url] = engine
    return engine


class _SAResultProxy:
    """Expose à la fois .rowcount et .fetchone()/.fetchall() en dictionnaire (RowMapping)."""

    def __init__(self, cursor_result) -> None:
        self._res = cursor_result

    @property
    def rowcount(self) -> int:
        return int(self._res.rowcount or 0)

    def fetchone(self):
        return self._res.mappings().fetchone()

    def fetchall(self):
        return self._res.mappings().fetchall()


class SAConnectionProxy:
    """Façade SQLAlchemy légère préservant la simplicité d'exécution multi-dialectes."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql: str, params: Sequence[Any] | dict[str, Any] | None = None) -> _SAResultProxy:
        bound_sql, bound_params = _prepare_sql_and_params(sql, params)
        return _SAResultProxy(self._conn.execute(text(bound_sql), bound_params))

    def executemany(self, sql: str, seq_of_params: Sequence[Sequence[Any] | dict[str, Any]]):
        if not seq_of_params:
            return None
        sample = seq_of_params[0]
        if isinstance(sample, dict):
            return self._conn.execute(text(sql), list(seq_of_params))
        bound_sql, _ = _prepare_sql_and_params(sql, sample)
        rows = [{f"p{i}": val for i, val in enumerate(item)} for item in seq_of_params]
        return self._conn.execute(text(bound_sql), rows)

    def exec_script(self, sql_script: str) -> None:
        for stmt in _split_sql_statements(sql_script):
            self._conn.execute(text(stmt))

    def commit(self) -> None:
        self._conn.commit()


@contextmanager
def get_connection(db_target: str | Path) -> Iterator[SAConnectionProxy]:
    """Ouvre et ferme proprement une connexion SQLAlchemy (SQLite ou PostgreSQL)."""
    engine = get_engine(db_target)
    with engine.connect() as conn:
        yield SAConnectionProxy(conn)


def list_table_names(db_target: str | Path) -> list[str]:
    """Liste les tables de la base quel que soit le SGBD (SQLite ou PostgreSQL)."""
    engine = get_engine(db_target)
    return sorted(inspect(engine).get_table_names())


def apply_migrations(db_target: str | Path, migrations_dir: Path | None = None) -> list[str]:
    """Applique de façon idempotente les migrations SQL compatibles SQLite & PostgreSQL."""
    mig_dir = migrations_dir or (PROJECT_ROOT / "migrations")
    sql_files = sorted(mig_dir.glob("*.sql"))
    applied_now: list[str] = []

    is_postgres = normalize_database_url(db_target).startswith("postgresql")

    with get_connection(db_target) as conn:
        if is_postgres:
            # Verrou consultatif pour éviter que deux workers n'exécutent la même migration en parallèle.
            conn.execute("SELECT pg_advisory_lock(8421901)")
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()
            rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
            already_applied = {row["version"] for row in rows}

            for sql_file in sql_files:
                version = sql_file.stem
                if version in already_applied:
                    continue
                conn.exec_script(sql_file.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES (?) ON CONFLICT DO NOTHING",
                    (version,),
                )
                conn.commit()
                applied_now.append(version)
        finally:
            if is_postgres:
                conn.execute("SELECT pg_advisory_unlock(8421901)")
                conn.commit()

    return applied_now


def seed_default_tenants(db_target: str | Path) -> int:
    """Insère les plateformes par défaut sans doublon ni syntaxe SQLite."""
    inserted = 0
    with get_connection(db_target) as conn:
        for t in DEFAULT_TENANTS:
            res = conn.execute(
                """
                INSERT INTO tenants (
                    id, slug, name, domain, country_code, currency,
                    primary_color, secondary_color, logo_path,
                    payment_methods_json, scraper_adapter, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT (slug) DO NOTHING
                """,
                (
                    t["id"],
                    t["slug"],
                    t["name"],
                    t["domain"],
                    t["country_code"],
                    t["currency"],
                    t["primary_color"],
                    t["secondary_color"],
                    t["logo_path"],
                    json.dumps(t["payment_methods"]),
                    t["scraper_adapter"],
                ),
            )
            inserted += max(0, res.rowcount or 0)
        conn.commit()
    return inserted


def init_database(database_url: str | Path) -> str:
    """Initialise les migrations, index de performance et le seed multi-marques."""
    normalized_url = normalize_database_url(database_url)
    apply_migrations(normalized_url)
    seed_default_tenants(normalized_url)
    with get_connection(normalized_url) as conn:
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_odds_snapshots_match_time "
            "ON odds_snapshots (match_id, captured_at_utc DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_player_churn_tenant_rg_risk "
            "ON player_churn_scores (tenant_id, responsible_gambling_flag, risk_level, churn_risk_pct DESC)"
        )
        conn.commit()
    return normalized_url
