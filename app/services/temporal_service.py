"""Service du démonstrateur temporel 2–3 semaines (fenêtre 21 jours → horizon 21 jours).

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? Les routes `/churn/temporal/*` dans `app/routers/churn.py`.
- Rôle : preuve d'architecture prête pour de vrais logs horodatés (`player_events`),
  en générant des séquences datées de démonstration et en stockant le modèle dans
  `model_registry`.
- En cas d'erreur, vérifier qu'un dataset CSV joueur existe pour la marque cible.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db.database import get_connection
from app.ml.temporal_engine import (
    generate_synthetic_player_events,
    train_and_score_temporal_churn,
)
from app.services.churn_service import DEFAULT_MODELS_DIR, resolve_tenant_dataset_path
from app.services.collector_service import CollectorError


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_tenant(conn, tenant_slug: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
        (tenant_slug.strip().lower(),),
    ).fetchone()
    if row is None:
        raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)
    return dict(row)


def train_tenant_temporal_churn(
    db_target: str | Path,
    tenant_slug: str,
    n_players: int = 350,
    n_days: int = 105,
    dataset_path: Path | None = None,
    models_dir: Path | None = None,
) -> dict[str, Any]:
    """Génère les séquences datées démo, entraîne la fenêtre 21j->21j et persiste en base."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        tid = tenant["id"]
        slug = tenant["slug"]

    src_csv = dataset_path or resolve_tenant_dataset_path(slug)
    dst_models = models_dir or DEFAULT_MODELS_DIR

    try:
        events, player_meta = generate_synthetic_player_events(
            dataset_path=src_csv,
            tenant_id=tid,
            n_players=n_players,
            n_days=n_days,
        )
        result = train_and_score_temporal_churn(
            events=events,
            player_meta=player_meta,
            models_dir=dst_models,
            tenant_slug=slug,
        )
    except FileNotFoundError as exc:
        raise CollectorError(str(exc), status_code=404) from exc
    except ValueError as exc:
        raise CollectorError(str(exc), status_code=400) from exc

    trained_at = _utc_now_iso()
    model_id = f"mdl_tmp_{uuid.uuid4().hex[:10]}"

    with get_connection(db_target) as conn:
        conn.execute("DELETE FROM player_events WHERE tenant_id = ?", (tid,))
        rows = [
            (
                ev["id"],
                tid,
                ev["player_ref"],
                ev["event_type"],
                ev["vertical"],
                ev["amount_usd"],
                ev["payment_method"],
                ev["event_status"],
                ev["metadata_json"],
                ev["event_at_utc"],
            )
            for ev in events
        ]
        conn.executemany(
            """
            INSERT INTO player_events (
                id, tenant_id, player_ref, event_type, vertical, amount_usd,
                payment_method, event_status, metadata_json, event_at_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.execute(
            """
            INSERT INTO model_registry (
                id, tenant_id, model_family, version, window_days, horizon_days,
                metrics_json, artifact_path, is_production, trained_at_utc
            )
            VALUES (?, ?, ?, ?, 21, 21, ?, ?, 0, ?)
            """,
            (
                model_id,
                tid,
                result["model_family"],
                result["version"],
                json.dumps(result["metrics"], ensure_ascii=False),
                result["artifact_path"],
                trained_at,
            ),
        )
        conn.commit()

    return {
        "tenant_slug": slug,
        "model_id": model_id,
        "version": result["version"],
        "model_family": result["model_family"],
        "window_days": 21,
        "horizon_days": 21,
        "events_inserted": len(events),
        "metrics": result["metrics"],
        "alerts_sample": result["alerts"][:10],
        "trained_at_utc": trained_at,
    }


def get_tenant_temporal_summary(db_target: str | Path, tenant_slug: str) -> dict[str, Any]:
    """Retourne le dernier modèle temporel 21j->21j et les alertes d'évolution récente."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        tid = tenant["id"]

        events_count = int(
            conn.execute("SELECT COUNT(*) AS cnt FROM player_events WHERE tenant_id = ?", (tid,)).fetchone()["cnt"]
        )
        row = conn.execute(
            """
            SELECT * FROM model_registry
            WHERE tenant_id = ? AND model_family = 'temporal_churn_21d'
            ORDER BY trained_at_utc DESC
            LIMIT 1
            """,
            (tid,),
        ).fetchone()

    if row is None:
        return {
            "tenant_slug": tenant["slug"],
            "has_temporal_model": False,
            "events_count": events_count,
            "model_info": None,
            "alerts": [],
        }

    metrics = json.loads(row["metrics_json"] or "{}")
    return {
        "tenant_slug": tenant["slug"],
        "has_temporal_model": True,
        "events_count": events_count,
        "model_info": {
            "model_id": row["id"],
            "model_family": row["model_family"],
            "version": row["version"],
            "window_days": row["window_days"],
            "horizon_days": row["horizon_days"],
            "trained_at_utc": row["trained_at_utc"],
            "metrics": {k: v for k, v in metrics.items() if k != "top_alerts"},
        },
        "alerts": metrics.get("top_alerts", []),
    }
