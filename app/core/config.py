"""Chargement centralisé des réglages du projet depuis le fichier `.env`.

CONTEXTE DANS LE PROJET :
- Qui lit ce fichier ? Presque tout le backend (`app/main.py`, `app/ai/client.py`,
  `app/services/auth_service.py`, `app/services/collector_service.py`,
  `app/services/email_service.py`).
- Pourquoi c'est pratique ? Toutes les clés API, mots de passe SMTP et paramètres
  de base de données sont lus ici une seule fois, jamais écrits en dur dans le code.
- En cas de bug de configuration, quoi vérifier en premier ? Que ton fichier `.env`
  à la racine du projet contient bien les bonnes variables (sans guillemets inutiles
  et sans espaces autour du `=`).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel

# Racine du projet (`betting-ai-analytics-v2/`).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _split_csv_env_list(raw_env_value: str) -> list[str]:
    """Découpe une variable texte séparée par des virgules en liste propre sans espaces."""
    clean_items: list[str] = []
    for raw_item in raw_env_value.split(","):
        trimmed_item = raw_item.strip()
        if trimmed_item:
            clean_items.append(trimmed_item)
    return clean_items


class Settings(BaseModel):
    """Tous les réglages de Kora (base SQLite en local ou PostgreSQL en production)."""

    app_name: str = "Kora API"
    app_env: str = os.getenv("APP_ENV", "development")

    # Base de données : SQLite local par défaut, ou URL PostgreSQL/Supabase en production.
    database_url: str = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(PROJECT_ROOT / 'data' / 'betting_v2.db').as_posix()}",
    )
    migrations_dir: Path = PROJECT_ROOT / "migrations"

    # Sécurité des connexions (jetons signés + durée de vie normale / "Se souvenir de moi").
    secret_key: str = os.getenv("SECRET_KEY", "dev-secret-change-me-32-chars-minimum")
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "480"))
    remember_me_ttl_minutes: int = int(os.getenv("REMEMBER_ME_TTL_MINUTES", "43200"))

    # Clé légale The Odds API pour récupérer les matchs, scores et cotes (/matches).
    odds_api_key: str = os.getenv("ODDS_API_KEY", "").strip()

    # Clé API Unsplash pour récupérer des photos d'ambiance sportives libres de droits sur les affiches.
    unsplash_access_key: str = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()

    # Clé API TheSportsDB pour récupérer les blasons PNG transparents des équipes (123 = clé publique gratuite V1).
    thesportsdb_api_key: str = os.getenv("THESPORTSDB_API_KEY", "123").strip()

    # Paramètres Google Gemini pour l'IA Stratège (/campaigns).
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_dev_model: str = os.getenv("GEMINI_DEV_MODEL", "gemini-3.5-flash-lite").strip()
    gemini_prod_models: list[str] = _split_csv_env_list(
        os.getenv("GEMINI_PROD_MODELS", "gemini-4-hydrogen,gemini-3.8-flash,gemini-3.5-flash-lite")
    )
    # Temps maximal d'attente pour un appel Gemini (25 000 ms = 25 secondes).
    gemini_timeout_ms: int = int(os.getenv("GEMINI_TIMEOUT_MS", "25000") or "25000")

    # Paramètres d'envoi réel d'e-mails SMTP (/emails). Si vides → aperçu local `.eml`.
    smtp_host: str = os.getenv("SMTP_HOST", "").strip()
    smtp_port: int = int(os.getenv("SMTP_PORT", "587") or "587")
    smtp_user: str = os.getenv("SMTP_USER", "").strip()
    smtp_password: str = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_from: str = os.getenv("SMTP_FROM", "").strip()

    # Options de montée en charge (laisser vide / true en local sur Windows).
    redis_url: str = os.getenv("REDIS_URL", "").strip()
    enable_scheduler: bool = os.getenv("ENABLE_SCHEDULER", "true").strip().lower() not in {
        "0",
        "false",
        "no",
    }
    trusted_proxy: bool = os.getenv("TRUSTED_PROXY", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }

    # Adresses frontend autorisées à parler à cette API (sécurité navigateur CORS).
    cors_origins: list[str] = _split_csv_env_list(
        os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    )

    def validate_production_security(self) -> None:
        """Refuse de démarrer en production si la clé secrète est encore celle de test."""
        is_default_key = self.secret_key.startswith("dev-")
        is_key_too_short = len(self.secret_key) < 32
        if self.app_env == "production" and (is_default_key or is_key_too_short):
            raise RuntimeError("SECRET_KEY sécurisée (>= 32 caractères) obligatoire en production.")


def get_settings() -> Settings:
    """Retourne un objet Settings contenant la configuration active."""
    return Settings()


def normalize_database_url(target: str | Path) -> str:
    """Met n'importe quel chemin de base au format SQLAlchemy (SQLite ou PostgreSQL)."""
    if isinstance(target, Path):
        return f"sqlite:///{target.resolve().as_posix()}"

    raw_url = str(target).strip()

    if raw_url.startswith("sqlite:///"):
        relative_or_abs_file = raw_url[len("sqlite:///") :]
        file_path = Path(relative_or_abs_file)
        resolved_path = file_path if file_path.is_absolute() else (PROJECT_ROOT / file_path)
        return f"sqlite:///{resolved_path.as_posix()}"

    # Certains hébergeurs donnent "postgres://" au lieu de "postgresql+psycopg://".
    if raw_url.startswith("postgres://"):
        return "postgresql+psycopg://" + raw_url[len("postgres://") :]
    if raw_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw_url[len("postgresql://") :]
    if raw_url.startswith("postgresql+psycopg://"):
        return raw_url

    file_path = Path(raw_url)
    resolved_path = file_path if file_path.is_absolute() else (PROJECT_ROOT / file_path)
    return f"sqlite:///{resolved_path.as_posix()}"


def resolve_sqlite_path(database_url: str) -> Path:
    """Extrait le vrai chemin du fichier `.db` quand on utilise SQLite en local."""
    normalized_url = normalize_database_url(database_url)
    sqlite_prefix = "sqlite:///"
    if not normalized_url.startswith(sqlite_prefix):
        raise ValueError(f"Cette URL n'est pas un fichier SQLite : {database_url}")
    return Path(normalized_url[len(sqlite_prefix) :])
