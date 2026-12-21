"""Service de persistance et requête des scores Churn & Personas cloisonné par marque.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/routers/churn.py` (toutes les actions de `/dashboard`)
  et `app/services/strategy_service.py` (pour récupérer les cibles exactes d'une campagne).
- Ce qu'il lit / écrit : fichiers CSV dans `data/uploads/` ou `data/seeds/`, modèles
  `.joblib` dans `models/`, et tables SQL `model_registry` + `player_churn_scores`.
- En cas d'erreur 404 ou 400, vérifier qu'un CSV valide a été importé et contient bien
  les colonnes attendues par `app/ml/preprocessing.py`.
"""

from __future__ import annotations

import csv
from io import BytesIO, StringIO
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.config import PROJECT_ROOT
from app.db.database import get_connection
from app.ml.churn_engine import (
    CHURN_FEATURES,
    DEDUP_SIGNATURE,
    prepare_usd_dataframe,
    train_and_score_tenant_churn,
)
from app.services.collector_service import CollectorError

SEEDS_DIR = PROJECT_ROOT / "data" / "seeds"
UPLOADS_DIR = PROJECT_ROOT / "data" / "uploads"
DEFAULT_DATASET_PATH = SEEDS_DIR / "primebet_players_clean.csv"
DEFAULT_MODELS_DIR = PROJECT_ROOT / "models"


def resolve_tenant_dataset_path(tenant_slug: str) -> Path:
    """Résout le dataset dédié à la marque sans jamais mélanger les joueurs d'une autre enseigne."""
    clean_slug = tenant_slug.strip().lower()
    upload_candidate = UPLOADS_DIR / f"{clean_slug}_players.csv"
    if upload_candidate.exists():
        return upload_candidate

    seed_candidate = SEEDS_DIR / f"{clean_slug}_players.csv"
    if seed_candidate.exists():
        return seed_candidate

    if clean_slug in {"plateforme-bet-1", "primebet"} and DEFAULT_DATASET_PATH.exists():
        return DEFAULT_DATASET_PATH

    raise CollectorError(
        f"Aucun dataset joueur configuré pour '{clean_slug}'. "
        f"Importez d'abord un CSV via POST /api/v1/workspace/{clean_slug}/players/import.",
        status_code=404,
    )


def import_tenant_players_csv(
    db_target: str | Path,
    tenant_slug: str,
    csv_bytes: bytes,
) -> dict[str, Any]:
    """Valide puis enregistre un fichier CSV joueurs propre à la marque active."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        slug = tenant["slug"]

    if not csv_bytes or not csv_bytes.strip():
        raise CollectorError("Fichier CSV vide.", status_code=400)

    try:
        raw_df = pd.read_csv(BytesIO(csv_bytes))
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError, ValueError) as exc:
        raise CollectorError(f"CSV illisible : {exc}", status_code=400) from exc

    if raw_df.empty:
        raise CollectorError("Le fichier CSV ne contient aucune ligne.", status_code=400)

    try:
        prepared = prepare_usd_dataframe(raw_df)
    except ValueError as exc:
        raise CollectorError(str(exc), status_code=400) from exc

    missing = [c for c in CHURN_FEATURES + ["user_id", "churn"] if c not in prepared.columns]
    if missing:
        raise CollectorError(f"Colonnes obligatoires manquantes : {missing}", status_code=400)

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    target_path = UPLOADS_DIR / f"{slug}_players.csv"
    target_path.write_bytes(csv_bytes)

    unique_cnt = int(len(prepared.drop_duplicates(subset=DEDUP_SIGNATURE)))
    return {
        "tenant_slug": slug,
        "rows_imported": int(len(prepared)),
        "unique_profiles": unique_cnt,
        "dataset_path": str(target_path),
    }


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_tenant(conn, tenant_slug: str) -> Any:
    tenant = conn.execute(
        "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
        (tenant_slug.strip().lower(),),
    ).fetchone()
    if tenant is None:
        raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)
    return tenant


def train_tenant_churn(
    db_target: str | Path,
    tenant_slug: str,
    dataset_path: Path | None = None,
    models_dir: Path | None = None,
) -> dict[str, Any]:
    """Entraîne le moteur V2 (USD) pour une marque et sauvegarde scores + modèle en base."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        tid = tenant["id"]
        slug = tenant["slug"]

    src_csv = dataset_path or resolve_tenant_dataset_path(slug)
    dst_models = models_dir or DEFAULT_MODELS_DIR

    try:
        result = train_and_score_tenant_churn(
            dataset_path=src_csv,
            models_dir=dst_models,
            tenant_slug=slug,
        )
    except FileNotFoundError as exc:
        raise CollectorError(str(exc), status_code=404) from exc
    except ValueError as exc:
        raise CollectorError(str(exc), status_code=400) from exc

    trained_at = _utc_now_iso()
    model_id = f"mdl_{uuid.uuid4().hex[:12]}"

    with get_connection(db_target) as conn:
        conn.execute("UPDATE model_registry SET is_production = 0 WHERE tenant_id = ?", (tid,))
        conn.execute(
            """
            INSERT INTO model_registry (
                id, tenant_id, model_family, version, window_days, horizon_days,
                metrics_json, artifact_path, is_production, trained_at_utc
            )
            VALUES (?, ?, ?, ?, 0, 21, ?, ?, 1, ?)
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

        # Remplace les scores de la marque proprement sans toucher aux autres marques
        conn.execute("DELETE FROM player_churn_scores WHERE tenant_id = ?", (tid,))
        seen_refs: set[str] = set()
        rows_to_insert = []
        for p in result["player_scores"]:
            ref = p["player_ref"]
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            rows_to_insert.append(
                (
                    p["id"],
                    tid,
                    ref,
                    p["persona"],
                    p["risk_level"],
                    p["churn_risk_pct"],
                    p["predicted_horizon"],
                    json.dumps(p["top_reasons"], ensure_ascii=False),
                    p["avg_bet_usd"],
                    p["total_stake_usd"],
                    p["days_since_last_activity"],
                    p["payment_failures"],
                    p["payment_method"],
                    p["responsible_gambling_flag"],
                    p["scored_at_utc"],
                )
            )
        conn.executemany(
            """
            INSERT INTO player_churn_scores (
                id, tenant_id, player_ref, persona, risk_level, churn_risk_pct,
                predicted_horizon, top_reasons_json, avg_bet_usd, total_stake_usd,
                days_since_last_activity, payment_failures, payment_method,
                responsible_gambling_flag, scored_at_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
        conn.commit()

    return {
        "tenant_slug": slug,
        "model_id": model_id,
        "version": result["version"],
        "model_family": result["model_family"],
        "scored_players_count": len(result["player_scores"]),
        "metrics": result["metrics"],
        "trained_at_utc": trained_at,
    }


def get_churn_summary(db_target: str | Path, tenant_slug: str) -> dict[str, Any]:
    """Retourne les métriques du modèle actif et la synthèse par persona/niveau de risque."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        tid = tenant["id"]

        model_row = conn.execute(
            """
            SELECT * FROM model_registry
            WHERE tenant_id = ? AND is_production = 1
            ORDER BY trained_at_utc DESC
            LIMIT 1
            """,
            (tid,),
        ).fetchone()

        if model_row is None:
            return {
                "tenant_slug": tenant["slug"],
                "has_model": False,
                "active_model": None,
                "totals": {"total_players": 0, "eligible_marketing": 0, "excluded_rg": 0},
                "by_persona": [],
                "by_risk_level": {},
            }

        totals_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_players,
                COALESCE(SUM(CASE WHEN responsible_gambling_flag = 0 THEN 1 ELSE 0 END), 0) AS eligible_marketing,
                COALESCE(SUM(CASE WHEN responsible_gambling_flag = 1 THEN 1 ELSE 0 END), 0) AS excluded_rg
            FROM player_churn_scores
            WHERE tenant_id = ?
            """,
            (tid,),
        ).fetchone()

        persona_rows = conn.execute(
            """
            SELECT
                persona,
                COUNT(*) AS players_count,
                AVG(churn_risk_pct) AS avg_risk_pct,
                AVG(avg_bet_usd) AS avg_bet_usd,
                AVG(total_stake_usd) AS avg_stake_usd,
                SUM(CASE WHEN responsible_gambling_flag = 0 AND risk_level = 'Critique' THEN 1 ELSE 0 END) AS critical_count,
                SUM(CASE WHEN responsible_gambling_flag = 0 AND risk_level = 'Modéré' THEN 1 ELSE 0 END) AS moderate_count,
                SUM(CASE WHEN responsible_gambling_flag = 0 AND risk_level = 'Faible' THEN 1 ELSE 0 END) AS low_count,
                SUM(CASE WHEN responsible_gambling_flag = 1 THEN 1 ELSE 0 END) AS excluded_rg_count
            FROM player_churn_scores
            WHERE tenant_id = ?
            GROUP BY persona
            ORDER BY avg_stake_usd DESC
            """,
            (tid,),
        ).fetchall()

        risk_rows = conn.execute(
            """
            SELECT risk_level, COUNT(*) AS cnt
            FROM player_churn_scores
            WHERE tenant_id = ?
            GROUP BY risk_level
            """,
            (tid,),
        ).fetchall()

    by_persona = [
        {
            "persona": r["persona"],
            "players_count": int(r["players_count"] or 0),
            "avg_risk_pct": round(float(r["avg_risk_pct"] or 0.0), 1),
            "avg_bet_usd": round(float(r["avg_bet_usd"] or 0.0), 2),
            "avg_stake_usd": round(float(r["avg_stake_usd"] or 0.0), 2),
            "critical_count": int(r["critical_count"] or 0),
            "moderate_count": int(r["moderate_count"] or 0),
            "low_count": int(r["low_count"] or 0),
            "excluded_rg_count": int(r["excluded_rg_count"] or 0),
        }
        for r in persona_rows
    ]

    return {
        "tenant_slug": tenant["slug"],
        "has_model": True,
        "active_model": {
            "model_id": model_row["id"],
            "model_family": model_row["model_family"],
            "version": model_row["version"],
            "trained_at_utc": model_row["trained_at_utc"],
            "metrics": json.loads(model_row["metrics_json"] or "{}"),
        },
        "totals": {
            "total_players": int(totals_row["total_players"]),
            "eligible_marketing": int(totals_row["eligible_marketing"]),
            "excluded_rg": int(totals_row["excluded_rg"]),
        },
        "by_persona": by_persona,
        "by_risk_level": {r["risk_level"]: int(r["cnt"]) for r in risk_rows},
    }


def _build_targets_where(
    tenant_id: str,
    exclude_rg: bool = True,
    only_rg: bool = False,
    risk_level: str | None = None,
    persona: str | None = None,
    search: str | None = None,
) -> tuple[str, list[Any]]:
    """Construit la clause SQL WHERE et ses paramètres pour les listes et exports de cibles."""
    clauses = ["tenant_id = ?"]
    params: list[Any] = [tenant_id]

    if only_rg:
        clauses.append("responsible_gambling_flag = 1")
    elif exclude_rg:
        clauses.append("responsible_gambling_flag = 0")
    if risk_level:
        clean_risk = risk_level.strip()
        if clean_risk.lower() == "at_risk":
            clauses.append("risk_level IN ('Critique', 'Modéré')")
        else:
            clauses.append("risk_level = ?")
            params.append(clean_risk)
    if persona:
        clauses.append("persona = ?")
        params.append(persona.strip())
    if search and search.strip():
        like_term = f"%{search.strip().lower()}%"
        clauses.append(
            "(LOWER(player_ref) LIKE ? OR LOWER(persona) LIKE ? OR LOWER(top_reasons_json) LIKE ?)"
        )
        params.extend([like_term, like_term, like_term])

    return " AND ".join(clauses), params


def _safe_csv_cell(val: Any) -> str:
    """Neutralise l'injection de formules CSV (=, +, -, @) à l'ouverture dans Excel."""
    text = str(val if val is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def list_churn_targets(
    db_target: str | Path,
    tenant_slug: str,
    exclude_rg: bool = True,
    only_rg: bool = False,
    risk_level: str | None = None,
    persona: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Liste les joueurs ciblables (ou à ne jamais contacter si only_rg=True) triés par risque décroissant."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        where_sql, params = _build_targets_where(
            tenant["id"],
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
            search=search,
        )
        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))

        base_where_sql, base_params = _build_targets_where(
            tenant["id"],
            exclude_rg=False,
            only_rg=False,
            risk_level=None,
            persona=persona,
            search=search,
        )
        tab_row = conn.execute(
            f"""
            SELECT
                COALESCE(SUM(CASE WHEN responsible_gambling_flag = 0 AND risk_level = 'Faible' THEN 1 ELSE 0 END), 0) AS regular,
                COALESCE(SUM(CASE WHEN responsible_gambling_flag = 0 AND risk_level = 'Modéré' THEN 1 ELSE 0 END), 0) AS moderate,
                COALESCE(SUM(CASE WHEN responsible_gambling_flag = 0 AND risk_level = 'Critique' THEN 1 ELSE 0 END), 0) AS urgent,
                COALESCE(SUM(CASE WHEN responsible_gambling_flag = 1 THEN 1 ELSE 0 END), 0) AS never_contact
            FROM player_churn_scores
            WHERE {base_where_sql}
            """,
            tuple(base_params),
        ).fetchone()

        total_matching = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM player_churn_scores WHERE {where_sql}",
            tuple(params),
        ).fetchone()["cnt"]

        rows = conn.execute(
            f"""
            SELECT player_ref, persona, risk_level, churn_risk_pct, predicted_horizon,
                   top_reasons_json, avg_bet_usd, total_stake_usd,
                   days_since_last_activity, payment_failures, payment_method,
                   responsible_gambling_flag, scored_at_utc
            FROM player_churn_scores
            WHERE {where_sql}
            ORDER BY churn_risk_pct DESC, total_stake_usd DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [safe_limit, safe_offset]),
        ).fetchall()

    return {
        "tenant_slug": tenant["slug"],
        "exclude_rg": False if only_rg else exclude_rg,
        "only_rg": only_rg,
        "pagination": {"limit": safe_limit, "offset": safe_offset},
        "total_matching": int(total_matching),
        "returned_count": len(rows),
        "tab_counts": {
            "regular": int(tab_row["regular"] or 0),
            "moderate": int(tab_row["moderate"] or 0),
            "urgent": int(tab_row["urgent"] or 0),
            "never_contact": int(tab_row["never_contact"] or 0),
        },
        "targets": [
            {
                "player_ref": r["player_ref"],
                "persona": r["persona"],
                "risk_level": r["risk_level"],
                "churn_risk_pct": r["churn_risk_pct"],
                "predicted_horizon": r["predicted_horizon"],
                "top_reasons": json.loads(r["top_reasons_json"] or "[]"),
                "avg_bet_usd": r["avg_bet_usd"],
                "total_stake_usd": r["total_stake_usd"],
                "days_since_last_activity": r["days_since_last_activity"],
                "payment_failures": r["payment_failures"],
                "payment_method": r["payment_method"],
                "responsible_gambling_flag": bool(r["responsible_gambling_flag"]),
                "scored_at_utc": r["scored_at_utc"],
            }
            for r in rows
        ],
    }


def fetch_all_churn_targets(
    db_target: str | Path,
    tenant_slug: str,
    exclude_rg: bool = True,
    only_rg: bool = False,
    risk_level: str | None = None,
    persona: str | None = None,
) -> list[dict[str, Any]]:
    """Retourne l'intégralité des cibles correspondantes (sans troncature à 200) pour campagnes/exports."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        where_sql, params = _build_targets_where(
            tenant["id"],
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
        )
        rows = conn.execute(
            f"""
            SELECT player_ref, persona, risk_level, churn_risk_pct, predicted_horizon,
                   top_reasons_json, avg_bet_usd, total_stake_usd,
                   days_since_last_activity, payment_failures, payment_method,
                   responsible_gambling_flag, scored_at_utc
            FROM player_churn_scores
            WHERE {where_sql}
            ORDER BY churn_risk_pct DESC, total_stake_usd DESC
            """,
            tuple(params),
        ).fetchall()

    return [
        {
            "player_ref": r["player_ref"],
            "persona": r["persona"],
            "risk_level": r["risk_level"],
            "churn_risk_pct": r["churn_risk_pct"],
            "predicted_horizon": r["predicted_horizon"],
            "top_reasons": json.loads(r["top_reasons_json"] or "[]"),
            "avg_bet_usd": r["avg_bet_usd"],
            "total_stake_usd": r["total_stake_usd"],
            "days_since_last_activity": r["days_since_last_activity"],
            "payment_failures": r["payment_failures"],
            "payment_method": r["payment_method"],
            "responsible_gambling_flag": bool(r["responsible_gambling_flag"]),
            "scored_at_utc": r["scored_at_utc"],
        }
        for r in rows
    ]


def export_churn_targets_csv(
    db_target: str | Path,
    tenant_slug: str,
    exclude_rg: bool = True,
    only_rg: bool = False,
    risk_level: str | None = None,
    persona: str | None = None,
    search: str | None = None,
) -> tuple[bytes, str]:
    """Exporte en CSV (UTF-8 BOM pour Excel) l'intégralité des joueurs d'une catégorie filtrée."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        where_sql, params = _build_targets_where(
            tenant["id"],
            exclude_rg=exclude_rg,
            only_rg=only_rg,
            risk_level=risk_level,
            persona=persona,
            search=search,
        )
        rows = conn.execute(
            f"""
            SELECT player_ref, persona, risk_level, churn_risk_pct, top_reasons_json,
                   days_since_last_activity, payment_failures, payment_method
            FROM player_churn_scores
            WHERE {where_sql}
            ORDER BY churn_risk_pct DESC, total_stake_usd DESC
            """,
            tuple(params),
        ).fetchall()

    buf = StringIO()
    writer = csv.writer(buf, delimiter=";")

    if only_rg:
        writer.writerow([
            "ID Joueur",
            "Profil",
            "Regle envoi",
            "Niveau interne",
            "Risque (%)",
            "Signaux observes",
        ])
        for r in rows:
            reasons = " | ".join(json.loads(r["top_reasons_json"] or "[]")[:2])
            writer.writerow([
                _safe_csv_cell(r["player_ref"]),
                _safe_csv_cell(r["persona"]),
                "Ne jamais contacter (Jeu Responsable)",
                _safe_csv_cell(r["risk_level"]),
                f"{float(r['churn_risk_pct'] or 0.0):.1f}",
                _safe_csv_cell(reasons),
            ])
        cat_slug = "ne_jamais_contacter"
    else:
        writer.writerow([
            "ID Joueur",
            "Profil",
            "Niveau",
            "Risque (%)",
            "Jours inactivite",
            "Echecs paiement",
            "Moyen de paiement",
            "Raisons detectees",
        ])
        for r in rows:
            reasons = " | ".join(json.loads(r["top_reasons_json"] or "[]")[:2])
            writer.writerow([
                _safe_csv_cell(r["player_ref"]),
                _safe_csv_cell(r["persona"]),
                _safe_csv_cell(r["risk_level"]),
                f"{float(r['churn_risk_pct'] or 0.0):.1f}",
                int(round(float(r["days_since_last_activity"] or 0.0))),
                int(r["payment_failures"] or 0),
                _safe_csv_cell(r["payment_method"]),
                _safe_csv_cell(reasons),
            ])
        clean_risk = (risk_level or "").strip().lower()
        cat_slug = (
            "departs_urgents"
            if clean_risk == "critique"
            else ("a_surveiller" if clean_risk == "modéré" else "joueurs_filtres")
        )

    filename = f"{tenant['slug']}_{cat_slug}.csv"
    return buf.getvalue().encode("utf-8-sig"), filename
