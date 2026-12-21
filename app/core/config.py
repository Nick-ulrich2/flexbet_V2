"""Paramètres d'environnement chargés via Pydantic & python-dotenv."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


class Settings(BaseModel):
    """Configuration applicative isolée du moteur SQL (SQLite dev / PostgreSQL-Supabase prod)."""

    app_name: str = "KoraIQ API"
    app_env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(PROJECT_ROOT / 'data' / 'betting_v2.db').as_posix()}",
    )
    migrations_dir: Path = PROJECT_ROOT / "migrations"
    secret_key: str = os.getenv("SECRET_KEY", "dev-secret-change-me-32-chars-minimum")
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "480"))
    remember_me_ttl_minutes: int = int(os.getenv("REMEMBER_ME_TTL_MINUTES", "43200"))
    odds_api_key: str = os.getenv("ODDS_API_KEY", "").strip()
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_dev_model: str = os.getenv("GEMINI_DEV_MODEL", "gemini-2.5-flash").strip()
    gemini_prod_models: list[str] = [
        m.strip()
        for m in os.getenv("GEMINI_PROD_MODELS", "gemini-2.5-flash,gemini-2.5-flash-lite").split(",")
        if m.strip()
    ]
    gemini_timeout_ms: int = int(os.getenv("GEMINI_TIMEOUT_MS", "25000") or "25000")
    smtp_host: str = os.getenv("SMTP_HOST", "").strip()
    smtp_port: int = int(os.getenv("SMTP_PORT", "587") or "587")
    smtp_user: str = os.getenv("SMTP_USER", "").strip()
    smtp_password: str = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_from: str = os.getenv("SMTP_FROM", "").strip()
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
    cors_origins: list[str] = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
        if origin.strip()
    ]

    def validate_production_security(self) -> None:
        """Empêche le démarrage en production avec une clé secrète par défaut ou trop courte."""
        if self.app_env == "production" and (
            self.secret_key.startswith("dev-") or len(self.secret_key) < 32
        ):
            raise RuntimeError("SECRET_KEY sécurisée (>= 32 caractères) obligatoire en production.")


def get_settings() -> Settings:
    """Retourne les paramètres actifs."""
    return Settings()


def normalize_database_url(target: str | Path) -> str:
    """Normalise une URL ou un chemin vers une URL SQLAlchemy compatible SQLite & PostgreSQL."""
    if isinstance(target, Path):
        return f"sqlite:///{target.resolve().as_posix()}"

    raw = str(target).strip()
    if raw.startswith("sqlite:///"):
        file_part = raw[len("sqlite:///") :]
        path = Path(file_part)
        resolved = path if path.is_absolute() else (PROJECT_ROOT / path)
        return f"sqlite:///{resolved.as_posix()}"

    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    if raw.startswith("postgresql+psycopg://"):
        return raw

    path = Path(raw)
    resolved = path if path.is_absolute() else (PROJECT_ROOT / path)
    return f"sqlite:///{resolved.as_posix()}"


def resolve_sqlite_path(database_url: str) -> Path:
    """Extrait le chemin disque lorsque DATABASE_URL pointe vers SQLite."""
    normalized = normalize_database_url(database_url)
    prefix = "sqlite:///"
    if not normalized.startswith(prefix):
        raise ValueError(f"Cette URL n'est pas un fichier SQLite : {database_url}")
    return Path(normalized[len(prefix) :])
