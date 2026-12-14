"""Tests Jour 6 : démonstrateur ML temporel 21j -> 21j sans fuite ni chevauchement joueur."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.db.database import init_database
from app.main import create_app
from app.services.auth_service import seed_default_users
from tests.test_day4_jobs_and_ml import _build_synthetic_players_csv


class Day6TemporalChurnTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "day6.db"
        self.csv_path = self.root / "players.csv"
        self.models_dir = self.root / "models"
        _build_synthetic_players_csv(self.csv_path, n_unique=120)

        init_database(f"sqlite:///{self.db_path}")
        seed_default_users(self.db_path)

        self.app = create_app(
            database_url=f"sqlite:///{self.db_path}",
            dataset_path_override=self.csv_path,
            models_dir_override=self.models_dir,
            enable_scheduler=False,
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self._tmp.cleanup()

    def _login(self, slug: str, email: str, pwd: str) -> str:
        resp = self.client.post(
            "/api/v1/auth/login",
            json={"tenant_slug": slug, "email": email, "password": pwd},
        )
        self.assertEqual(resp.status_code, 200)
        return resp.json()["access_token"]

    def test_temporal_21d_training_summary_and_isolation(self) -> None:
        pb_token = self._login("plateforme-bet-1", "manager@bet-platform-1.local", "BetPlat1#2026")
        wb_token = self._login("plateforme-bet-2", "manager@bet-platform-2.local", "BetPlat2#2026")
        hdr_pb = {"Authorization": f"Bearer {pb_token}"}
        hdr_wb = {"Authorization": f"Bearer {wb_token}"}

        res_tr = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/churn/temporal/train?n_players=100",
            headers=hdr_pb,
        )
        self.assertEqual(res_tr.status_code, 200)
        body = res_tr.json()
        self.assertEqual(body["window_days"], 21)
        self.assertEqual(body["horizon_days"], 21)
        self.assertGreater(body["events_inserted"], 500)
        self.assertTrue(body["metrics"]["is_simulated_demo"])
        self.assertEqual(body["metrics"]["embargo_days"], 21)
        self.assertTrue(body["metrics"]["zero_player_overlap"])
        self.assertIn("HistGradientBoostingTemporal", body["metrics"]["benchmark"])
        self.assertIn("LogisticRegressionTemporal", body["metrics"]["benchmark"])
        self.assertGreaterEqual(len(body["alerts_sample"]), 1)

        res_sum = self.client.get(
            "/api/v1/workspace/plateforme-bet-1/churn/temporal/summary",
            headers=hdr_pb,
        )
        self.assertEqual(res_sum.status_code, 200)
        s_body = res_sum.json()
        self.assertTrue(s_body["has_temporal_model"])
        self.assertEqual(s_body["events_count"], body["events_inserted"])
        self.assertGreaterEqual(len(s_body["alerts"]), 1)

        # Plateforme Bet 2 reste isolée : aucun modèle temporel ni accès Bet 1
        res_wb = self.client.get(
            "/api/v1/workspace/plateforme-bet-2/churn/temporal/summary",
            headers=hdr_wb,
        )
        self.assertEqual(res_wb.status_code, 200)
        self.assertFalse(res_wb.json()["has_temporal_model"])

        res_cross = self.client.get(
            "/api/v1/workspace/plateforme-bet-1/churn/temporal/summary",
            headers=hdr_wb,
        )
        self.assertEqual(res_cross.status_code, 403)


if __name__ == "__main__":
    unittest.main()
