"""Routes de planification et d'envoi des rapports e-mail automatiques.

CONTEXTE DANS LE PROJET :
- Qui appelle ces routes ? La page `/emails` du frontend :
  - `GET /email-schedules` : affiche la liste des destinataires et si le SMTP est prêt.
  - `POST /email-schedules` : formulaire pour ajouter une adresse (quotidien / hebdo / mensuel).
  - `DELETE /email-schedules/{id}` : bouton supprimer sur une règle d'envoi.
  - `POST /email-schedules/send-now` : bouton « Envoyer maintenant » (test ou diffusion réelle).
  - `GET /email-schedules/eml/{filename}` : télécharge l'aperçu `.eml` local si SMTP est vide.
- Où se trouve la logique métier ? Dans `app/services/email_service.py` (envoi SMTP réel
  avec pièces jointes PDF + Excel, ou fichier `.eml` local en mode démo).
- En cas de bug d'envoi, quoi vérifier en premier ? Les variables `SMTP_HOST`, `SMTP_PORT`,
  `SMTP_USER`, `SMTP_PASSWORD` et `SMTP_FROM` dans `.env`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Header
from fastapi.responses import FileResponse

from app.ai.schemas import EmailScheduleCreate, EmailSendNowRequest
from app.routers.deps import AUTH_COOKIE_NAME, AppRuntime
from app.services.email_service import (
    create_email_schedule,
    delete_email_schedule,
    get_email_eml_path,
    list_email_schedules,
    send_tenant_campaign_email,
)


def build_emails_router(app_runtime: AppRuntime) -> APIRouter:
    """Crée les endpoints de gestion et d'envoi immédiat des rapports e-mail."""
    router = APIRouter(tags=["Emails"])

    @router.get("/api/v1/workspace/{slug}/email-schedules")
    def workspace_email_schedules_list(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Liste les règles d'envoi automatique et indique si l'envoi SMTP réel est configuré."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return list_email_schedules(
            app_runtime.active_db_url,
            platform_slug,
            settings=app_runtime.settings,
        )

    @router.post("/api/v1/workspace/{slug}/email-schedules", status_code=201)
    def workspace_email_schedules_create(
        slug: str,
        schedule_request: EmailScheduleCreate,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Ajoute un nouveau destinataire automatique pour la plateforme active."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return create_email_schedule(
            app_runtime.active_db_url,
            platform_slug,
            schedule_request,
        )

    @router.delete("/api/v1/workspace/{slug}/email-schedules/{schedule_id}")
    def workspace_email_schedules_delete(
        slug: str,
        schedule_id: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Supprime une règle d'envoi appartenant à la plateforme active."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return delete_email_schedule(app_runtime.active_db_url, platform_slug, schedule_id)

    @router.post("/api/v1/workspace/{slug}/email-schedules/send-now")
    def workspace_email_send_now(
        slug: str,
        send_now_request: EmailSendNowRequest | None = None,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Envoie la campagne tout de suite (soit vers une adresse test, soit à tous les inscrits)."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        effective_request = send_now_request or EmailSendNowRequest()

        return send_tenant_campaign_email(
            app_runtime.active_db_url,
            platform_slug,
            recipient_email=effective_request.recipient_email,
            campaign_id=effective_request.campaign_id,
            settings=app_runtime.settings,
            exports_root=app_runtime.exports_dir_override,
        )

    @router.get("/api/v1/workspace/{slug}/email-schedules/eml/{filename}")
    def workspace_email_preview_eml(
        slug: str,
        filename: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> FileResponse:
        """Permet de télécharger un fichier `.eml` d'aperçu créé localement quand SMTP est absent."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        preview_eml_path = get_email_eml_path(
            app_runtime.active_db_url,
            platform_slug,
            filename,
            exports_root=app_runtime.exports_dir_override,
        )
        return FileResponse(
            path=preview_eml_path,
            media_type="message/rfc822",
            filename=preview_eml_path.name,
        )

    return router
