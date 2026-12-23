"""Routes de l'IA Stratège : génération de campagnes, édition SMS et exports PDF/Excel.

CONTEXTE DANS LE PROJET :
- Qui appelle ces routes ? La page `/campaigns` du frontend :
  - `POST /campaigns/generate` : bouton « Générer la campagne IA ».
  - `GET /campaigns` : menu déroulant de l'historique des campagnes déjà créées.
  - `PATCH /campaigns/{id}/sms` : bouton « Enregistrer » quand le marketeur corrige le SMS.
  - `GET /campaigns/{id}/pdf` et `/excel` : boutons « Télécharger PDF » et « Télécharger Excel ».
- Où se trouve la logique métier ? Dans `app/services/strategy_service.py` (qui appelle
  `app/ai/client.py` pour Gemini, `pdf_exporter.py` et `excel_exporter.py`).
- En cas de bug à la génération, quoi vérifier en premier ? Qu'un modèle churn a déjà
  été entraîné sur la plateforme, qu'il y a des matchs en base, et que `GEMINI_API_KEY`
  est valide dans `.env`.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Cookie, Header, Query
from fastapi.responses import FileResponse

from app.ai.schemas import CampaignGenerateRequest, CampaignSmsUpdateRequest
from app.core.state_backend import DistributedRateLimiter
from app.routers.deps import AUTH_COOKIE_NAME, AppRuntime
from app.services.collector_service import CollectorError
from app.services.strategy_service import (
    generate_tenant_campaign,
    get_campaign_export_path,
    list_tenant_campaigns,
    update_campaign_sms,
)


def build_campaigns_router(app_runtime: AppRuntime) -> APIRouter:
    """Crée les endpoints des campagnes marketing générées avec Gemini."""
    router = APIRouter(tags=["AI Strategist"])
    # Protège le quota Gemini : max 20 générations par heure et par utilisateur.
    campaign_rate_limiter = DistributedRateLimiter(
        max_failures=20,
        window_seconds=3600,
        redis_url=app_runtime.settings.redis_url,
    )

    @router.post("/api/v1/workspace/{slug}/campaigns/generate")
    def workspace_campaign_generate(
        slug: str,
        campaign_request: CampaignGenerateRequest,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Crée une campagne complète (plan d'action IA + SMS + PDF + Excel) en français ou anglais."""
        platform_slug, _token_data, connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        if app_runtime.strategy_generator_override is None:
            limiter_key = f"cmp:{platform_slug}:{connected_user.id}"
            if campaign_rate_limiter.is_blocked(limiter_key):
                raise CollectorError(
                    "Limite de 20 campagnes générées par heure atteinte. Réessayez plus tard.",
                    status_code=429,
                )
            campaign_rate_limiter.record_failure(limiter_key)
        return generate_tenant_campaign(
            app_runtime.active_db_url,
            platform_slug,
            campaign_request,
            generator_fn=app_runtime.strategy_generator_override,
            exports_root=app_runtime.exports_dir_override,
            scraper=app_runtime.scraper_override,
            settings=app_runtime.settings,
        )

    @router.get("/api/v1/workspace/{slug}/campaigns")
    def workspace_campaigns_list(
        slug: str,
        limit: int = Query(default=20, ge=1, le=100),
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie les dernières campagnes enregistrées pour cette plateforme."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return list_tenant_campaigns(app_runtime.active_db_url, platform_slug, limit=limit)

    @router.patch("/api/v1/workspace/{slug}/campaigns/{campaign_id}/sms")
    def workspace_campaign_update_sms(
        slug: str,
        campaign_id: str,
        sms_update_request: CampaignSmsUpdateRequest,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Enregistre le SMS modifié à la main par le marketeur et régénère le PDF correspondant."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return update_campaign_sms(
            app_runtime.active_db_url,
            platform_slug,
            campaign_id,
            sms_update_request.sms_text,
        )

    def _download_campaign_file(
        slug: str,
        campaign_id: str,
        file_kind: Literal["pdf", "excel", "poster"],
        authorization: str | None,
        cookie_token: str | None,
    ) -> FileResponse:
        """Fonction commune pour télécharger le PDF, l'Excel ou l'affiche PNG d'une campagne."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        export_file_path = get_campaign_export_path(
            app_runtime.active_db_url,
            platform_slug,
            campaign_id,
            kind=file_kind,
        )

        if file_kind == "pdf":
            media_type = "application/pdf"
        elif file_kind == "poster":
            media_type = "image/png"
        else:
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

        return FileResponse(
            path=export_file_path,
            media_type=media_type,
            filename=export_file_path.name,
        )

    @router.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/pdf")
    def workspace_campaign_pdf(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> FileResponse:
        """Télécharge le cahier des charges PDF de la campagne choisie."""
        return _download_campaign_file(slug, campaign_id, "pdf", authorization, cookie_token)

    @router.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/excel")
    def workspace_campaign_excel(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> FileResponse:
        """Télécharge la liste Excel des joueurs contactables (hors Jeu Responsable)."""
        return _download_campaign_file(slug, campaign_id, "excel", authorization, cookie_token)

    @router.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/poster")
    def workspace_campaign_poster(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> FileResponse:
        """Télécharge ou affiche l'affiche marketing PNG générée pour la campagne."""
        return _download_campaign_file(slug, campaign_id, "poster", authorization, cookie_token)

    return router
