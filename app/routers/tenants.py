"""Routes de santé du serveur et de gestion des plateformes (marques du groupe).

CONTEXTE DANS LE PROJET :
- Qui appelle ces routes ?
  - `GET /health` : scripts de vérification rapide et `start_demo.ps1`.
  - `GET /api/v1/tenants` : page `/login` pour remplir la liste déroulante des plateformes.
  - `POST /api/v1/tenants` : page `/platforms` (réservée à l'admin groupe) pour créer
    une nouvelle plateforme et éventuellement le compte de son manager.
  - `GET /api/v1/tenants/{slug}` : lecture des réglages publics d'une marque précise.
- Où sont stockées les données ? Dans la table SQL `tenants` (et `users` si un manager
  est créé en même temps).
- En cas de bug 409, quoi vérifier ? Le `slug` (identifiant URL) ou l'e-mail du manager
  existe déjà dans la base de données.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Cookie, Header
from sqlalchemy.exc import IntegrityError

from app.core.security import hash_password
from app.db.database import get_connection
from app.routers.deps import AUTH_COOKIE_NAME, AppRuntime, resolve_auth_header
from app.schemas.tenant import TenantCreate, TenantOut
from app.services.auth_service import AuthError, get_current_user_from_header
from app.services.collector_service import CollectorError


def build_tenants_router(app_runtime: AppRuntime) -> APIRouter:
    """Crée les endpoints `/health` et `/api/v1/tenants`."""
    router = APIRouter()

    @router.get("/health", tags=["System"])
    def health() -> dict[str, Any]:
        """Vérifie en un coup d'œil que l'API et la base de données répondent."""
        with get_connection(app_runtime.active_db_url) as connection:
            active_row = connection.execute(
                "SELECT COUNT(*) AS cnt FROM tenants WHERE is_active = 1"
            ).fetchone()
            active_platforms_count = active_row["cnt"]

        database_type = "postgresql" if app_runtime.active_db_url.startswith("postgresql") else "sqlite"
        return {
            "status": "ok",
            "app": app_runtime.settings.app_name,
            "env": app_runtime.settings.app_env,
            "db_ready": True,
            "db_dialect": database_type,
            "active_tenants": active_platforms_count,
        }

    @router.get("/api/v1/tenants", tags=["Tenants"])
    def list_tenants() -> dict[str, list[dict[str, Any]]]:
        """Renvoie toutes les plateformes actives (sert à remplir le menu sur `/login`)."""
        with get_connection(app_runtime.active_db_url) as connection:
            active_tenant_rows = connection.execute(
                "SELECT * FROM tenants WHERE is_active = 1 ORDER BY slug"
            ).fetchall()

        public_tenants_list: list[dict[str, Any]] = []
        for tenant_row in active_tenant_rows:
            public_tenants_list.append(TenantOut.from_row(tenant_row).model_dump())

        return {"tenants": public_tenants_list}

    @router.post("/api/v1/tenants", status_code=201, tags=["Tenants"])
    def create_tenant(
        payload: TenantCreate,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Crée une nouvelle plateforme (et son manager si fourni). Réservé à l'admin groupe."""
        effective_auth_header = resolve_auth_header(authorization, cookie_token)
        connected_user, _token_data = get_current_user_from_header(
            app_runtime.active_db_url,
            effective_auth_header,
            app_runtime.settings,
        )
        if connected_user.role != "group_admin":
            raise AuthError("Action réservée à l'administrateur groupe.", status_code=403)

        new_tenant_id = f"ten_{payload.slug}_{uuid.uuid4().hex[:6]}"
        payment_methods_text = json.dumps(payload.payment_methods)

        try:
            with get_connection(app_runtime.active_db_url) as connection:
                connection.execute(
                    """
                    INSERT INTO tenants (
                        id, slug, name, domain, country_code, currency,
                        primary_color, secondary_color, logo_path,
                        payment_methods_json, scraper_adapter, is_active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 1)
                    """,
                    (
                        new_tenant_id,
                        payload.slug,
                        payload.name,
                        payload.domain,
                        payload.country_code,
                        payload.currency,
                        payload.primary_color,
                        payload.secondary_color,
                        payment_methods_text,
                        payload.scraper_adapter,
                    ),
                )

                # Si un e-mail et un mot de passe sont saisis sur /platforms, on crée aussi le compte manager.
                if payload.manager_email and payload.manager_password:
                    new_manager_id = f"usr_{payload.slug}_{uuid.uuid4().hex[:6]}"
                    manager_display_name = payload.manager_full_name or f"Manager {payload.name}"
                    hashed_manager_password = hash_password(payload.manager_password)
                    connection.execute(
                        """
                        INSERT INTO users (
                            id, tenant_id, email, full_name, password_hash, role, is_active
                        ) VALUES (?, ?, ?, ?, ?, 'brand_manager', 1)
                        """,
                        (
                            new_manager_id,
                            new_tenant_id,
                            payload.manager_email,
                            manager_display_name,
                            hashed_manager_password,
                        ),
                    )

                connection.commit()
                created_tenant_row = connection.execute(
                    "SELECT * FROM tenants WHERE id = ?",
                    (new_tenant_id,),
                ).fetchone()
        except IntegrityError as duplicate_error:
            raise CollectorError(
                f"La plateforme '{payload.slug}' ou l'e-mail manager existe déjà.",
                status_code=409,
            ) from duplicate_error

        return TenantOut.from_row(created_tenant_row).model_dump()

    @router.get("/api/v1/tenants/{slug}", tags=["Tenants"])
    def get_tenant(slug: str) -> dict[str, Any]:
        """Retourne les informations publiques d'une seule plateforme."""
        normalized_slug = slug.strip().lower()
        with get_connection(app_runtime.active_db_url) as connection:
            tenant_row = connection.execute(
                "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
                (normalized_slug,),
            ).fetchone()

        if tenant_row is None:
            raise CollectorError(f"Plateforme introuvable : {slug}", status_code=404)

        return TenantOut.from_row(tenant_row).model_dump()

    return router
