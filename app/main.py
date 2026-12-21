"""Point d'entrée FastAPI de KoraIQ.

Ce fichier reste volontairement court : il assemble la configuration, les
middlewares, le cycle de vie de la base et les 6 routeurs métiers (`app/routers/`).
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings, normalize_database_url
from app.db.database import init_database
from app.routers.auth import build_auth_router
from app.routers.campaigns import build_campaigns_router
from app.routers.churn import build_churn_router
from app.routers.deps import AppRuntime
from app.routers.emails import build_emails_router
from app.routers.market import build_market_router
from app.routers.tenants import build_tenants_router
from app.services.auth_service import AuthError, seed_default_users
from app.services.collector_service import CollectorError
from app.services.email_service import run_due_email_schedules
from app.services.job_service import recover_interrupted_jobs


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
    """Construit et configure l'application FastAPI (prête pour SQLite local ou PostgreSQL prod)."""
    settings = settings_override or get_settings()
    settings.validate_production_security()
    active_db_url = normalize_database_url(database_url or settings.database_url)
    logger = logging.getLogger(__name__)
    should_run_scheduler = enable_scheduler and settings.enable_scheduler

    async def _email_scheduler_loop() -> None:
        """Vérifie toutes les 15 minutes les rapports e-mail arrivés à échéance."""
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
        recover_interrupted_jobs(db_target, stale_minutes=15 if settings.app_env == "production" else None)
        scheduler_task = asyncio.create_task(_email_scheduler_loop()) if should_run_scheduler else None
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

    runtime = AppRuntime(
        active_db_url=active_db_url,
        settings=settings,
        scraper_override=scraper_override,
        dataset_path_override=dataset_path_override,
        models_dir_override=models_dir_override,
        strategy_generator_override=strategy_generator_override,
        exports_dir_override=exports_dir_override,
    )

    for build_router in (
        build_tenants_router,
        build_auth_router,
        build_market_router,
        build_churn_router,
        build_campaigns_router,
        build_emails_router,
    ):
        fastapi_app.include_router(build_router(runtime))

    return fastapi_app


app = create_app()
