"""Routes Machine Learning : import CSV joueurs, prédiction churn et modèle temporel 21 jours."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.routers.deps import AppRuntime
from app.services.churn_service import (
    export_churn_targets_csv,
    get_churn_summary,
    import_tenant_players_csv,
    list_churn_targets,
    train_tenant_churn,
)
from app.services.collector_service import CollectorError
from app.services.temporal_service import (
    get_tenant_temporal_summary,
    train_tenant_temporal_churn,
)


def build_churn_router(rt: AppRuntime) -> APIRouter:
    """Crée les endpoints d'entraînement ML, de synthèse et d'export des joueurs."""
    router = APIRouter()

    @router.post("/api/v1/workspace/{slug}/players/import", tags=["ML Engine"])
    async def workspace_players_import(
        slug: str,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Importe un fichier CSV joueurs (brut ou encapsulé en JSON) limité à 10 Mo."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        content_len_hdr = request.headers.get("content-length")
        if content_len_hdr and content_len_hdr.isdigit() and int(content_len_hdr) > rt.max_csv_upload_bytes:
            raise CollectorError("Fichier CSV trop volumineux (limite 10 Mo).", status_code=413)
        raw_bytes = await request.body()
        if len(raw_bytes) > rt.max_csv_upload_bytes:
            raise CollectorError("Fichier CSV trop volumineux (limite 10 Mo).", status_code=413)
        content_type = (request.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            try:
                body_json = json.loads(raw_bytes.decode("utf-8"))
                raw_bytes = str(body_json.get("csv_content", "")).encode("utf-8")
            except (ValueError, UnicodeDecodeError) as exc:
                raise CollectorError("Payload JSON invalide pour l'import CSV.", status_code=400) from exc
        return await run_in_threadpool(import_tenant_players_csv, rt.active_db_url, clean_slug, raw_bytes)

    @router.post("/api/v1/workspace/{slug}/churn/train", tags=["ML Engine"])
    def workspace_churn_train(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Lance la segmentation K-Means + le tournoi des 3 modèles churn et met à jour les scores."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return train_tenant_churn(
            rt.active_db_url,
            clean_slug,
            dataset_path=rt.dataset_path_override,
            models_dir=rt.models_dir_override,
        )

    @router.get("/api/v1/workspace/{slug}/churn/summary", tags=["ML Engine"])
    def workspace_churn_summary(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Renvoie les chiffres clés du modèle actif et la répartition par profil joueur."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return get_churn_summary(rt.active_db_url, clean_slug)

    @router.get("/api/v1/workspace/{slug}/churn/targets", tags=["ML Engine"])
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
        """Liste les joueurs filtrés ainsi que les 4 compteurs d'onglets en une seule requête."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return list_churn_targets(
            rt.active_db_url,
            clean_slug,
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
            search=search,
            limit=limit,
            offset=offset,
        )

    @router.get("/api/v1/workspace/{slug}/churn/targets/export", tags=["ML Engine"])
    def workspace_churn_targets_export(
        slug: str,
        exclude_rg: bool = Query(default=True),
        only_rg: bool = Query(default=False),
        risk_level: str | None = Query(default=None),
        persona: str | None = Query(default=None),
        search: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ) -> Response:
        """Exporte en CSV la liste exactement filtrée à l'écran (sécurisée contre les formules Excel)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        csv_bytes, filename = export_churn_targets_csv(
            rt.active_db_url,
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

    @router.post("/api/v1/workspace/{slug}/churn/temporal/train", tags=["ML Temporal 21d"])
    def workspace_temporal_churn_train(
        slug: str,
        n_players: int = Query(default=350, ge=80, le=1000),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Entraîne le démonstrateur temporel 21 jours (sans fuite de joueurs)."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return train_tenant_temporal_churn(
            rt.active_db_url,
            clean_slug,
            n_players=n_players,
            dataset_path=rt.dataset_path_override,
            models_dir=rt.models_dir_override,
        )

    @router.get("/api/v1/workspace/{slug}/churn/temporal/summary", tags=["ML Temporal 21d"])
    def workspace_temporal_churn_summary(
        slug: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Renvoie les métriques et alertes du dernier modèle temporel 21 jours."""
        clean_slug, _payload, _user_out = rt.authorize_workspace(slug, authorization)
        return get_tenant_temporal_summary(rt.active_db_url, clean_slug)

    return router
