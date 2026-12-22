"""Service de persistance SQL et d'orchestration des collectes sportives multi-plateformes.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/routers/market.py` (`/scrape`, `/market`, `/market/sports`),
  `app/services/job_service.py` et `app/services/strategy_service.py`.
- Ce qu'il lit / écrit : API officielle **The Odds API** (avec cache 20 min via
  `SharedCache` sur le catalogue des compétitions) et tables SQL `matches`,
  `odds_snapshots`, `promotions`, `casino_games`.
- En cas de 0 match ou erreur quota, vérifier `ODDS_API_KEY` dans `.env`.
"""

from __future__ import annotations

import inspect
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.collector.base import BasePlatformScraper, ScrapeBatch
from app.collector.registry import get_scraper_for_tenant
from app.core.config import get_settings
from app.core.state_backend import SharedCache
from app.db.database import get_connection

_ACTIVE_SPORTS_TTL_S = 1200.0
# Cache partagé (Redis en prod multi-workers, mémoire locale sur Windows).
_ACTIVE_SPORTS_CACHE = SharedCache(redis_url=get_settings().redis_url)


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
            existing_row = conn.execute(
                "SELECT pre_match_stats_json FROM matches WHERE tenant_id = ? AND external_match_id = ?",
                (tenant_id, m.external_match_id),
            ).fetchone()
            merged_stats: dict[str, Any] = {}
            if existing_row is not None and existing_row["pre_match_stats_json"]:
                try:
                    parsed_existing = json.loads(existing_row["pre_match_stats_json"])
                    if isinstance(parsed_existing, dict):
                        merged_stats.update(parsed_existing)
                except (TypeError, ValueError):
                    pass
            if m.pre_match_stats:
                merged_stats.update(m.pre_match_stats)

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
                    json.dumps(merged_stats),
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
    sport_key: str | None = None,
) -> dict[str, Any]:
    """Lance l'adaptateur d'une marque (fast, full, all ou une ligue ciblée) et sauvegarde en base."""
    clean_mode = (mode or "full").strip().lower()
    if clean_mode not in {"fast", "full", "all"}:
        raise CollectorError("Mode de collecte invalide (attendu : fast, full ou all).", status_code=400)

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

    clean_sport_key = (sport_key or "").strip()
    if clean_sport_key and hasattr(active_scraper, "collect_sport"):
        batch = active_scraper.collect_sport(clean_sport_key)
    elif clean_mode == "fast" and hasattr(active_scraper, "collect_live_fast"):
        sig = inspect.signature(active_scraper.collect_live_fast)
        if "extra_live_sport_keys" in sig.parameters:
            extra_keys = _find_live_sport_keys_for_tenant(db_target, tenant["id"])
            batch = active_scraper.collect_live_fast(extra_live_sport_keys=extra_keys)
        else:
            batch = active_scraper.collect_live_fast()
    elif clean_mode == "all" and hasattr(active_scraper, "collect_every_active_sport"):
        batch = active_scraper.collect_every_active_sport()
    else:
        batch = active_scraper.collect_all()

    result = save_scrape_batch(db_target, tenant["id"], batch)
    result["tenant_slug"] = tenant["slug"]
    result["mode"] = clean_mode
    result["sport_key"] = clean_sport_key or None
    quota = getattr(active_scraper, "last_quota", None)
    if isinstance(quota, dict):
        result["quota"] = quota
    return result


def get_tenant_active_sports_catalog(
    db_target: str | Path,
    tenant_slug: str,
    scraper: BasePlatformScraper | None = None,
) -> dict[str, Any]:
    """Retourne le catalogue complet des sports actifs The Odds API (0 crédit consommé)."""
    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
            (tenant_slug.strip().lower(),),
        ).fetchone()
        if tenant is None:
            raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)

        rows = conn.execute(
            "SELECT competition, pre_match_stats_json FROM matches WHERE tenant_id = ?",
            (tenant["id"],),
        ).fetchall()

    counts_by_key: dict[str, int] = {}
    counts_by_comp: dict[str, int] = {}
    for row in rows:
        comp_name = str(row["competition"] or "").strip()
        if comp_name:
            counts_by_comp[comp_name] = counts_by_comp.get(comp_name, 0) + 1
        try:
            stats = json.loads(row["pre_match_stats_json"] or "{}")
            sk = str(stats.get("sport_key") or "").strip()
            if sk:
                counts_by_key[sk] = counts_by_key.get(sk, 0) + 1
        except (TypeError, ValueError):
            pass

    try:
        active_scraper = scraper or get_scraper_for_tenant(tenant["slug"], tenant["scraper_adapter"])
    except NotImplementedError as exc:
        raise CollectorError(str(exc), status_code=501) from exc

    adapter_key = str(tenant["scraper_adapter"] or "legal_sports_feed")
    raw_sports: list[dict[str, Any]] = []
    cached_quota: dict[str, Any] | None = None
    stale_sports: list[dict[str, Any]] = []

    if scraper is None:
        cached_blob, is_fresh = _ACTIVE_SPORTS_CACHE.get_json(
            f"sports_catalog:{adapter_key}",
            allow_stale=True,
        )
        if isinstance(cached_blob, dict):
            cached_list = cached_blob.get("sports") or []
            cached_quota = cached_blob.get("quota")
            if is_fresh and cached_list:
                raw_sports = cached_list
            else:
                stale_sports = cached_list

    if not raw_sports and hasattr(active_scraper, "fetch_active_sports"):
        fetched = active_scraper.fetch_active_sports(include_outrights=False)
        live_quota = getattr(active_scraper, "last_quota", None)
        if fetched:
            raw_sports = fetched
            cached_quota = live_quota or cached_quota
            if scraper is None:
                _ACTIVE_SPORTS_CACHE.set_json(
                    f"sports_catalog:{adapter_key}",
                    {"sports": fetched, "quota": cached_quota},
                    ttl_seconds=_ACTIVE_SPORTS_TTL_S,
                )
        elif stale_sports:
            raw_sports = stale_sports

    enriched: list[dict[str, Any]] = []
    for sp in raw_sports:
        sk = str(sp.get("key") or "")
        title = str(sp.get("title") or sk)
        loaded = counts_by_key.get(sk, 0) or counts_by_comp.get(title, 0)
        enriched.append(
            {
                "key": sk,
                "group": sp.get("group") or "",
                "group_fr": sp.get("group_fr") or sp.get("group") or "Autres sports",
                "title": title,
                "description": sp.get("description") or "",
                "loaded_matches": loaded,
            }
        )

    return {
        "tenant_slug": tenant["slug"],
        "total_active_sports": len(enriched),
        "sports": enriched,
        "quota": cached_quota if scraper is None and cached_quota is not None else getattr(active_scraper, "last_quota", None),
    }


def _find_live_sport_keys_for_tenant(db_target: str | Path, tenant_id: str) -> list[str]:
    """Identifie en base les sport_key des matchs en cours, imminents ou terminés récemment."""
    now_utc = datetime.now(timezone.utc)
    window_start = now_utc - timedelta(hours=48)
    window_end = now_utc + timedelta(minutes=15)
    found: list[str] = []
    seen: set[str] = set()
    with get_connection(db_target) as conn:
        rows = conn.execute(
            """
            SELECT kickoff_at_utc, match_status, pre_match_stats_json
            FROM matches
            WHERE tenant_id = ? AND match_status != 'finished'
            """,
            (tenant_id,),
        ).fetchall()
    for row in rows:
        kickoff = row["kickoff_at_utc"]
        is_candidate = row["match_status"] == "live"
        if not is_candidate and kickoff:
            try:
                dt = datetime.fromisoformat(str(kickoff).replace("Z", "+00:00"))
                is_candidate = window_start <= dt <= window_end
            except ValueError:
                pass
        if not is_candidate:
            continue
        try:
            stats = json.loads(row["pre_match_stats_json"] or "{}")
            sk = str(stats.get("sport_key") or "").strip()
            if sk and sk != "upcoming" and sk not in seen:
                seen.add(sk)
                found.append(sk)
        except (TypeError, ValueError):
            pass
    return found


def _resolve_live_status(
    stored_status: str,
    kickoff_iso: str | None,
    now_utc: datetime,
    live_score: dict[str, Any] | None = None,
) -> str:
    """Calcule le statut réel en fonction du score API et de l'heure actuelle."""
    if isinstance(live_score, dict) and live_score.get("completed") is True:
        return "finished"
    if stored_status == "finished":
        return "finished"
    if not kickoff_iso:
        return stored_status
    try:
        dt = datetime.fromisoformat(kickoff_iso.replace("Z", "+00:00"))
    except ValueError:
        return stored_status
    if dt > now_utc:
        return "upcoming"
    if now_utc - dt <= timedelta(hours=4):
        return "live"
    return "finished"


def _estimate_elapsed_minutes(
    eff_status: str,
    kickoff_iso: str | None,
    now_utc: datetime,
) -> int | None:
    """Estime les minutes écoulées depuis le coup d'envoi pour les matchs en direct."""
    if eff_status != "live" or not kickoff_iso:
        return None
    try:
        dt = datetime.fromisoformat(kickoff_iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt > now_utc:
        return None
    return max(1, int((now_utc - dt).total_seconds() // 60))


def get_tenant_market_snapshot(
    db_target: str | Path,
    tenant_slug: str,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Retourne les matchs (+ cotes), promos et jeux paginés cloisonnés par marque."""
    safe_limit = max(1, min(int(limit), 2000))
    safe_offset = max(0, int(offset))
    now_utc = datetime.now(timezone.utc)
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
            ORDER BY CASE WHEN m.match_status = 'live' THEN 0 WHEN m.match_status = 'upcoming' THEN 1 ELSE 2 END,
                     m.kickoff_at_utc ASC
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

    matches_out = []
    for r in match_rows:
        try:
            stats = json.loads(r["pre_match_stats_json"] or "{}")
            if not isinstance(stats, dict):
                stats = {}
        except (TypeError, ValueError):
            stats = {}

        raw_score = stats.get("live_score")
        live_score = None
        if isinstance(raw_score, dict):
            live_score = {
                "home": raw_score.get("home"),
                "away": raw_score.get("away"),
                "completed": bool(raw_score.get("completed", False)),
                "last_update": raw_score.get("last_update"),
            }

        eff_status = _resolve_live_status(
            r["match_status"],
            r["kickoff_at_utc"],
            now_utc,
            live_score=live_score,
        )
        elapsed_min = _estimate_elapsed_minutes(eff_status, r["kickoff_at_utc"], now_utc)
        matches_out.append(
            {
                "external_match_id": r["external_match_id"],
                "competition": r["competition"],
                "home_team": r["home_team"],
                "away_team": r["away_team"],
                "kickoff_at_utc": r["kickoff_at_utc"],
                "match_status": eff_status,
                "match_url": r["match_url"],
                "odds": {"1": r["odd_1"], "X": r["odd_x"], "2": r["odd_2"]},
                "live_score": live_score,
                "elapsed_minutes_est": elapsed_min,
                "pre_match_stats": stats,
            }
        )
    status_order = {"live": 0, "upcoming": 1, "finished": 2}
    matches_out.sort(key=lambda item: (status_order.get(item["match_status"], 1), item.get("kickoff_at_utc") or ""))

    return {
        "tenant_slug": tenant["slug"],
        "pagination": {"limit": safe_limit, "offset": safe_offset},
        "counts": counts,
        "matches": matches_out,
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
