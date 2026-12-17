"""Tests Jour 3 : contrats de données, connecteur sportif légal, upsert SQL et routes marché."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.collector.adapters.legal_sports_adapter import LegalSportsFeedAdapter
from app.collector.base import MatchRecord, PromotionRecord, ScrapeBatch
from app.db.database import init_database
from app.main import create_app
from app.services.auth_service import seed_default_users
from app.services.collector_service import (
    get_tenant_market_snapshot,
    save_scrape_batch,
)
from tests.test_day1_foundation import _asgi_request


def _fake_legal_sports_fetcher(url: str, params: dict):
    if url.endswith("/scores"):
        if "soccer_epl" in url:
            live_kickoff = (datetime.now(timezone.utc) - timedelta(minutes=34)).isoformat()
            return [
                {
                    "id": "epl_match_1",
                    "sport_key": "soccer_epl",
                    "sport_title": "Premier League",
                    "home_team": "Arsenal",
                    "away_team": "Chelsea",
                    "commence_time": live_kickoff,
                    "completed": False,
                    "scores": [
                        {"name": "Arsenal", "score": "2"},
                        {"name": "Chelsea", "score": "1"},
                    ],
                    "last_update": datetime.now(timezone.utc).isoformat(),
                },
                {
                    "id": "epl_finished_1",
                    "sport_key": "soccer_epl",
                    "sport_title": "Premier League",
                    "home_team": "Everton",
                    "away_team": "Fulham",
                    "commence_time": (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
                    "completed": True,
                    "scores": [
                        {"name": "Everton", "score": "0"},
                        {"name": "Fulham", "score": "2"},
                    ],
                    "last_update": datetime.now(timezone.utc).isoformat(),
                },
            ]
        return []
    if url.endswith("/sports"):
        return [
            {
                "key": "soccer_epl",
                "group": "Soccer",
                "title": "Premier League",
                "description": "English Soccer",
                "active": True,
                "has_outrights": False,
            },
            {
                "key": "basketball_nba",
                "group": "Basketball",
                "title": "NBA",
                "description": "US Basketball",
                "active": True,
                "has_outrights": False,
            },
            {
                "key": "soccer_world_cup_winner",
                "group": "Soccer",
                "title": "World Cup Winner",
                "description": "Outright",
                "active": True,
                "has_outrights": True,
            },
        ]
    assert params.get("markets") == "h2h"
    if "soccer_epl" in url:
        return [
            {
                "id": "epl_match_1",
                "sport_title": "Premier League",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "commence_time": "2026-12-12T16:30:00Z",
                "bookmakers": [
                    {
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Arsenal", "price": 1.95},
                                    {"name": "Draw", "price": 3.5},
                                    {"name": "Chelsea", "price": 3.8},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    if "soccer_uefa_champs_league" in url:
        raise TimeoutError("Simulated API timeout on Champions League")
    if "basketball_nba" in url:
        return [
            {
                "id": "nba_match_1",
                "sport_title": "NBA",
                "home_team": "Boston Celtics",
                "away_team": "Miami Heat",
                "commence_time": "2026-12-12T01:00:00Z",
                "bookmakers": [
                    {
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Boston Celtics", "price": 1.45},
                                    {"name": "Miami Heat", "price": 2.75},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    if "upcoming" in url:
        return [
            {
                "id": "live_ucl_1",
                "sport_title": "UEFA Champions League",
                "home_team": "Real Madrid",
                "away_team": "Bayern",
                "commence_time": "2026-12-01T20:00:00Z",
                "bookmakers": [
                    {
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Real Madrid", "price": 2.05},
                                    {"name": "Draw", "price": 3.4},
                                    {"name": "Bayern", "price": 3.6},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    return []


class TestDay3Collector(unittest.TestCase):
    def test_base_contracts_and_demo_fallback(self) -> None:
        m = MatchRecord(
            external_match_id="m1",
            competition="PL",
            home_team="A",
            away_team="B",
            match_status=" LIVE ",
        )
        self.assertEqual(m.match_status, "live")
        with self.assertRaises(ValueError):
            MatchRecord(
                external_match_id="m2",
                competition="PL",
                home_team="A",
                away_team="B",
                match_status="invalid",
            )
        self.assertTrue(PromotionRecord.detect_free_bet("Friday Bonus", "Receive FreeBet"))

        # Sans clé ODDS_API_KEY, l'adaptateur utilise les affiches démo locales sans crash réseau
        demo_adapter = LegalSportsFeedAdapter(tenant_slug="plateforme-bet-1", api_key="")
        demo_batch = demo_adapter.collect_all()
        self.assertGreaterEqual(len(demo_batch.matches), 2)
        self.assertEqual(len(demo_batch.errors), 1)

    def test_legal_adapter_full_cascade_and_partial_resilience(self) -> None:
        adapter = LegalSportsFeedAdapter(
            tenant_slug="plateforme-bet-1",
            api_key="test-key",
            fetcher=_fake_legal_sports_fetcher,
        )
        batch = adapter.collect_all()
        counts = batch.summary_counts()
        self.assertEqual(counts["matches"], 2)  # Arsenal/Chelsea + NBA (UCL isolée en erreur)
        self.assertEqual(counts["errors"], 1)

    def test_sql_upsert_anti_wipe_and_workspace_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'day3.db').as_posix()}"
            db_path = init_database(db_url)
            seed_default_users(db_path)

            adapter = LegalSportsFeedAdapter(
                tenant_slug="plateforme-bet-1",
                api_key="test-key",
                fetcher=_fake_legal_sports_fetcher,
            )
            asgi_app = create_app(database_url=db_url, scraper_override=adapter, enable_scheduler=False)

            # Login Manager sur Plateforme Bet 1
            _, login_pb = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                    },
                )
            )
            headers_pb = {"Authorization": f"Bearer {login_pb['access_token']}"}

            # Déclenchement collecte légale + vérification BDD
            st_scrape, scrape_data = asyncio.run(
                _asgi_request(asgi_app, "POST", "/api/v1/workspace/plateforme-bet-1/scrape", extra_headers=headers_pb)
            )
            self.assertEqual(st_scrape, 200)
            self.assertEqual(scrape_data["stored_counts"], {"matches": 2, "promotions": 0, "casino_games": 0})
            self.assertEqual(scrape_data["odds_snapshots_inserted"], 2)

            # Anti-doublon cotes : un 2e appel identique n'insère aucune nouvelle ligne inutile
            _, scrape_again = asyncio.run(
                _asgi_request(asgi_app, "POST", "/api/v1/workspace/plateforme-bet-1/scrape", extra_headers=headers_pb)
            )
            self.assertEqual(scrape_again["odds_snapshots_inserted"], 0)

            # Voie rapide : live / upcoming uniquement
            fast_batch = adapter.collect_live_fast()
            self.assertEqual(fast_batch.summary_counts()["matches"], 1)
            self.assertEqual(fast_batch.matches[0].match_status, "live")

            # Anti-wipe : si un lot vide arrive ensuite, la base conserve les 2 matchs
            after_empty = save_scrape_batch(db_path, "ten_primebet_zw", ScrapeBatch(errors=["upstream 429"]))
            self.assertEqual(after_empty["stored_counts"], {"matches": 2, "promotions": 0, "casino_games": 0})

            # Lecture du marché Plateforme Bet 1 (avec pagination)
            st_mkt, mkt_data = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "GET",
                    "/api/v1/workspace/plateforme-bet-1/market?limit=1&offset=0",
                    extra_headers=headers_pb,
                )
            )
            self.assertEqual(st_mkt, 200)
            self.assertEqual(mkt_data["counts"]["matches"], 2)
            self.assertEqual(len(mkt_data["matches"]), 1)

            # Cloisonnement : Manager Bet 1 interdit sur Plateforme Bet 2
            st_403, _ = asyncio.run(
                _asgi_request(asgi_app, "GET", "/api/v1/workspace/plateforme-bet-2/market", extra_headers=headers_pb)
            )
            self.assertEqual(st_403, 403)

            # Et Plateforme Bet 2 reste bien vide en base (isolation par tenant_id)
            bet2_snap = get_tenant_market_snapshot(db_path, "plateforme-bet-2")
            self.assertEqual(bet2_snap["counts"], {"matches": 0, "promotions": 0, "casino_games": 0})

    def test_active_sports_catalog_and_all_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'day3_all.db').as_posix()}"
            db_path = init_database(db_url)
            seed_default_users(db_path)

            adapter = LegalSportsFeedAdapter(
                tenant_slug="plateforme-bet-1",
                api_key="test-key",
                fetcher=_fake_legal_sports_fetcher,
            )
            sports = adapter.fetch_active_sports(include_outrights=False)
            self.assertEqual([s["key"] for s in sports], ["soccer_epl", "basketball_nba"])
            self.assertEqual(sports[0]["group_fr"], "Football")

            asgi_app = create_app(database_url=db_url, scraper_override=adapter, enable_scheduler=False)
            _, login_pb = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                    },
                )
            )
            headers_pb = {"Authorization": f"Bearer {login_pb['access_token']}"}

            # Mode all : récupère upcoming (live) + sports actifs H2H (Arsenal/Chelsea + NBA + Real/Bayern = 3)
            st_all, res_all = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/workspace/plateforme-bet-1/scrape?mode=all",
                    extra_headers=headers_pb,
                )
            )
            self.assertEqual(st_all, 200)
            self.assertEqual(res_all["stored_counts"]["matches"], 3)

            st_cat, cat_data = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "GET",
                    "/api/v1/workspace/plateforme-bet-1/market/sports",
                    extra_headers=headers_pb,
                )
            )
            self.assertEqual(st_cat, 200)
            self.assertEqual(cat_data["total_active_sports"], 2)
            by_key = {s["key"]: s for s in cat_data["sports"]}
            self.assertEqual(by_key["soccer_epl"]["loaded_matches"], 1)
            self.assertEqual(by_key["basketball_nba"]["loaded_matches"], 1)

    def test_live_scores_merge_and_elapsed_time(self) -> None:
        live_kickoff = (datetime.now(timezone.utc) - timedelta(minutes=34)).isoformat()
        seen_score_params: list[dict] = []

        def _score_merge_fetcher(url: str, params: dict):
            if url.endswith("/scores"):
                seen_score_params.append(dict(params))
                return _fake_legal_sports_fetcher(url, params)
            if "soccer_epl" in url:
                return [
                    {
                        "id": "epl_match_1",
                        "sport_key": "soccer_epl",
                        "sport_title": "Premier League",
                        "home_team": "Arsenal",
                        "away_team": "Chelsea",
                        "commence_time": live_kickoff,
                        "bookmakers": [
                            {
                                "title": "Pinnacle",
                                "markets": [
                                    {
                                        "key": "h2h",
                                        "outcomes": [
                                            {"name": "Arsenal", "price": 1.85},
                                            {"name": "Draw", "price": 3.6},
                                            {"name": "Chelsea", "price": 4.2},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            if "upcoming" in url:
                return [
                    {
                        "id": "epl_match_1",
                        "sport_key": "soccer_epl",
                        "sport_title": "Premier League",
                        "home_team": "Arsenal",
                        "away_team": "Chelsea",
                        "commence_time": live_kickoff,
                        "bookmakers": [
                            {
                                "title": "Pinnacle",
                                "markets": [
                                    {
                                        "key": "h2h",
                                        "outcomes": [
                                            {"name": "Arsenal", "price": 1.85},
                                            {"name": "Draw", "price": 3.6},
                                            {"name": "Chelsea", "price": 4.2},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            return []

        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'day3_scores.db').as_posix()}"
            db_path = init_database(db_url)
            seed_default_users(db_path)

            adapter = LegalSportsFeedAdapter(
                tenant_slug="plateforme-bet-1",
                api_key="test-key",
                fetcher=_score_merge_fetcher,
            )
            asgi_app = create_app(database_url=db_url, scraper_override=adapter, enable_scheduler=False)
            _, login_pb = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                    },
                )
            )
            headers_pb = {"Authorization": f"Bearer {login_pb['access_token']}"}

            # 1. Collecte initiale des cotes EPL (Pinnacle) sans scores
            st_full, _ = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/workspace/plateforme-bet-1/scrape?mode=full",
                    extra_headers=headers_pb,
                )
            )
            self.assertEqual(st_full, 200)

            # 2. Collecte fast (upcoming + /scores) -> doit fusionner le score et préserver best_bookmaker
            st_fast, _ = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/workspace/plateforme-bet-1/scrape?mode=fast",
                    extra_headers=headers_pb,
                )
            )
            self.assertEqual(st_fast, 200)

            st_mkt, mkt_data = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "GET",
                    "/api/v1/workspace/plateforme-bet-1/market?limit=50",
                    extra_headers=headers_pb,
                )
            )
            self.assertEqual(st_mkt, 200)
            by_id = {m["external_match_id"]: m for m in mkt_data["matches"]}
            ars = by_id["epl_match_1"]
            self.assertEqual(ars["match_status"], "live")
            self.assertEqual(ars["live_score"]["home"], "2")
            self.assertEqual(ars["live_score"]["away"], "1")
            self.assertFalse(ars["live_score"]["completed"])
            self.assertGreaterEqual(ars["elapsed_minutes_est"], 33)
            self.assertEqual(ars["pre_match_stats"].get("best_bookmaker"), "Pinnacle")

            fin = by_id["epl_finished_1"]
            self.assertEqual(fin["match_status"], "finished")
            self.assertIsNone(fin["elapsed_minutes_est"])
            self.assertEqual(fin["live_score"]["away"], "2")
            self.assertTrue(fin["live_score"]["completed"])
            self.assertTrue(any(p.get("daysFrom") == 2 for p in seen_score_params))


if __name__ == "__main__":
    unittest.main()
