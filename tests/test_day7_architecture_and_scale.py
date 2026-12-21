"""Tests Jour 7 : architecture modulaire (app/ml, app/routers) et briques de scalabilité."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.state_backend import DistributedRateLimiter, SharedCache
from app.main import create_app
from app.ml.churn_engine import (
    CHURN_FEATURES,
    EUR_TO_USD,
    LEAKAGE_AND_EXCLUDED_COLS,
    prepare_usd_dataframe,
    train_and_score_tenant_churn,
)
from app.ml.explainability import assign_risk_level, estimate_horizon
from app.ml.models import compute_top_decile_lift
from app.ml.segmentation import assign_persona_names
from tests.test_day4_jobs_and_ml import _build_synthetic_players_csv


class TestDay7ArchitectureAndScale(unittest.TestCase):
    def test_shared_cache_and_rate_limiter_local_fallback(self) -> None:
        cache = SharedCache(redis_url="")
        self.assertEqual(cache.backend_name, "memory")
        cache.set_json("k1", {"ok": True}, ttl_seconds=60)
        val, is_fresh = cache.get_json("k1")
        self.assertEqual(val, {"ok": True})
        self.assertTrue(is_fresh)
        cache.delete("k1")
        self.assertEqual(cache.get_json("k1"), (None, False))

        limiter = DistributedRateLimiter(max_failures=2, window_seconds=60, redis_url="")
        self.assertFalse(limiter.is_blocked("ip:u"))
        limiter.record_failure("ip:u")
        self.assertFalse(limiter.is_blocked("ip:u"))
        limiter.record_failure("ip:u")
        self.assertTrue(limiter.is_blocked("ip:u"))
        limiter.reset("ip:u")
        self.assertFalse(limiter.is_blocked("ip:u"))

    def test_ml_split_exports_and_pipeline_parity(self) -> None:
        self.assertEqual(EUR_TO_USD, 1.08)
        self.assertIn("responsible_gambling_flag", LEAKAGE_AND_EXCLUDED_COLS)
        self.assertTrue(callable(prepare_usd_dataframe))
        self.assertTrue(callable(assign_persona_names))
        self.assertTrue(callable(compute_top_decile_lift))
        self.assertEqual(estimate_horizon(80.0, 15.0), "Urgent (0-7j estimés)")
        self.assertEqual(list(assign_risk_level([20.0, 55.0, 85.0])), ["Faible", "Modéré", "Critique"])
        self.assertGreater(len(CHURN_FEATURES), 20)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            csv_path = root / "players.csv"
            _build_synthetic_players_csv(csv_path, n_unique=120)
            result = train_and_score_tenant_churn(csv_path, root / "models", "plateforme-bet-1")
            self.assertIn("metrics", result)
            self.assertIn("player_scores", result)
            self.assertTrue(Path(result["artifact_path"]).exists())

    def test_all_core_routes_preserved_after_router_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'routes.db').as_posix()}"
            asgi_app = create_app(database_url=db_url, enable_scheduler=False)
            route_paths = set(asgi_app.openapi()["paths"].keys())
            expected = {
                "/health",
                "/api/v1/tenants",
                "/api/v1/tenants/{slug}",
                "/api/v1/auth/login",
                "/api/v1/auth/me",
                "/api/v1/auth/logout",
                "/api/v1/workspace/{slug}/context",
                "/api/v1/workspace/{slug}/scrape",
                "/api/v1/workspace/{slug}/scrape/jobs",
                "/api/v1/workspace/{slug}/scrape/jobs/{job_id}",
                "/api/v1/workspace/{slug}/market",
                "/api/v1/workspace/{slug}/market/sports",
                "/api/v1/workspace/{slug}/players/import",
                "/api/v1/workspace/{slug}/churn/train",
                "/api/v1/workspace/{slug}/churn/summary",
                "/api/v1/workspace/{slug}/churn/targets",
                "/api/v1/workspace/{slug}/churn/targets/export",
                "/api/v1/workspace/{slug}/churn/temporal/train",
                "/api/v1/workspace/{slug}/churn/temporal/summary",
                "/api/v1/workspace/{slug}/campaigns/generate",
                "/api/v1/workspace/{slug}/campaigns",
                "/api/v1/workspace/{slug}/campaigns/{campaign_id}/sms",
                "/api/v1/workspace/{slug}/campaigns/{campaign_id}/pdf",
                "/api/v1/workspace/{slug}/campaigns/{campaign_id}/excel",
                "/api/v1/workspace/{slug}/email-schedules",
                "/api/v1/workspace/{slug}/email-schedules/{schedule_id}",
                "/api/v1/workspace/{slug}/email-schedules/send-now",
                "/api/v1/workspace/{slug}/email-schedules/eml/{filename}",
            }
            self.assertTrue(expected.issubset(route_paths))


if __name__ == "__main__":
    unittest.main()
