"""Gestion asynchrone des tâches de collecte sportive en arrière-plan.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/routers/market.py` quand `async=true` est passé à
  `POST /scrape` ou lors de la lecture de `/scrape/jobs`, et `app/main.py` au
  démarrage (`recover_interrupted_jobs`).
- Table SQL lue / écrite : `scrape_jobs`.
- En cas de job bloqué à `running`, quoi vérifier ? Les logs serveur ou l'âge de
  `started_at_utc` (en prod, les jobs de plus de 15 min sont fermés automatiquement).
"""

from __future__ import annotations

import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.collector.base import BasePlatformScraper
from app.collector.registry import get_scraper_for_tenant
from app.db.database import get_connection
from app.services.collector_service import CollectorError, run_tenant_scrape

logger = logging.getLogger(__name__)
_SCRAPE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="koraiq-scrape")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def recover_interrupted_jobs(db_target: str | Path, stale_minutes: int | None = None) -> int:
    """Passe en failed les jobs bloqués en running/pending (optionnellement uniquement si plus vieux que stale_minutes)."""
    now_dt = datetime.now(timezone.utc)
    now_utc = now_dt.isoformat()
    with get_connection(db_target) as conn:
        if stale_minutes is None:
            cur = conn.execute(
                """
                UPDATE scrape_jobs
                SET status = 'failed',
                    error_detail = COALESCE(error_detail, 'Serveur redémarré pendant l''exécution.'),
                    finished_at_utc = COALESCE(finished_at_utc, ?)
                WHERE status IN ('running', 'pending')
                """,
                (now_utc,),
            )
        else:
            cutoff_iso = (now_dt - timedelta(minutes=stale_minutes)).isoformat()
            cur = conn.execute(
                """
                UPDATE scrape_jobs
                SET status = 'failed',
                    error_detail = COALESCE(error_detail, 'Serveur redémarré pendant l''exécution.'),
                    finished_at_utc = COALESCE(finished_at_utc, ?)
                WHERE status IN ('running', 'pending')
                  AND started_at_utc <= ?
                """,
                (now_utc, cutoff_iso),
            )
        conn.commit()
        return max(0, cur.rowcount or 0)


def _serialize_job(row: Any, tenant_slug: str) -> dict[str, Any]:
    return {
        "job_id": row["id"],
        "tenant_slug": tenant_slug,
        "mode": row["mode"],
        "status": row["status"],
        "collected_counts": json.loads(row["collected_counts_json"] or "{}"),
        "stored_counts": json.loads(row["stored_counts_json"] or "{}"),
        "errors": json.loads(row["errors_json"] or "[]"),
        "error_detail": row["error_detail"],
        "started_at_utc": row["started_at_utc"],
        "finished_at_utc": row["finished_at_utc"],
    }


def _execute_scrape_job(
    db_target: str | Path,
    job_id: str,
    tenant_slug: str,
    mode: str,
    scraper: BasePlatformScraper | None,
) -> None:
    try:
        result = run_tenant_scrape(db_target, tenant_slug, scraper=scraper, mode=mode)
        with get_connection(db_target) as conn:
            conn.execute(
                """
                UPDATE scrape_jobs
                SET status = 'done',
                    collected_counts_json = ?,
                    stored_counts_json = ?,
                    errors_json = ?,
                    finished_at_utc = ?
                WHERE id = ?
                """,
                (
                    json.dumps(result.get("collected_counts", {}), ensure_ascii=False),
                    json.dumps(result.get("stored_counts", {}), ensure_ascii=False),
                    json.dumps(result.get("errors", []), ensure_ascii=False),
                    _utc_now_iso(),
                    job_id,
                ),
            )
            conn.commit()
    except Exception as exc:
        logger.exception("Echec job de collecte %s pour %s", job_id, tenant_slug)
        with get_connection(db_target) as conn:
            conn.execute(
                """
                UPDATE scrape_jobs
                SET status = 'failed',
                    error_detail = ?,
                    finished_at_utc = ?
                WHERE id = ?
                """,
                (str(exc), _utc_now_iso(), job_id),
            )
            conn.commit()


def submit_scrape_job(
    db_target: str | Path,
    tenant_slug: str,
    mode: str = "full",
    scraper: BasePlatformScraper | None = None,
) -> dict[str, Any]:
    """Enregistre un job en base et lance la collecte sans bloquer la requête HTTP."""
    clean_mode = (mode or "full").strip().lower()
    if clean_mode not in {"fast", "full", "all"}:
        raise CollectorError("Mode de collecte invalide (attendu : fast, full ou all).", status_code=400)

    clean_slug = tenant_slug.strip().lower()
    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
            (clean_slug,),
        ).fetchone()
        if tenant is None:
            raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)

        try:
            active_scraper = scraper or get_scraper_for_tenant(tenant["slug"], tenant["scraper_adapter"])
        except NotImplementedError as exc:
            raise CollectorError(str(exc), status_code=501) from exc

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        started_at = _utc_now_iso()
        conn.execute(
            """
            INSERT INTO scrape_jobs (id, tenant_id, mode, status, started_at_utc)
            VALUES (?, ?, ?, 'running', ?)
            """,
            (job_id, tenant["id"], clean_mode, started_at),
        )
        conn.commit()

    _SCRAPE_EXECUTOR.submit(_execute_scrape_job, db_target, job_id, clean_slug, clean_mode, active_scraper)
    return {
        "job_id": job_id,
        "tenant_slug": clean_slug,
        "mode": clean_mode,
        "status": "running",
        "started_at_utc": started_at,
    }


def get_scrape_job(db_target: str | Path, tenant_slug: str, job_id: str) -> dict[str, Any]:
    """Retourne l'état d'un job de collecte cloisonné par marque."""
    clean_slug = tenant_slug.strip().lower()
    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT id, slug FROM tenants WHERE slug = ? AND is_active = 1",
            (clean_slug,),
        ).fetchone()
        if tenant is None:
            raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)

        row = conn.execute(
            "SELECT * FROM scrape_jobs WHERE id = ? AND tenant_id = ?",
            (job_id, tenant["id"]),
        ).fetchone()
        if row is None:
            raise CollectorError(f"Job de collecte introuvable : {job_id}", status_code=404)

    return _serialize_job(row, tenant["slug"])


def list_scrape_jobs(db_target: str | Path, tenant_slug: str, limit: int = 10) -> list[dict[str, Any]]:
    """Liste les derniers jobs de collecte d'une marque."""
    clean_slug = tenant_slug.strip().lower()
    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT id, slug FROM tenants WHERE slug = ? AND is_active = 1",
            (clean_slug,),
        ).fetchone()
        if tenant is None:
            raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)

        rows = conn.execute(
            "SELECT * FROM scrape_jobs WHERE tenant_id = ? ORDER BY started_at_utc DESC LIMIT ?",
            (tenant["id"], max(1, min(limit, 50))),
        ).fetchall()

    return [_serialize_job(r, tenant["slug"]) for r in rows]
