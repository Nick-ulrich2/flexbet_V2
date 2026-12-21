"""Routes du flux sportif légal (The Odds API : matchs, scores, cotes et tâches de synchro)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.routers.deps import AppRuntime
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


def build_market_router(rt: AppRuntime) -> APIRouter:
    """Crée les endpoints de synchronisation et de lecture des matchs/cotes."""
    router = APIRouter(tags=["Sports Feed"])

    @router.post("/api/v1/workspace/{slug}/scrape")
    async def workspace_scrape(
        slug: str,
        mode: str = Query(default="full"),
        sport_key: str | None = Query(default=None),
        async_run: bool = Query(default=False, alias="async"),
        authorization: str | None = Header(default=None),
    ) -> JSONResponse:
        """Déclenche une collecte légale des matchs (en direct ou en arrière-plan si `async=true`)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        if async_run:
            job = await run_in_threadpool(submit_scrape_job, rt.active_db_url, clean_slug, mode, rt.scraper_override)
            return JSONResponse(job, status_code=202)
        result = await run_in_threadpool(
            run_tenant_scrape,
            rt.active_db_url,
            clean_slug,
            rt.scraper_override,
            mode,
            sport_key,
        )
        return JSONResponse(result, status_code=200)

    @router.get("/api/v1/workspace/{slug}/scrape/jobs")
    def workspace_scrape_jobs(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Liste les tâches de synchronisation lancées en arrière-plan."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return {"tenant_slug": clean_slug, "jobs": list_scrape_jobs(rt.active_db_url, clean_slug)}

    @router.get("/api/v1/workspace/{slug}/scrape/jobs/{job_id}")
    def workspace_scrape_job_detail(
        slug: str,
        job_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Retourne l'avancement d'une tâche de synchronisation précise."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return get_scrape_job(rt.active_db_url, clean_slug, job_id)

    @router.get("/api/v1/workspace/{slug}/market")
    def workspace_market(
        slug: str,
        limit: int = Query(default=100, ge=1, le=2000),
        offset: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Renvoie les matchs enregistrés avec leurs dernières cotes 1 / X / 2 et scores."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return get_tenant_market_snapshot(rt.active_db_url, clean_slug, limit=limit, offset=offset)

    @router.get("/api/v1/workspace/{slug}/market/sports")
    async def workspace_market_sports(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Renvoie le catalogue des compétitions actives (mis en cache 20 min pour rester rapide)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return await run_in_threadpool(
            get_tenant_active_sports_catalog,
            rt.active_db_url,
            clean_slug,
            rt.scraper_override,
        )

    return router
