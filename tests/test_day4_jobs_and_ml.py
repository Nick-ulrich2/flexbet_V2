"""Tests Jour 4 : jobs asynchrones, Voie Rapide légale, ML régularisé USD et isolation marques."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from app.collector.adapters.legal_sports_adapter import LegalSportsFeedAdapter
from app.collector.base import BasePlatformScraper, MatchRecord, ScrapeBatch
from app.db.database import get_connection, init_database
from app.main import create_app
from app.ml.churn_engine import EUR_TO_USD
from app.services.auth_service import LOGIN_RATE_LIMITER, seed_default_users
from app.services.churn_service import resolve_tenant_dataset_path
from app.services.job_service import recover_interrupted_jobs
from tests.test_day1_foundation import _asgi_request


class _TwoSpeedFakeScraper(BasePlatformScraper):
    def __init__(self, tenant_slug: str = "primebet") -> None:
        super().__init__(tenant_slug)
        self.calls: list[str] = []

    def collect_live_fast(self) -> ScrapeBatch:
        self.calls.append("fast")
        return ScrapeBatch(
            matches=[
                MatchRecord(
                    external_match_id="legal_fast_1",
                    competition="Premier League",
                    home_team="Arsenal",
                    away_team="Liverpool",
                    kickoff_at_utc="2026-12-12T18:00:00+00:00",
                    match_status="live",
                    odd_1=2.15,
                    odd_x=3.35,
                    odd_2=3.10,
                )
            ]
        )

    def collect_all(self) -> ScrapeBatch:
        self.calls.append("full")
        return self.collect_live_fast()


def _build_synthetic_players_csv(path: Path, n_unique: int = 160) -> None:
    rows = []
    for i in range(n_unique):
        is_churn = 1 if (i % 4 == 0) else 0
        is_rg = "Yes" if (i % 6 == 0) else "No"
        avg_bet = float(25 + (i % 15) * 4)
        bets = int(10 + (i % 20))
        stake = round(avg_bet * bets, 2)
        gain = round(stake * (0.45 if is_churn else 0.92), 2)
        rows.append(
            {
                "user_id": f"P{i+1:04d}",
                "age": 22 + (i % 35),
                "gender": "M" if i % 2 == 0 else "F",
                "region": ["Harare", "Bulawayo", "Mutare"][i % 3],
                "primary_device": ["Mobile", "Desktop"][i % 2],
                "subscription_tenure_months": 1 + (i % 24),
                "favourite_sport": ["Football", "Basketball", "Tennis"][i % 3],
                "preferred_bet_type": ["1X2", "Over/Under"][i % 2],
                "betting_profile": ["Regular", "VIP", "Casual"][i % 3],
                "game_genre_preference": ["Aviator", "Crash", "Roulette"][i % 3],
                "avg_betting_odds": 1.85 + (i % 5) * 0.25,
                "betting_win_rate": 0.25 if is_churn else 0.48,
                "responsible_gambling_flag": is_rg,
                "bets_placed_total": bets,
                "avg_bet_amount_eur": avg_bet,
                "total_stake_eur": stake,
                "total_gain_eur": gain,
                "total_ggr": round(stake - gain, 2),
                "payment_method": ["EcoCash", "OneMoney", "Visa"][i % 3],
                "payment_failures": int(3 if is_churn else (i % 2)),
                "days_since_last_activity": int(28 + (i % 15) if is_churn else (1 + i % 7)),
                "gaming_sessions_per_week": int(1 if is_churn else 5 + (i % 4)),
                "avg_gaming_session_mins": 18 if is_churn else 42,
                "time_on_site_mins": 25 if is_churn else 75,
                "peak_viewing_hour": 20,
                "acquisition_channel": ["Organic", "Referral", "Paid Search"][i % 3],
                "acquisition_campaign_type": "Welcome",
                "ad_spend_eur": 12.0,
                "ctr": 0.05,
                "conversion_rate": 0.12,
                "roas": 2.4,
                "promo_discount_pct": 10.0,
                "promo_discount_applied": "No",
                "loyalty_points": float(100 + i * 15),
                "support_tickets_raised": int(3 if is_churn else 0),
                "satisfaction_score": 2.5 if is_churn else 8.2,
                "churn": is_churn,
                "casino_share_ratio": 0.75 if (i % 5 == 0) else 0.15,
            }
        )

    df = pd.DataFrame(rows)
    dups = df.iloc[:12].copy()
    dups["user_id"] = [f"P{9000+j}" for j in range(12)]
    pd.concat([df, dups], ignore_index=True).to_csv(path, index=False)


class Day4JobsAndMLTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "day4.db"
        self.csv_path = self.root / "synthetic_players.csv"
        self.models_dir = self.root / "models"
        _build_synthetic_players_csv(self.csv_path)

        init_database(f"sqlite:///{self.db_path}")
        seed_default_users(self.db_path)

        self.scraper = _TwoSpeedFakeScraper("plateforme-bet-1")
        self.app = create_app(
            database_url=f"sqlite:///{self.db_path}",
            scraper_override=self.scraper,
            dataset_path_override=self.csv_path,
            models_dir_override=self.models_dir,
            enable_scheduler=False,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _login(self, tenant_slug: str, email: str, password: str) -> str:
        status, body = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/api/v1/auth/login",
                {"tenant_slug": tenant_slug, "email": email, "password": password},
            )
        )
        self.assertEqual(status, 200)
        return body["access_token"]

    def test_async_scrape_job_202_and_tenant_isolation(self) -> None:
        prime_token = self._login("plateforme-bet-1", "manager@bet-platform-1.local", "BetPlat1#2026")
        wanda_token = self._login("plateforme-bet-2", "manager@bet-platform-2.local", "BetPlat2#2026")

        status, body = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/api/v1/workspace/plateforme-bet-1/scrape?mode=fast&async=true",
                extra_headers={"authorization": f"Bearer {prime_token}"},
            )
        )
        self.assertEqual(status, 202)
        job_id = body["job_id"]
        self.assertEqual(body["mode"], "fast")

        final_job = None
        for _ in range(30):
            st, job_body = asyncio.run(
                _asgi_request(
                    self.app,
                    "GET",
                    f"/api/v1/workspace/plateforme-bet-1/scrape/jobs/{job_id}",
                    extra_headers={"authorization": f"Bearer {prime_token}"},
                )
            )
            self.assertEqual(st, 200)
            if job_body["status"] in {"done", "failed"}:
                final_job = job_body
                break
            time.sleep(0.05)

        self.assertIsNotNone(final_job)
        self.assertEqual(final_job["status"], "done")
        self.assertEqual(final_job["stored_counts"]["matches"], 1)
        self.assertIn("fast", self.scraper.calls)

        st_forbidden, _ = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                f"/api/v1/workspace/plateforme-bet-1/scrape/jobs/{job_id}",
                extra_headers={"authorization": f"Bearer {wanda_token}"},
            )
        )
        self.assertEqual(st_forbidden, 403)

    def test_v2_ml_training_usd_rg_exclusion_and_isolation(self) -> None:
        prime_token = self._login("plateforme-bet-1", "manager@bet-platform-1.local", "BetPlat1#2026")
        wanda_token = self._login("plateforme-bet-2", "manager@bet-platform-2.local", "BetPlat2#2026")

        st, train_res = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/api/v1/workspace/plateforme-bet-1/churn/train",
                extra_headers={"authorization": f"Bearer {prime_token}"},
            )
        )
        self.assertEqual(st, 200)
        self.assertEqual(train_res["scored_players_count"], 172)
        self.assertEqual(train_res["metrics"]["currency"], "USD")
        self.assertEqual(train_res["metrics"]["eur_to_usd_rate"], EUR_TO_USD)
        self.assertGreater(train_res["metrics"]["monthly_ggr_at_risk_usd"], 0.0)
        self.assertGreater(train_res["metrics"]["monthly_stake_at_risk_usd"], 0.0)
        self.assertEqual(train_res["metrics"]["dataset"]["duplicates_excluded_from_eval"], 12)
        self.assertIn("overfit_gap_auc", train_res["metrics"]["champion_metrics"])
        self.assertIn("calibrated_threshold", train_res["metrics"]["champion_metrics"])

        st_sum, summary = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                "/api/v1/workspace/plateforme-bet-1/churn/summary",
                extra_headers={"authorization": f"Bearer {prime_token}"},
            )
        )
        self.assertEqual(st_sum, 200)
        self.assertTrue(summary["has_model"])
        self.assertEqual(len(summary["by_persona"]), 4)
        self.assertGreater(summary["totals"]["excluded_rg"], 0)

        st_tgt, tgt = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                "/api/v1/workspace/plateforme-bet-1/churn/targets?limit=50",
                extra_headers={"authorization": f"Bearer {prime_token}"},
            )
        )
        self.assertEqual(st_tgt, 200)
        self.assertTrue(tgt["exclude_rg"])
        self.assertTrue(all(not p["responsible_gambling_flag"] for p in tgt["targets"]))
        self.assertTrue(len(tgt["targets"][0]["top_reasons"]) >= 1)

        st_wanda_sum, wanda_sum = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                "/api/v1/workspace/plateforme-bet-2/churn/summary",
                extra_headers={"authorization": f"Bearer {wanda_token}"},
            )
        )
        self.assertEqual(st_wanda_sum, 200)
        self.assertFalse(wanda_sum["has_model"])

        st_cross, _ = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                "/api/v1/workspace/plateforme-bet-1/churn/targets",
                extra_headers={"authorization": f"Bearer {wanda_token}"},
            )
        )
        self.assertEqual(st_cross, 403)

    def test_per_tenant_dataset_isolation_and_csv_import(self) -> None:
        with self.assertRaises(Exception):
            resolve_tenant_dataset_path("plateforme-bet-nonconfig")

        app_strict = create_app(
            database_url=f"sqlite:///{self.db_path}",
            models_dir_override=self.models_dir,
            enable_scheduler=False,
        )
        wanda_token = self._login("plateforme-bet-2", "manager@bet-platform-2.local", "BetPlat2#2026")

        # Import invalide refusé (400)
        st_bad_csv, _ = asyncio.run(
            _asgi_request(
                app_strict,
                "POST",
                "/api/v1/workspace/plateforme-bet-2/players/import",
                {"csv_content": "user_id,age\nW1,30\n"},
                extra_headers={"authorization": f"Bearer {wanda_token}"},
            )
        )
        self.assertEqual(st_bad_csv, 400)

        # Plafond 10 Mo appliqué (413 Payload Too Large)
        oversized = "x" * (10 * 1024 * 1024 + 64)
        st_413, _ = asyncio.run(
            _asgi_request(
                app_strict,
                "POST",
                "/api/v1/workspace/plateforme-bet-2/players/import",
                {"csv_content": oversized},
                extra_headers={"authorization": f"Bearer {wanda_token}"},
            )
        )
        self.assertEqual(st_413, 413)

        # Import valide accepté puis nettoyé
        csv_text = self.csv_path.read_text(encoding="utf-8")
        st_ok, imp_res = asyncio.run(
            _asgi_request(
                app_strict,
                "POST",
                "/api/v1/workspace/plateforme-bet-2/players/import",
                {"csv_content": csv_text},
                extra_headers={"authorization": f"Bearer {wanda_token}"},
            )
        )
        self.assertEqual(st_ok, 200)
        self.assertEqual(imp_res["tenant_slug"], "plateforme-bet-2")
        self.assertEqual(imp_res["rows_imported"], 172)

        uploaded = Path(imp_res["dataset_path"])
        try:
            self.assertTrue(uploaded.exists())
        finally:
            if uploaded.exists():
                uploaded.unlink()

    def test_legal_sports_feed_fastapi_docs_and_crash_recovery(self) -> None:
        def _fake_odds_api(url: str, params: dict):
            assert "markets" in params
            return [
                {
                    "id": "odds_ev_1",
                    "sport_title": "Premier League",
                    "home_team": "Chelsea",
                    "away_team": "Arsenal",
                    "commence_time": "2026-12-12T17:30:00Z",
                    "bookmakers": [
                        {
                            "markets": [
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "Chelsea", "price": 2.40},
                                        {"name": "Draw", "price": 3.30},
                                        {"name": "Arsenal", "price": 2.85},
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]

        adapter = LegalSportsFeedAdapter(tenant_slug="plateforme-bet-1", api_key="demo-key", fetcher=_fake_odds_api)
        batch = adapter.collect_live_fast()
        self.assertEqual(len(batch.matches), 1)
        self.assertEqual(batch.matches[0].odd_1, 2.40)

        st_docs, openapi = asyncio.run(_asgi_request(self.app, "GET", "/openapi.json"))
        self.assertEqual(st_docs, 200)
        self.assertIn("/api/v1/auth/logout", openapi["paths"])

        with get_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO scrape_jobs (id, tenant_id, mode, status) VALUES ('job_crash_1', 'ten_primebet_zw', 'fast', 'running')"
            )
            conn.commit()
        self.assertEqual(recover_interrupted_jobs(self.db_path), 1)

        admin_token = self._login("plateforme-bet-1", "admin@bet-group.local", "AdminPass#2026")
        st_adm, ctx = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                "/api/v1/workspace/plateforme-bet-1/context",
                extra_headers={"authorization": f"Bearer {admin_token}"},
            )
        )
        self.assertEqual(st_adm, 200)
        self.assertEqual(ctx["tenant"]["slug"], "plateforme-bet-1")

    def test_login_rate_limit_blocks_brute_force(self) -> None:
        LOGIN_RATE_LIMITER.reset("127.0.0.1:bruteforce@bet-platform-1.local")
        for _ in range(10):
            st, _ = asyncio.run(
                _asgi_request(
                    self.app,
                    "POST",
                    "/api/v1/auth/login",
                    {
                        "tenant_slug": "plateforme-bet-1",
                        "email": "bruteforce@bet-platform-1.local",
                        "password": "WrongPassword",
                    },
                )
            )
            self.assertEqual(st, 401)
        st_blocked, body_blocked = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/api/v1/auth/login",
                {
                    "tenant_slug": "plateforme-bet-1",
                    "email": "bruteforce@bet-platform-1.local",
                    "password": "WrongPassword",
                },
            )
        )
        self.assertEqual(st_blocked, 429)
        self.assertIn("tentatives", body_blocked["detail"])
        LOGIN_RATE_LIMITER.reset("127.0.0.1:bruteforce@bet-platform-1.local")


if __name__ == "__main__":
    unittest.main()
