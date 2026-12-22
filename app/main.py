"""Point d'entrée principal de l'API backend KoraIQ (FastAPI).

CONTEXTE DANS LE PROJET :
- Qui lance ce fichier ? Uvicorn quand tu démarres le serveur
  (`uvicorn app.main:app --reload`) ou via `start_demo.ps1`.
- Son rôle : c'est le « tableau électrique » central du backend. Il ne contient
  pas la logique métier lui-même : il lit la configuration (`.env`), initialise
  la base de données, active la sécurité CORS, puis branche les 6 routeurs
  métiers rangés dans `app/routers/`.
- En cas de bug au démarrage, quoi vérifier en premier ?
  1. Que `SECRET_KEY` fait au moins 32 caractères si `APP_ENV=production`.
  2. Que `DATABASE_URL` pointe vers une base accessible.
  3. Que les origines frontend (ex : `http://localhost:3000`) sont dans `CORS_ORIGINS`.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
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
    """Construit et configure l'application FastAPI.

    Les paramètres `*_override` servent uniquement aux tests automatisés pour
    travailler sur une base temporaire sans toucher à tes vraies données locales.
    """
    active_settings = settings_override or get_settings()
    active_settings.validate_production_security()
    active_db_url = normalize_database_url(database_url or active_settings.database_url)
    logger = logging.getLogger(__name__)
    should_run_scheduler = enable_scheduler and active_settings.enable_scheduler

    async def _email_scheduler_loop() -> None:
        """Boucle silencieuse qui vérifie toutes les 15 minutes s'il y a des e-mails à envoyer."""
        # On attend 15 secondes après le démarrage pour laisser le serveur finir de s'ouvrir.
        await asyncio.sleep(15)
        while True:
            try:
                await run_in_threadpool(
                    run_due_email_schedules,
                    active_db_url,
                    active_settings,
                    exports_dir_override,
                )
            except Exception:
                logger.exception("Erreur lors de l'exécution périodique des envois e-mail")
            # 900 secondes = 15 minutes entre deux vérifications.
            await asyncio.sleep(900)

    @asynccontextmanager
    async def lifespan(_fastapi_instance: FastAPI):
        """Actions lancées automatiquement une seule fois au démarrage puis à l'arrêt du serveur."""
        # 1. Créer les tables et index SQL manquants (sans effacer les données existantes).
        initialized_db_url = init_database(active_db_url)

        # 2. En mode développement local, créer les comptes de test s'ils n'existent pas encore.
        if active_settings.app_env != "production":
            seed_default_users(initialized_db_url)

        # 3. Nettoyer les tâches de synchro matchs restées bloquées après un crash ou arrêt brutal.
        # En production multi-workers, on ne ferme que les tâches bloquées depuis plus de 15 minutes.
        stale_limit_minutes = 15 if active_settings.app_env == "production" else None
        recover_interrupted_jobs(initialized_db_url, stale_minutes=stale_limit_minutes)

        # 4. Démarrer l'envoi automatique des e-mails planifiés (désactivé dans les tests).
        scheduler_task = None
        if should_run_scheduler:
            scheduler_task = asyncio.create_task(_email_scheduler_loop())

        try:
            # L'API tourne ici et répond aux requêtes du frontend.
            yield
        finally:
            # À l'arrêt du serveur, on stoppe proprement la boucle e-mail.
            if scheduler_task is not None:
                scheduler_task.cancel()
                with suppress(asyncio.CancelledError):
                    await scheduler_task

    fastapi_instance = FastAPI(
        title=active_settings.app_name,
        version="2.0.0",
        debug=(active_settings.app_env == "development"),
        lifespan=lifespan,
    )

    # Autorise le frontend Next.js (ex : port 3000) à appeler cette API avec cookies HttpOnly.
    fastapi_instance.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Compresse les grosses réponses JSON (ex : 700 matchs) pour accélérer l'affichage.
    fastapi_instance.add_middleware(GZipMiddleware, minimum_size=1024)

    # En-têtes HTTP de sécurité + identifiant unique `X-Request-ID` et chronométrage des requêtes.
    @fastapi_instance.middleware("http")
    async def _security_headers_middleware(http_request: Request, call_next):
        request_id = http_request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start_time = time.perf_counter()
        response = await call_next(http_request)
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 1)
        response.headers.setdefault("X-Request-ID", request_id)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if active_settings.app_env == "production":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        logger.info(
            "%s %s -> %s (%.1fms) [req=%s]",
            http_request.method,
            http_request.url.path,
            response.status_code,
            duration_ms,
            request_id,
        )
        return response

    # Transforme nos erreurs métier (connexion refusée, API sportive KO) en réponses JSON propres.
    @fastapi_instance.exception_handler(AuthError)
    async def _auth_error_handler(_http_request: Request, auth_error: AuthError) -> JSONResponse:
        return JSONResponse({"detail": auth_error.detail}, status_code=auth_error.status_code)

    @fastapi_instance.exception_handler(CollectorError)
    async def _collector_error_handler(_http_request: Request, collector_error: CollectorError) -> JSONResponse:
        return JSONResponse({"detail": collector_error.detail}, status_code=collector_error.status_code)

    # Ce petit objet regroupe les réglages partagés entre tous les routeurs ci-dessous.
    app_runtime = AppRuntime(
        active_db_url=active_db_url,
        settings=active_settings,
        scraper_override=scraper_override,
        dataset_path_override=dataset_path_override,
        models_dir_override=models_dir_override,
        strategy_generator_override=strategy_generator_override,
        exports_dir_override=exports_dir_override,
    )

    # Branchement des 6 routeurs métiers (chaque fichier gère une page ou un domaine précis).
    router_builders = (
        build_tenants_router,    # Santé serveur & création/liste des plateformes (/login, /platforms)
        build_auth_router,       # Connexion, profil, déconnexion (/login)
        build_market_router,     # Matchs, scores et cotes The Odds API (/matches)
        build_churn_router,      # Import CSV, ML anti-churn et listes joueurs (/dashboard)
        build_campaigns_router,  # Campagnes IA Gemini, SMS, PDF et Excel (/campaigns)
        build_emails_router,     # Planification et envoi d'e-mails (/emails)
    )
    for build_router in router_builders:
        fastapi_instance.include_router(build_router(app_runtime))

    return fastapi_instance


# Variable lue directement par Uvicorn (`uvicorn app.main:app`).
app = create_app()
