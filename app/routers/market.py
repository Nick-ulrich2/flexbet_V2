"""Routes du flux sportif légal (The Odds API : matchs, scores en direct et cotes).

CONTEXTE DANS LE PROJET :
- Qui appelle ces routes ?
  - `POST /scrape` : boutons « Tout synchroniser » et « Actualiser le direct » sur `/matches`
    et le bouton « Vérifier le direct » dans le formulaire de `/campaigns`.
  - `GET /scrape/jobs` et `/scrape/jobs/{job_id}` : suivi d'une synchro lancée en arrière-plan.
  - `GET /market` : remplit le tableau des matchs sur `/matches` et la liste de choix sur `/campaigns`.
  - `GET /market/sports` : remplit le menu déroulant des compétitions disponibles sur `/matches`.
- D'où viennent les données ? De l'API officielle The Odds API via
  `app/services/collector_service.py`, puis sauvegardées dans `matches` et `odds_snapshots`.
- En cas de bug (0 match ou erreur quota), quoi vérifier en premier ? Que `ODDS_API_KEY`
  est valide dans `.env` et qu'il reste des crédits API sur ton compte The Odds API.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Header, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.routers.deps import AUTH_COOKIE_NAME, AppRuntime
from app.services.collector_service import (
    get_tenant_active_sports_catalog,
    get_tenant_market_snapshot,
    run_tenant_scrape,
)
from app.services.job_service import (
    get_scrape_job,
    list_scrape_jobs,
    submit_scrape_job,
)


def build_market_router(app_runtime: AppRuntime) -> APIRouter:
    """Crée les endpoints de synchronisation et de lecture des matchs/cotes."""
    router = APIRouter(tags=["Sports Feed"])

    @router.post("/api/v1/workspace/{slug}/scrape")
    async def workspace_scrape(
        slug: str,
        mode: str = Query(default="full"),
        sport_key: str | None = Query(default=None),
        async_run: bool = Query(default=False, alias="async"),
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> JSONResponse:
        """Récupère les matchs depuis The Odds API (immédiatement ou en tâche de fond si `async=true`)."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)

        # Mode asynchrone : on répond tout de suite (202) et la collecte tourne en arrière-plan.
        if async_run:
            background_job = await run_in_threadpool(
                submit_scrape_job,
                app_runtime.active_db_url,
                platform_slug,
                mode,
                app_runtime.scraper_override,
            )
            return JSONResponse(background_job, status_code=202)

        # Mode direct : on attend la fin de la collecte et on renvoie les chiffres tout de suite.
        sync_result = await run_in_threadpool(
            run_tenant_scrape,
            app_runtime.active_db_url,
            platform_slug,
            app_runtime.scraper_override,
            mode,
            sport_key,
        )
        return JSONResponse(sync_result, status_code=200)

    @router.get("/api/v1/workspace/{slug}/scrape/jobs")
    def workspace_scrape_jobs(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie l'historique des synchronisations lancées en arrière-plan."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        jobs_list = list_scrape_jobs(app_runtime.active_db_url, platform_slug)
        return {"tenant_slug": platform_slug, "jobs": jobs_list}

    @router.get("/api/v1/workspace/{slug}/scrape/jobs/{job_id}")
    def workspace_scrape_job_detail(
        slug: str,
        job_id: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie le statut exact (`pending`, `running`, `done`, `failed`) d'une tâche."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return get_scrape_job(app_runtime.active_db_url, platform_slug, job_id)

    @router.get("/api/v1/workspace/{slug}/market")
    def workspace_market(
        slug: str,
        limit: int = Query(default=100, ge=1, le=2000),
        offset: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie les matchs enregistrés en base avec leurs dernières cotes 1 / X / 2 et scores."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return get_tenant_market_snapshot(
            app_runtime.active_db_url,
            platform_slug,
            limit=limit,
            offset=offset,
        )

    @router.get("/api/v1/workspace/{slug}/market/sports")
    async def workspace_market_sports(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie la liste des compétitions actives (mise en cache 20 min pour économiser les crédits)."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return await run_in_threadpool(
            get_tenant_active_sports_catalog,
            app_runtime.active_db_url,
            platform_slug,
            app_runtime.scraper_override,
        )

    return router
