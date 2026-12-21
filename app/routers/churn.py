"""Routes Machine Learning : import CSV, calcul du risque de départ (churn) et modèle 21 jours.

CONTEXTE DANS LE PROJET :
- Qui appelle ces routes ? Presque toute la page `/dashboard` :
  - `POST /players/import` : bouton « Importer joueurs (.csv) ».
  - `POST /churn/train` : bouton « Recalculer les risques ».
  - `GET /churn/summary` : les 4 cartes de chiffres clés en haut de la page.
  - `GET /churn/targets` : le tableau interactif des joueurs et ses 4 compteurs d'onglets.
  - `GET /churn/targets/export` : bouton « Télécharger CSV ».
  - `/churn/temporal/*` : démonstrateur backend temporel à horizon 21 jours (prêt pour les logs réels).
- Où se trouve la logique métier ? Dans `app/services/churn_service.py` (qui appelle ensuite
  `app/ml/churn_engine.py`) et `app/services/temporal_service.py`.
- En cas de bug 400 ou 413 à l'import, quoi vérifier ? Taille du fichier (max 10 Mo) et
  présence des colonnes obligatoires dans le CSV (`app/ml/preprocessing.py`).
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Cookie, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.routers.deps import AUTH_COOKIE_NAME, AppRuntime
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


def build_churn_router(app_runtime: AppRuntime) -> APIRouter:
    """Crée les endpoints d'import CSV, d'entraînement ML et d'export des listes joueurs."""
    router = APIRouter()

    @router.post("/api/v1/workspace/{slug}/players/import", tags=["ML Engine"])
    async def workspace_players_import(
        slug: str,
        request: Request,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Reçoit un fichier CSV joueurs (brut ou dans un JSON) et vérifie qu'il ne dépasse pas 10 Mo."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)

        # Premier contrôle rapide sur la taille annoncée avant même de lire le fichier en mémoire.
        declared_size_header = request.headers.get("content-length")
        if declared_size_header and declared_size_header.isdigit():
            if int(declared_size_header) > app_runtime.max_csv_upload_bytes:
                raise CollectorError("Fichier CSV trop volumineux (limite 10 Mo).", status_code=413)

        uploaded_csv_bytes = await request.body()
        if len(uploaded_csv_bytes) > app_runtime.max_csv_upload_bytes:
            raise CollectorError("Fichier CSV trop volumineux (limite 10 Mo).", status_code=413)

        # Le frontend peut envoyer soit du CSV pur, soit {"csv_content": "..."} en JSON.
        content_type_header = (request.headers.get("content-type") or "").lower()
        if "application/json" in content_type_header:
            try:
                parsed_json_body = json.loads(uploaded_csv_bytes.decode("utf-8"))
                csv_text = str(parsed_json_body.get("csv_content", ""))
                uploaded_csv_bytes = csv_text.encode("utf-8")
            except (ValueError, UnicodeDecodeError) as parse_error:
                raise CollectorError(
                    "Payload JSON invalide pour l'import CSV.",
                    status_code=400,
                ) from parse_error

        return await run_in_threadpool(
            import_tenant_players_csv,
            app_runtime.active_db_url,
            platform_slug,
            uploaded_csv_bytes,
        )

    @router.post("/api/v1/workspace/{slug}/churn/train", tags=["ML Engine"])
    def workspace_churn_train(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Relance la segmentation en 4 groupes + le tournoi des 3 modèles churn pour la plateforme."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return train_tenant_churn(
            app_runtime.active_db_url,
            platform_slug,
            dataset_path=app_runtime.dataset_path_override,
            models_dir=app_runtime.models_dir_override,
        )

    @router.get("/api/v1/workspace/{slug}/churn/summary", tags=["ML Engine"])
    def workspace_churn_summary(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie les totaux globaux et la répartition par profil pour les cartes de `/dashboard`."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return get_churn_summary(app_runtime.active_db_url, platform_slug)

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
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie la page de joueurs filtrée ainsi que les 4 compteurs d'onglets mis à jour."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return list_churn_targets(
            app_runtime.active_db_url,
            platform_slug,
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
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> Response:
        """Exporte en fichier CSV exactement la liste filtrée affichée sur `/dashboard`."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        exported_csv_bytes, export_filename = export_churn_targets_csv(
            app_runtime.active_db_url,
            platform_slug,
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
            search=search,
        )
        return Response(
            content=exported_csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{export_filename}"'},
        )

    @router.post("/api/v1/workspace/{slug}/churn/temporal/train", tags=["ML Temporal 21d"])
    def workspace_temporal_churn_train(
        slug: str,
        n_players: int = Query(default=350, ge=80, le=1000),
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Entraîne le modèle temporel de démonstration (fenêtre 21j → horizon 21j sans fuite)."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return train_tenant_temporal_churn(
            app_runtime.active_db_url,
            platform_slug,
            n_players=n_players,
            dataset_path=app_runtime.dataset_path_override,
            models_dir=app_runtime.models_dir_override,
        )

    @router.get("/api/v1/workspace/{slug}/churn/temporal/summary", tags=["ML Temporal 21d"])
    def workspace_temporal_churn_summary(
        slug: str,
        authorization: str | None = Header(default=None),
        cookie_token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    ) -> dict[str, Any]:
        """Renvoie les résultats du dernier entraînement temporel 21 jours."""
        platform_slug, _token_data, _connected_user = app_runtime.authorize_workspace(slug, authorization, cookie_token)
        return get_tenant_temporal_summary(app_runtime.active_db_url, platform_slug)

    return router
