"""Dépendances partagées par tous les routeurs FastAPI (config, BDD et contrôle d'accès)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.services.auth_service import AuthError, get_current_user_from_header


@dataclass
class AppRuntime:
    """Regroupe les paramètres actifs de l'application et les doubles éventuels utilisés par les tests."""

    active_db_url: str
    settings: Settings
    scraper_override: Any = None
    dataset_path_override: Path | None = None
    models_dir_override: Path | None = None
    strategy_generator_override: Any = None
    exports_dir_override: Path | None = None
    max_csv_upload_bytes: int = 10 * 1024 * 1024

    def authorize_workspace(self, slug: str, authorization: str | None) -> tuple[str, dict[str, Any], Any]:
        """Vérifie le jeton JWT et empêche un manager d'accéder aux données d'une autre marque."""
        clean_slug = slug.strip().lower()
        user_out, payload = get_current_user_from_header(self.active_db_url, authorization, self.settings)
        if user_out.role != "group_admin" and payload.get("tenant_slug") != clean_slug:
            raise AuthError("Accès interdit hors de votre marque active.", status_code=403)
        return clean_slug, payload, user_out
