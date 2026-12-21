"""Routes de l'IA Stratège : génération de campagnes, édition SMS et exports PDF/Excel."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from fastapi.responses import FileResponse

from app.ai.schemas import CampaignGenerateRequest, CampaignSmsUpdateRequest
from app.routers.deps import AppRuntime
from app.services.strategy_service import (
    generate_tenant_campaign,
    get_campaign_export_path,
    list_tenant_campaigns,
    update_campaign_sms,
)


def build_campaigns_router(rt: AppRuntime) -> APIRouter:
    """Crée les endpoints liés aux campagnes CRM générées par Gemini."""
    router = APIRouter(tags=["AI Strategist"])

    @router.post("/api/v1/workspace/{slug}/campaigns/generate")
    def workspace_campaign_generate(
        slug: str,
        req: CampaignGenerateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Génère une nouvelle campagne (plan IA + SMS + PDF + Excel) en FR ou EN."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return generate_tenant_campaign(
            rt.active_db_url,
            clean_slug,
            req,
            generator_fn=rt.strategy_generator_override,
            exports_root=rt.exports_dir_override,
            scraper=rt.scraper_override,
        )

    @router.get("/api/v1/workspace/{slug}/campaigns")
    def workspace_campaigns_list(
        slug: str,
        limit: int = Query(default=20, ge=1, le=100),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Liste les dernières campagnes enregistrées pour la marque active."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return list_tenant_campaigns(rt.active_db_url, clean_slug, limit=limit)

    @router.patch("/api/v1/workspace/{slug}/campaigns/{campaign_id}/sms")
    def workspace_campaign_update_sms(
        slug: str,
        campaign_id: str,
        req: CampaignSmsUpdateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Sauvegarde les modifications apportées par le marketeur au texte SMS (et met à jour le PDF)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return update_campaign_sms(rt.active_db_url, clean_slug, campaign_id, req.sms_text)

    def _download_campaign_file(
        slug: str,
        campaign_id: str,
        kind: Literal["pdf", "excel"],
        authorization: str | None,
    ) -> FileResponse:
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        file_path = get_campaign_export_path(rt.active_db_url, clean_slug, campaign_id, kind=kind)
        media_type = (
            "application/pdf"
            if kind == "pdf"
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        return FileResponse(path=file_path, media_type=media_type, filename=file_path.name)

    @router.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/pdf")
    def workspace_campaign_pdf(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        """Télécharge le cahier des charges PDF d'une campagne."""
        return _download_campaign_file(slug, campaign_id, "pdf", authorization)

    @router.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/excel")
    def workspace_campaign_excel(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        """Télécharge la liste Excel des joueurs éligibles d'une campagne."""
        return _download_campaign_file(slug, campaign_id, "excel", authorization)

    return router
