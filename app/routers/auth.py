"""Routes d'authentification (connexion, profil, déconnexion) et contexte d'espace marque."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Request

from app.db.database import get_connection
from app.routers.deps import AppRuntime
from app.schemas.auth import LoginRequest
from app.schemas.tenant import TenantOut
from app.services.auth_service import (
    authenticate_user,
    get_current_user_from_header,
    revoke_access_token,
)
from app.services.collector_service import CollectorError


def build_auth_router(rt: AppRuntime) -> APIRouter:
    """Crée les endpoints d'authentification et `/workspace/{slug}/context`."""
    router = APIRouter()

    @router.post("/api/v1/auth/login", tags=["Auth"])
    def auth_login(login_req: LoginRequest, request: Request) -> dict[str, Any]:
        """Connecte l'utilisateur sur la marque choisie et renvoie un jeton JWT."""
        client_host = request.client.host if request.client else "local"
        if rt.settings.trusted_proxy:
            forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            if forwarded:
                client_host = forwarded
        token_resp = authenticate_user(rt.active_db_url, login_req, rt.settings, client_key=client_host)
        return token_resp.model_dump()

    @router.get("/api/v1/auth/me", tags=["Auth"])
    def auth_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Renvoie les informations du compte actuellement connecté."""
        user_out, _payload = get_current_user_from_header(rt.active_db_url, authorization, rt.settings)
        return user_out.model_dump()

    @router.post("/api/v1/auth/logout", tags=["Auth"])
    def auth_logout(authorization: str | None = Header(default=None)) -> dict[str, str]:
        """Révoque immédiatement le jeton JWT côté serveur (liste noire SQL)."""
        return revoke_access_token(rt.active_db_url, authorization, rt.settings)

    @router.get("/api/v1/workspace/{slug}/context", tags=["Workspace"])
    def workspace_context(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Charge les métadonnées de la marque active et ses compteurs principaux."""
        clean_slug, _payload, user_out = rt.authorize_workspace(slug, authorization)
        with get_connection(rt.active_db_url) as conn:
            tenant_row = conn.execute(
                "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
                (clean_slug,),
            ).fetchone()
            if tenant_row is None:
                raise CollectorError(f"Plateforme introuvable : {slug}", status_code=404)
            tenant_id = tenant_row["id"]
            counts = {
                "matches": conn.execute("SELECT COUNT(*) AS cnt FROM matches WHERE tenant_id = ?", (tenant_id,)).fetchone()["cnt"],
                "promotions": conn.execute("SELECT COUNT(*) AS cnt FROM promotions WHERE tenant_id = ?", (tenant_id,)).fetchone()["cnt"],
                "player_events": conn.execute("SELECT COUNT(*) AS cnt FROM player_events WHERE tenant_id = ?", (tenant_id,)).fetchone()["cnt"],
            }

        return {
            "tenant": TenantOut.from_row(tenant_row).model_dump(),
            "user": user_out.model_dump(),
            "counts": counts,
        }

    return router
