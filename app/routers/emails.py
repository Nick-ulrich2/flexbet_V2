"""Routes de gestion et d'envoi des rapports e-mail automatiques (SMTP ou aperçu .eml)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import FileResponse

from app.ai.schemas import EmailScheduleCreate, EmailSendNowRequest
from app.routers.deps import AppRuntime
from app.services.email_service import (
    create_email_schedule,
    delete_email_schedule,
    get_email_eml_path,
    list_email_schedules,
    send_tenant_campaign_email,
)


def build_emails_router(rt: AppRuntime) -> APIRouter:
    """Crée les endpoints de planification et d'envoi immédiat des rapports e-mail."""
    router = APIRouter(tags=["Emails"])

    @router.get("/api/v1/workspace/{slug}/email-schedules")
    def workspace_email_schedules_list(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Liste les destinataires automatiques et indique si le SMTP réel est configuré."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return list_email_schedules(rt.active_db_url, clean_slug, settings=rt.settings)

    @router.post("/api/v1/workspace/{slug}/email-schedules", status_code=201)
    def workspace_email_schedules_create(
        slug: str,
        req: EmailScheduleCreate,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Ajoute une nouvelle règle d'envoi automatique (quotidien, hebdo ou mensuel)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return create_email_schedule(rt.active_db_url, clean_slug, req)

    @router.delete("/api/v1/workspace/{slug}/email-schedules/{schedule_id}")
    def workspace_email_schedules_delete(
        slug: str,
        schedule_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Supprime une règle d'envoi appartenant à la plateforme active."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return delete_email_schedule(rt.active_db_url, clean_slug, schedule_id)

    @router.post("/api/v1/workspace/{slug}/email-schedules/send-now")
    def workspace_email_send_now(
        slug: str,
        req: EmailSendNowRequest | None = None,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Déclenche un envoi immédiat (vers une adresse de test ou tous les destinataires actifs)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        body = req or EmailSendNowRequest()
        return send_tenant_campaign_email(
            rt.active_db_url,
            clean_slug,
            recipient_email=body.recipient_email,
            campaign_id=body.campaign_id,
            settings=rt.settings,
            exports_root=rt.exports_dir_override,
        )

    @router.get("/api/v1/workspace/{slug}/email-schedules/eml/{filename}")
    def workspace_email_preview_eml(
        slug: str,
        filename: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        """Permet de télécharger un aperçu .eml généré en mode démo local (sans SMTP)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        eml_path = get_email_eml_path(
            rt.active_db_url,
            clean_slug,
            filename,
            exports_root=rt.exports_dir_override,
        )
        return FileResponse(path=eml_path, media_type="message/rfc822", filename=eml_path.name)

    return router
