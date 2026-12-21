"""Routes d'authentification et de contexte de l'espace de travail.

CONTEXTE DANS LE PROJET :
- Qui appelle ces routes ?
  - `POST /api/v1/auth/login` : bouton « Se connecter » sur la page `/login`.
  - `GET /api/v1/auth/me` : vérification rapide que la session enregistrée est encore valide.
  - `POST /api/v1/auth/logout` : bouton « Déconnexion » dans la barre latérale du dashboard.
  - `GET /api/v1/workspace/{slug}/context` : page `/dashboard` pour charger le nom de la
    marque et ses compteurs globaux (matchs, promos, événements joueurs).
- Où se trouve la vraie logique ? Dans `app/services/auth_service.py` (vérification du
  mot de passe, anti brute-force et révocation des jetons dans `revoked_tokens`).
- En cas d'erreur 429, quoi vérifier ? Trop d'échecs de connexion sur cette IP/e-mail
  (blocage temporaire de 5 minutes géré par `DistributedRateLimiter`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Header, Request, Response

from app.db.database import get_connection
from app.routers.deps import AUTH_COOKIE_NAME, AppRuntime, resolve_auth_header
from app.schemas.auth import LoginRequest
from app.schemas.tenant import TenantOut
from app.services.auth_service import (
    authenticate_user,
    get_current_user_from_header,
    revoke_access_token,
)
from app.services.collector_service import CollectorError


def build_auth_router(app_runtime: AppRuntime) -> APIRouter:
    """Crée les endpoints de connexion, profil, déconnexion et contexte d'une marque."""
    router = APIRouter()

    @router.post("/api/v1/auth/login", tags=["Auth"])
    def auth_login(login_req: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        """Connecte l'utilisateur sur la plateforme choisie et renvoie un jeton signé + cookie HttpOnly."""
        client_ip_address = request.client.host if request.client else "local"

        # Si l'API est placée derrière un proxy de confiance (Nginx, Render, Cloudflare),
        # on lit la vraie IP du visiteur dans l'en-tête X-Forwarded-For.
        if app_runtime.settings.trusted_proxy:
            forwarded_header = request.headers.get("x-forwarded-for") or ""
            first_forwarded_ip = forwarded_header.split(",")[0].strip()
            if first_forwarded_ip:
                client_ip_address = first_forwarded_ip

        login_response = authenticate_user(
            app_runtime.active_db_url,
            login_req,
            app_runtime.settings,
            client_key=client_ip_address,
        )

        # Cookie HttpOnly inaccessible au JavaScript (protège la session contre le vol XSS).
        response.set_cookie(
            key=AUTH_COOKIE_NAME,
            value=login_response.access_token,
            httponly=True,
            samesite="lax",
            secure=(app_runtime.settings.app_env == "production"),
            max_age=login_response.expires_in_minutes * 60,
            path="/",
        )
        return login_response.model_dump()

    @router.get("/api/v1/auth/me", tags=["Auth"])
    def auth_me(
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie le profil du compte actuellement connecté."""
        effective_auth_header = resolve_auth_header(authorization, cookie_token)
        connected_user, _token_data = get_current_user_from_header(
            app_runtime.active_db_url,
            effective_auth_header,
            app_runtime.settings,
        )
        return connected_user.model_dump()

    @router.post("/api/v1/auth/logout", tags=["Auth"])
    def auth_logout(
        response: Response,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, str]:
        """Ajoute le jeton actif sur liste noire SQL et efface le cookie HttpOnly."""
        effective_auth_header = resolve_auth_header(authorization, cookie_token)
        logout_result = revoke_access_token(
            app_runtime.active_db_url,
            effective_auth_header,
            app_runtime.settings,
        )
        response.delete_cookie(key=AUTH_COOKIE_NAME, path="/")
        return logout_result

    @router.get("/api/v1/workspace/{slug}/context", tags=["Workspace"])
    def workspace_context(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Charge la fiche de la marque active et ses compteurs principaux pour `/dashboard`."""
        platform_slug, _token_data, connected_user = app_runtime.authorize_workspace(
            slug,
            authorization,
            cookie_token,
        )

        with get_connection(app_runtime.active_db_url) as connection:
            platform_row = connection.execute(
                "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
                (platform_slug,),
            ).fetchone()

            if platform_row is None:
                raise CollectorError(f"Plateforme introuvable : {slug}", status_code=404)

            platform_id = platform_row["id"]
            matches_count = connection.execute(
                "SELECT COUNT(*) AS cnt FROM matches WHERE tenant_id = ?",
                (platform_id,),
            ).fetchone()["cnt"]
            promotions_count = connection.execute(
                "SELECT COUNT(*) AS cnt FROM promotions WHERE tenant_id = ?",
                (platform_id,),
            ).fetchone()["cnt"]
            events_count = connection.execute(
                "SELECT COUNT(*) AS cnt FROM player_events WHERE tenant_id = ?",
                (platform_id,),
            ).fetchone()["cnt"]

            platform_counters = {
                "matches": matches_count,
                "promotions": promotions_count,
                "player_events": events_count,
            }

        return {
            "tenant": TenantOut.from_row(platform_row).model_dump(),
            "user": connected_user.model_dump(),
            "counts": platform_counters,
        }

    return router
