"""Service de persistance SQL et d'orchestration des collectes multi-plateformes."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.collector.base import BasePlatformScraper, ScrapeBatch
from app.collector.registry import get_scraper_for_tenant
from app.db.database import get_connection


class CollectorError(Exception):
    """Erreur métier du service de collecte accompagnée d'un code HTTP."""

    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def save_scrape_batch(db_target: str | Path, tenant_id: str, batch: ScrapeBatch) -> dict[str, Any]:
    """Enregistre matchs, historique cotes, promos et jeux casino sans écraser en cas de vide partiel."""
    now_utc = datetime.now(timezone.utc).isoformat()
    odds_inserted = 0

    with get_connection(db_target) as conn:
        for m in batch.matches:
            match_uuid = f"m_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO matches (
                    id, tenant_id, external_match_id, competition, home_team, away_team,
                    kickoff_at_utc, match_status, match_url, pre_match_stats_json, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, external_match_id) DO UPDATE SET
                    competition = excluded.competition,
                    home_team = excluded.home_team,
                    away_team = excluded.away_team,
                    kickoff_at_utc = excluded.kickoff_at_utc,
                    match_status = excluded.match_status,
                    match_url = excluded.match_url,
                    pre_match_stats_json = excluded.pre_match_stats_json,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    match_uuid,
                    tenant_id,
                    m.external_match_id,
                    m.competition,
                    m.home_team,
                    m.away_team,
                    m.kickoff_at_utc,
                    m.match_status,
                    m.match_url,
                    json.dumps(m.pre_match_stats),
                    now_utc,
                ),
            )
            if m.odd_1 is not None or m.odd_x is not None or m.odd_2 is not None:
                row = conn.execute(
                    "SELECT id FROM matches WHERE tenant_id = ? AND external_match_id = ?",
                    (tenant_id, m.external_match_id),
                ).fetchone()
                if row is not None:
                    last_odds = conn.execute(
                        """
                        SELECT odd_1, odd_x, odd_2 FROM odds_snapshots
                        WHERE match_id = ?
                        ORDER BY captured_at_utc DESC, id DESC
                        LIMIT 1
                        """,
                        (row["id"],),
                    ).fetchone()
                    changed = last_odds is None or (
                        last_odds["odd_1"] != m.odd_1
                        or last_odds["odd_x"] != m.odd_x
                        or last_odds["odd_2"] != m.odd_2
                    )
                    if changed:
                        conn.execute(
                            """
                            INSERT INTO odds_snapshots (id, tenant_id, match_id, odd_1, odd_x, odd_2, captured_at_utc)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"odds_{uuid.uuid4().hex[:12]}",
                                tenant_id,
                                row["id"],
                                m.odd_1,
                                m.odd_x,
                                m.odd_2,
                                now_utc,
                            ),
                        )
                        odds_inserted += 1

        for p in batch.promotions:
            conn.execute(
                """
                INSERT INTO promotions (id, tenant_id, title, category, summary, promo_url, is_free_bet, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, title) DO UPDATE SET
                    category = excluded.category,
                    summary = excluded.summary,
                    promo_url = excluded.promo_url,
                    is_free_bet = excluded.is_free_bet,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    f"pr_{uuid.uuid4().hex[:12]}",
                    tenant_id,
                    p.title,
                    p.category,
                    p.summary,
                    p.promo_url,
                    1 if p.is_free_bet else 0,
                    now_utc,
                ),
            )

        for g in batch.casino_games:
            conn.execute(
                """
                INSERT INTO casino_games (
                    id, tenant_id, name, category, min_stake_usd, max_win_usd,
                    game_url, priority, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, name) DO UPDATE SET
                    category = excluded.category,
                    min_stake_usd = excluded.min_stake_usd,
                    max_win_usd = excluded.max_win_usd,
                    game_url = excluded.game_url,
                    priority = excluded.priority,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    f"cg_{uuid.uuid4().hex[:12]}",
                    tenant_id,
                    g.name,
                    g.category,
                    g.min_stake_usd,
                    g.max_win_usd,
                    g.game_url,
                    g.priority,
                    now_utc,
                ),
            )

        conn.commit()
        totals = _count_tenant_market(conn, tenant_id)

    return {
        "saved_at_utc": now_utc,
        "collected_counts": batch.summary_counts(),
        "odds_snapshots_inserted": odds_inserted,
        "stored_counts": totals,
        "errors": batch.errors,
    }


def _count_tenant_market(conn, tenant_id: str) -> dict[str, int]:
    return {
        "matches": conn.execute("SELECT COUNT(*) AS cnt FROM matches WHERE tenant_id = ?", (tenant_id,)).fetchone()["cnt"],
        "promotions": conn.execute("SELECT COUNT(*) AS cnt FROM promotions WHERE tenant_id = ?", (tenant_id,)).fetchone()["cnt"],
        "casino_games": conn.execute("SELECT COUNT(*) AS cnt FROM casino_games WHERE tenant_id = ?", (tenant_id,)).fetchone()["cnt"],
    }


def run_tenant_scrape(
    db_target: str | Path,
    tenant_slug: str,
    scraper: BasePlatformScraper | None = None,
    mode: str = "full",
) -> dict[str, Any]:
    """Lance l'adaptateur d'une marque (fast ou full) et sauvegarde le lot en base."""
    clean_mode = (mode or "full").strip().lower()
    if clean_mode not in {"fast", "full"}:
        raise CollectorError("Mode de collecte invalide (attendu : fast ou full).", status_code=400)

    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
            (tenant_slug.strip().lower(),),
        ).fetchone()
    if tenant is None:
        raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)

    try:
        active_scraper = scraper or get_scraper_for_tenant(tenant["slug"], tenant["scraper_adapter"])
    except NotImplementedError as exc:
        raise CollectorError(str(exc), status_code=501) from exc

    if clean_mode == "fast" and hasattr(active_scraper, "collect_live_fast"):
        batch = active_scraper.collect_live_fast()
    else:
        batch = active_scraper.collect_all()

    result = save_scrape_batch(db_target, tenant["id"], batch)
    result["tenant_slug"] = tenant["slug"]
    result["mode"] = clean_mode
    return result


def get_tenant_market_snapshot(
    db_target: str | Path,
    tenant_slug: str,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Retourne les matchs (+ cotes), promos et jeux paginés cloisonnés par marque."""
    safe_limit = max(1, min(int(limit), 250))
    safe_offset = max(0, int(offset))
    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
            (tenant_slug.strip().lower(),),
        ).fetchone()
        if tenant is None:
            raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)

        tid = tenant["id"]
        match_rows = conn.execute(
            """
            SELECT m.*,
                   o.odd_1, o.odd_x, o.odd_2, o.captured_at_utc AS odds_captured_at_utc
            FROM matches m
            LEFT JOIN odds_snapshots o
              ON o.id = (
                SELECT o2.id FROM odds_snapshots o2
                WHERE o2.match_id = m.id
                ORDER BY o2.captured_at_utc DESC, o2.id DESC
                LIMIT 1
              )
            WHERE m.tenant_id = ?
            ORDER BY CASE WHEN m.match_status = 'live' THEN 0 ELSE 1 END, m.kickoff_at_utc ASC
            LIMIT ? OFFSET ?
            """,
            (tid, safe_limit, safe_offset),
        ).fetchall()

        promo_rows = conn.execute(
            "SELECT * FROM promotions WHERE tenant_id = ? ORDER BY is_free_bet DESC, title ASC LIMIT ? OFFSET ?",
            (tid, safe_limit, safe_offset),
        ).fetchall()

        game_rows = conn.execute(
            "SELECT * FROM casino_games WHERE tenant_id = ? ORDER BY priority DESC, name ASC LIMIT ? OFFSET ?",
            (tid, safe_limit, safe_offset),
        ).fetchall()

        counts = _count_tenant_market(conn, tid)

    return {
        "tenant_slug": tenant["slug"],
        "pagination": {"limit": safe_limit, "offset": safe_offset},
        "counts": counts,
        "matches": [
            {
                "external_match_id": r["external_match_id"],
                "competition": r["competition"],
                "home_team": r["home_team"],
                "away_team": r["away_team"],
                "kickoff_at_utc": r["kickoff_at_utc"],
                "match_status": r["match_status"],
                "match_url": r["match_url"],
                "odds": {"1": r["odd_1"], "X": r["odd_x"], "2": r["odd_2"]},
                "pre_match_stats": json.loads(r["pre_match_stats_json"] or "{}"),
            }
            for r in match_rows
        ],
        "promotions": [
            {
                "title": r["title"],
                "category": r["category"],
                "summary": r["summary"],
                "promo_url": r["promo_url"],
                "is_free_bet": bool(r["is_free_bet"]),
            }
            for r in promo_rows
        ],
        "casino_games": [
            {
                "name": r["name"],
                "category": r["category"],
                "min_stake_usd": r["min_stake_usd"],
                "max_win_usd": r["max_win_usd"],
                "game_url": r["game_url"],
                "priority": r["priority"],
            }
            for r in game_rows
        ],
    }
