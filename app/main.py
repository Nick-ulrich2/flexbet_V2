"""Point d'entrée FastAPI du backend V2 (multi-tenant, SQLAlchemy, ML, IA Stratège & Emails)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import json
import logging
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.exc import IntegrityError

from app.ai.schemas import (
    CampaignGenerateRequest,
    CampaignSmsUpdateRequest,
    EmailScheduleCreate,
    EmailSendNowRequest,
)
from app.core.config import Settings, get_settings, normalize_database_url
from app.core.security import hash_password
from app.db.database import get_connection, init_database
from app.schemas.auth import LoginRequest
from app.schemas.tenant import TenantCreate, TenantOut
from app.services.auth_service import (
    AuthError,
    authenticate_user,
    get_current_user_from_header,
    revoke_access_token,
    seed_default_users,
)
from app.services.churn_service import (
    export_churn_targets_csv,
    get_churn_summary,
    import_tenant_players_csv,
    list_churn_targets,
    train_tenant_churn,
)
from app.services.collector_service import (
    CollectorError,
    get_tenant_active_sports_catalog,
    get_tenant_market_snapshot,
    run_tenant_scrape,
)
from app.services.email_service import (
    create_email_schedule,
    delete_email_schedule,
    get_email_eml_path,
    list_email_schedules,
    run_due_email_schedules,
    send_tenant_campaign_email,
)
from app.services.job_service import (
    get_scrape_job,
    list_scrape_jobs,
    recover_interrupted_jobs,
    submit_scrape_job,
)
from app.services.strategy_service import (
    generate_tenant_campaign,
    get_campaign_export_path,
    list_tenant_campaigns,
    update_campaign_sms,
)
from app.services.temporal_service import (
    get_tenant_temporal_summary,
    train_tenant_temporal_churn,
)


def create_app(
    database_url: str | None = None,
    scraper_override=None,
    dataset_path_override: Path | None = None,
    models_dir_override: Path | None = None,
    strategy_generator_override=None,
    exports_dir_override: Path | None = None,
    enable_scheduler: bool = True,
    settings_override: Settings | None = None,
) -> FastAPI:
    """Construit l'application FastAPI avec cycle de vie SQLAlchemy, reprise sur crash & scheduler."""
    settings = settings_override or get_settings()
    settings.validate_production_security()
    active_db_url = normalize_database_url(database_url or settings.database_url)
    max_csv_upload_bytes = 10 * 1024 * 1024

    logger = logging.getLogger(__name__)

    async def _email_scheduler_loop() -> None:
        await asyncio.sleep(15)
        while True:
            try:
                await run_in_threadpool(run_due_email_schedules, active_db_url, settings, exports_dir_override)
            except Exception:
                logger.exception("Erreur lors de l'exécution périodique des envois e-mail")
            await asyncio.sleep(900)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db_target = init_database(active_db_url)
        if settings.app_env != "production":
            seed_default_users(db_target)
        recover_interrupted_jobs(db_target)
        scheduler_task = asyncio.create_task(_email_scheduler_loop()) if enable_scheduler else None
        try:
            yield
        finally:
            if scheduler_task is not None:
                scheduler_task.cancel()
                with suppress(asyncio.CancelledError):
                    await scheduler_task

    fastapi_app = FastAPI(
        title=settings.app_name,
        version="2.0.0",
        debug=(settings.app_env == "development"),
        lifespan=lifespan,
    )

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    fastapi_app.add_middleware(GZipMiddleware, minimum_size=1024)

    @fastapi_app.exception_handler(AuthError)
    async def _auth_error_handler(_request: Request, exc: AuthError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @fastapi_app.exception_handler(CollectorError)
    async def _collector_error_handler(_request: Request, exc: CollectorError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    def _authorize_workspace(slug: str, authorization: str | None) -> tuple[str, dict[str, Any], Any]:
        clean_slug = slug.strip().lower()
        user_out, payload = get_current_user_from_header(active_db_url, authorization, settings)
        if user_out.role != "group_admin" and payload.get("tenant_slug") != clean_slug:
            raise AuthError("Accès interdit hors de votre marque active.", status_code=403)
        return clean_slug, payload, user_out

    @fastapi_app.get("/health", tags=["System"])
    def health() -> dict[str, Any]:
        with get_connection(active_db_url) as conn:
            count = conn.execute("SELECT COUNT(*) AS cnt FROM tenants WHERE is_active = 1").fetchone()["cnt"]
        dialect = "postgresql" if active_db_url.startswith("postgresql") else "sqlite"
        return {
            "status": "ok",
            "app": settings.app_name,
            "env": settings.app_env,
            "db_ready": True,
            "db_dialect": dialect,
            "active_tenants": count,
        }

    @fastapi_app.get("/api/v1/tenants", tags=["Tenants"])
    def list_tenants() -> dict[str, list[dict[str, Any]]]:
        with get_connection(active_db_url) as conn:
            rows = conn.execute("SELECT * FROM tenants WHERE is_active = 1 ORDER BY slug").fetchall()
        return {"tenants": [TenantOut.from_row(r).model_dump() for r in rows]}

    @fastapi_app.post("/api/v1/tenants", status_code=201, tags=["Tenants"])
    def create_tenant(
        payload: TenantCreate,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        user_out, _token_payload = get_current_user_from_header(active_db_url, authorization, settings)
        if user_out.role != "group_admin":
            raise AuthError("Action réservée à l'administrateur groupe.", status_code=403)

        tenant_id = f"ten_{payload.slug}_{uuid.uuid4().hex[:6]}"
        try:
            with get_connection(active_db_url) as conn:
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

    @fastapi_app.get("/api/v1/tenants/{slug}", tags=["Tenants"])
    def get_tenant(slug: str) -> dict[str, Any]:
        clean_slug = slug.strip().lower()
        with get_connection(active_db_url) as conn:
            row = conn.execute("SELECT * FROM tenants WHERE slug = ? AND is_active = 1", (clean_slug,)).fetchone()
        if row is None:
            raise CollectorError(f"Plateforme introuvable : {slug}", status_code=404)
        return TenantOut.from_row(row).model_dump()

    @fastapi_app.post("/api/v1/auth/login", tags=["Auth"])
    def auth_login(login_req: LoginRequest, request: Request) -> dict[str, Any]:
        client_host = request.client.host if request.client else "local"
        token_resp = authenticate_user(active_db_url, login_req, settings, client_key=client_host)
        return token_resp.model_dump()

    @fastapi_app.get("/api/v1/auth/me", tags=["Auth"])
    def auth_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        user_out, _payload = get_current_user_from_header(active_db_url, authorization, settings)
        return user_out.model_dump()

    @fastapi_app.post("/api/v1/auth/logout", tags=["Auth"])
    def auth_logout(authorization: str | None = Header(default=None)) -> dict[str, str]:
        return revoke_access_token(active_db_url, authorization, settings)

    @fastapi_app.get("/api/v1/workspace/{slug}/context", tags=["Workspace"])
    def workspace_context(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, user_out = _authorize_workspace(slug, authorization)
        with get_connection(active_db_url) as conn:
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

    @fastapi_app.post("/api/v1/workspace/{slug}/scrape", tags=["Sports Feed"])
    async def workspace_scrape(
        slug: str,
        mode: str = Query(default="full"),
        sport_key: str | None = Query(default=None),
        async_run: bool = Query(default=False, alias="async"),
        authorization: str | None = Header(default=None),
    ) -> JSONResponse:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        if async_run:
            job = await run_in_threadpool(submit_scrape_job, active_db_url, clean_slug, mode, scraper_override)
            return JSONResponse(job, status_code=202)
        result = await run_in_threadpool(
            run_tenant_scrape,
            active_db_url,
            clean_slug,
            scraper_override,
            mode,
            sport_key,
        )
        return JSONResponse(result, status_code=200)

    @fastapi_app.get("/api/v1/workspace/{slug}/scrape/jobs", tags=["Sports Feed"])
    def workspace_scrape_jobs(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        jobs = list_scrape_jobs(active_db_url, clean_slug)
        return {"tenant_slug": clean_slug, "jobs": jobs}

    @fastapi_app.get("/api/v1/workspace/{slug}/scrape/jobs/{job_id}", tags=["Sports Feed"])
    def workspace_scrape_job_detail(
        slug: str,
        job_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return get_scrape_job(active_db_url, clean_slug, job_id)

    @fastapi_app.get("/api/v1/workspace/{slug}/market", tags=["Sports Feed"])
    def workspace_market(
        slug: str,
        limit: int = Query(default=100, ge=1, le=2000),
        offset: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return get_tenant_market_snapshot(active_db_url, clean_slug, limit=limit, offset=offset)

    @fastapi_app.get("/api/v1/workspace/{slug}/market/sports", tags=["Sports Feed"])
    async def workspace_market_sports(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return await run_in_threadpool(
            get_tenant_active_sports_catalog,
            active_db_url,
            clean_slug,
            scraper_override,
        )

    @fastapi_app.post("/api/v1/workspace/{slug}/players/import", tags=["ML Engine"])
    async def workspace_players_import(
        slug: str,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        content_len_hdr = request.headers.get("content-length")
        if content_len_hdr and content_len_hdr.isdigit() and int(content_len_hdr) > max_csv_upload_bytes:
            raise CollectorError("Fichier CSV trop volumineux (limite 10 Mo).", status_code=413)
        raw_bytes = await request.body()
        if len(raw_bytes) > max_csv_upload_bytes:
            raise CollectorError("Fichier CSV trop volumineux (limite 10 Mo).", status_code=413)
        content_type = (request.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            try:
                body_json = json.loads(raw_bytes.decode("utf-8"))
                raw_bytes = str(body_json.get("csv_content", "")).encode("utf-8")
            except (ValueError, UnicodeDecodeError) as exc:
                raise CollectorError("Payload JSON invalide pour l'import CSV.", status_code=400) from exc
        return await run_in_threadpool(import_tenant_players_csv, active_db_url, clean_slug, raw_bytes)

    @fastapi_app.post("/api/v1/workspace/{slug}/churn/train", tags=["ML Engine"])
    def workspace_churn_train(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return train_tenant_churn(
            active_db_url,
            clean_slug,
            dataset_path=dataset_path_override,
            models_dir=models_dir_override,
        )

    @fastapi_app.get("/api/v1/workspace/{slug}/churn/summary", tags=["ML Engine"])
    def workspace_churn_summary(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return get_churn_summary(active_db_url, clean_slug)

    @fastapi_app.get("/api/v1/workspace/{slug}/churn/targets", tags=["ML Engine"])
    def workspace_churn_targets(
        slug: str,
        exclude_rg: bool = Query(default=True),
        only_rg: bool = Query(default=False),
        risk_level: str | None = Query(default=None),
        persona: str | None = Query(default=None),
        search: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return list_churn_targets(
            active_db_url,
            clean_slug,
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
            search=search,
            limit=limit,
            offset=offset,
        )

    @fastapi_app.get("/api/v1/workspace/{slug}/churn/targets/export", tags=["ML Engine"])
    def workspace_churn_targets_export(
        slug: str,
        exclude_rg: bool = Query(default=True),
        only_rg: bool = Query(default=False),
        risk_level: str | None = Query(default=None),
        persona: str | None = Query(default=None),
        search: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ) -> Response:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        csv_bytes, filename = export_churn_targets_csv(
            active_db_url,
            clean_slug,
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
            search=search,
        )
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @fastapi_app.post("/api/v1/workspace/{slug}/churn/temporal/train", tags=["ML Temporal 21d"])
    def workspace_temporal_churn_train(
        slug: str,
        n_players: int = Query(default=350, ge=80, le=1000),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return train_tenant_temporal_churn(
            active_db_url,
            clean_slug,
            n_players=n_players,
            dataset_path=dataset_path_override,
            models_dir=models_dir_override,
        )

    @fastapi_app.get("/api/v1/workspace/{slug}/churn/temporal/summary", tags=["ML Temporal 21d"])
    def workspace_temporal_churn_summary(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return get_tenant_temporal_summary(active_db_url, clean_slug)

    @fastapi_app.post("/api/v1/workspace/{slug}/campaigns/generate", tags=["AI Strategist"])
    def workspace_campaign_generate(
        slug: str,
        req: CampaignGenerateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return generate_tenant_campaign(
            active_db_url,
            clean_slug,
            req,
            generator_fn=strategy_generator_override,
            exports_root=exports_dir_override,
            scraper=scraper_override,
        )

    @fastapi_app.get("/api/v1/workspace/{slug}/campaigns", tags=["AI Strategist"])
    def workspace_campaigns_list(
        slug: str,
        limit: int = Query(default=20, ge=1, le=100),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return list_tenant_campaigns(active_db_url, clean_slug, limit=limit)

    @fastapi_app.patch("/api/v1/workspace/{slug}/campaigns/{campaign_id}/sms", tags=["AI Strategist"])
    def workspace_campaign_update_sms(
        slug: str,
        campaign_id: str,
        req: CampaignSmsUpdateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return update_campaign_sms(active_db_url, clean_slug, campaign_id, req.sms_text)

    def _download_campaign_file(
        slug: str,
        campaign_id: str,
        kind: Literal["pdf", "excel"],
        authorization: str | None,
    ) -> FileResponse:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        file_path = get_campaign_export_path(active_db_url, clean_slug, campaign_id, kind=kind)
        media_type = (
            "application/pdf"
            if kind == "pdf"
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        return FileResponse(path=file_path, media_type=media_type, filename=file_path.name)

    @fastapi_app.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/pdf", tags=["AI Strategist"])
    def workspace_campaign_pdf(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        return _download_campaign_file(slug, campaign_id, "pdf", authorization)

    @fastapi_app.get("/api/v1/workspace/{slug}/campaigns/{campaign_id}/excel", tags=["AI Strategist"])
    def workspace_campaign_excel(
        slug: str,
        campaign_id: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        return _download_campaign_file(slug, campaign_id, "excel", authorization)

    @fastapi_app.get("/api/v1/workspace/{slug}/email-schedules", tags=["Emails"])
    def workspace_email_schedules_list(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return list_email_schedules(active_db_url, clean_slug, settings=settings)

    @fastapi_app.post("/api/v1/workspace/{slug}/email-schedules", status_code=201, tags=["Emails"])
    def workspace_email_schedules_create(
        slug: str,
        req: EmailScheduleCreate,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return create_email_schedule(active_db_url, clean_slug, req)

    @fastapi_app.delete("/api/v1/workspace/{slug}/email-schedules/{schedule_id}", tags=["Emails"])
    def workspace_email_schedules_delete(
        slug: str,
        schedule_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        return delete_email_schedule(active_db_url, clean_slug, schedule_id)

    @fastapi_app.post("/api/v1/workspace/{slug}/email-schedules/send-now", tags=["Emails"])
    def workspace_email_send_now(
        slug: str,
        req: EmailSendNowRequest | None = None,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        body = req or EmailSendNowRequest()
        return send_tenant_campaign_email(
            active_db_url,
            clean_slug,
            recipient_email=body.recipient_email,
            campaign_id=body.campaign_id,
            settings=settings,
            exports_root=exports_dir_override,
        )

    @fastapi_app.get("/api/v1/workspace/{slug}/email-schedules/eml/{filename}", tags=["Emails"])
    def workspace_email_preview_eml(
        slug: str,
        filename: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        clean_slug, _payload, _user_out = _authorize_workspace(slug, authorization)
        eml_path = get_email_eml_path(
            active_db_url,
            clean_slug,
            filename,
            exports_root=exports_dir_override,
        )
        return FileResponse(path=eml_path, media_type="message/rfc822", filename=eml_path.name)

    return fastapi_app


app = create_app()
