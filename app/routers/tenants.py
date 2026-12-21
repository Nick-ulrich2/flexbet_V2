"""Routes de santé système et de gestion des plateformes (tenants)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Header
from sqlalchemy.exc import IntegrityError

from app.core.security import hash_password
from app.db.database import get_connection
from app.routers.deps import AppRuntime
from app.schemas.tenant import TenantCreate, TenantOut
from app.services.auth_service import AuthError, get_current_user_from_header
from app.services.collector_service import CollectorError


def build_tenants_router(rt: AppRuntime) -> APIRouter:
    """Crée les endpoints `/health` et `/api/v1/tenants`."""
    router = APIRouter()

    @router.get("/health", tags=["System"])
    def health() -> dict[str, Any]:
        """Vérifie que l'API et la base de données répondent correctement."""
        with get_connection(rt.active_db_url) as conn:
            count = conn.execute("SELECT COUNT(*) AS cnt FROM tenants WHERE is_active = 1").fetchone()["cnt"]
        dialect = "postgresql" if rt.active_db_url.startswith("postgresql") else "sqlite"
        return {
            "status": "ok",
            "app": rt.settings.app_name,
            "env": rt.settings.app_env,
            "db_ready": True,
            "db_dialect": dialect,
            "active_tenants": count,
        }

    @router.get("/api/v1/tenants", tags=["Tenants"])
    def list_tenants() -> dict[str, list[dict[str, Any]]]:
        """Liste les marques actives (utilisé par le menu déroulant de connexion)."""
        with get_connection(rt.active_db_url) as conn:
            rows = conn.execute("SELECT * FROM tenants WHERE is_active = 1 ORDER BY slug").fetchall()
        return {"tenants": [TenantOut.from_row(r).model_dump() for r in rows]}

    @router.post("/api/v1/tenants", status_code=201, tags=["Tenants"])
    def create_tenant(
        payload: TenantCreate,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Crée une nouvelle plateforme (et son manager optionnel). Réservé à l'admin groupe."""
        user_out, _token_payload = get_current_user_from_header(rt.active_db_url, authorization, rt.settings)
        if user_out.role != "group_admin":
            raise AuthError("Action réservée à l'administrateur groupe.", status_code=403)

        tenant_id = f"ten_{payload.slug}_{uuid.uuid4().hex[:6]}"
        try:
            with get_connection(rt.active_db_url) as conn:
                conn.execute(
                    """
                    INSERT INTO tenants (
                        id, slug, name, domain, country_code, currency,
                        primary_color, secondary_color, logo_path,
                        payment_methods_json, scraper_adapter, is_active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 1)
                    """,
                    (
                        tenant_id,
                        payload.slug,
                        payload.name,
                        payload.domain,
                        payload.country_code,
                        payload.currency,
                        payload.primary_color,
                        payload.secondary_color,
                        json.dumps(payload.payment_methods),
                        payload.scraper_adapter,
                    ),
                )
                # Si un e-mail + mot de passe manager sont fournis, on crée son compte dans la même transaction.
                if payload.manager_email and payload.manager_password:
                    manager_id = f"usr_{payload.slug}_{uuid.uuid4().hex[:6]}"
                    manager_name = payload.manager_full_name or f"Manager {payload.name}"
                    conn.execute(
                        """
                        INSERT INTO users (
                            id, tenant_id, email, full_name, password_hash, role, is_active
                        ) VALUES (?, ?, ?, ?, ?, 'brand_manager', 1)
                        """,
                        (
                            manager_id,
                            tenant_id,
                            payload.manager_email,
                            manager_name,
                            hash_password(payload.manager_password),
                        ),
                    )
                conn.commit()
                row = conn.execute("SELECT * FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
        except IntegrityError as exc:
            raise CollectorError(
                f"La plateforme '{payload.slug}' ou l'e-mail manager existe déjà.",
                status_code=409,
            ) from exc

        return TenantOut.from_row(row).model_dump()

    @router.get("/api/v1/tenants/{slug}", tags=["Tenants"])
    def get_tenant(slug: str) -> dict[str, Any]:
        """Retourne les réglages publics d'une plateforme précise."""
        clean_slug = slug.strip().lower()
        with get_connection(rt.active_db_url) as conn:
            row = conn.execute("SELECT * FROM tenants WHERE slug = ? AND is_active = 1", (clean_slug,)).fetchone()
        if row is None:
            raise CollectorError(f"Plateforme introuvable : {slug}", status_code=404)
        return TenantOut.from_row(row).model_dump()

    return router
