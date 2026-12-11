"""Tests Jour 5 : IA Stratège V2, SMS adaptable, export PDF, Excel (.xlsx) et E-mails."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.ai.schemas import (
    CampaignKPIs,
    MarketingBriefV2,
    MatchRecommendation,
    SmsCampaignDraft,
)
from app.collector.base import BasePlatformScraper, MatchRecord, ScrapeBatch
from app.db.database import init_database
from app.main import create_app
from app.services.auth_service import seed_default_users
from tests.test_day4_jobs_and_ml import _build_synthetic_players_csv


class _FakeLegalScraper(BasePlatformScraper):
    def collect_all(self) -> ScrapeBatch:
        return ScrapeBatch(
            matches=[
                MatchRecord(
                    external_match_id="epl_101",
                    competition="Premier League",
                    home_team="Arsenal",
                    away_team="Liverpool",
                    kickoff_at_utc="2026-12-12T17:30:00Z",
                    match_status="upcoming",
                    odd_1=2.20,
                    odd_x=3.40,
                    odd_2=3.05,
                )
            ]
        )


def _fake_strategy_generator(
    user_prompt: str,
    system_prompt: str,
    response_schema: type[MarketingBriefV2],
    use_prod_fallback: bool,
) -> tuple[MarketingBriefV2, str]:
    assert "<sports_market_data>" in user_prompt
    brief = MarketingBriefV2(
        brief_title="Plan Rétention Premier League — Parieurs Volatils",
        brand_name="Primebet Zimbabwe",
        target_segment="Parieurs Sportifs Volatils (À Fidéliser)",
        eligible_critical_players=12,
        responsible_gambling_excluded_count=27,
        recommended_lever="Réactivation Match Phare & Rétention",
        campaign_objective="Récupérer les parieurs sportifs dormants avant Arsenal vs Liverpool.",
        mechanics=["Cibler uniquement les profils hors RG", "Suivre les échecs EcoCash avant envoi"],
        local_payment_integration=["EcoCash", "OneMoney", "InnBucks"],
        operational_instructions=["Exporter le fichier Excel cible", "Adapter la promo puis envoyer"],
        compliance_guardrails=["Exclure 100% des joueurs marqués Jeu Responsable"],
        featured_matches=[
            MatchRecommendation(
                match_label="Arsenal vs Liverpool",
                competition="Premier League",
                kickoff_time_utc="2026-12-12T17:30:00Z",
                suggested_odds_angle="1: 2.20 / X: 3.40 / 2: 3.05",
                campaign_hook="Affiche majeure du week-end",
            )
        ],
        sms_draft=SmsCampaignDraft(
            sms_text=(
                "Primebet: Ne ratez pas Arsenal vs Liverpool samedi ! "
                "[Ajouter promo/offre dispo sur la plateforme si nécessaire] "
                "Jouez sur https://primebet.co.zw (Jeu responsable 18+)"
            ),
            target_url="https://primebet.co.zw",
            featured_match="Arsenal vs Liverpool",
        ),
        kpis=CampaignKPIs(
            primary_metric="Taux de réactivation sous 14 jours",
            target_horizon_days=14,
            success_criteria=["+10% de reprises sans hausse d'échecs paiement"],
        ),
    )
    return brief, "mock-gemini-v2"


class Day5AIStrategistExportsAndEmailTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "day5.db"
        self.csv_path = self.root / "players.csv"
        self.models_dir = self.root / "models"
        self.exports_dir = self.root / "exports"
        _build_synthetic_players_csv(self.csv_path, n_unique=120)

        init_database(f"sqlite:///{self.db_path}")
        seed_default_users(self.db_path)

        self.app = create_app(
            database_url=f"sqlite:///{self.db_path}",
            scraper_override=_FakeLegalScraper("primebet"),
            dataset_path_override=self.csv_path,
            models_dir_override=self.models_dir,
            strategy_generator_override=_fake_strategy_generator,
            exports_dir_override=self.exports_dir,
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

    def test_campaign_pdf_excel_and_email_dry_run_end_to_end(self) -> None:
        pb_token = self._login("primebet", "foster@primebet.co.zw", "Primebet#2026")
        wb_token = self._login("wandabet", "ops@wandabet.com", "Wandabet#2026")
        hdr_pb = {"Authorization": f"Bearer {pb_token}"}
        hdr_wb = {"Authorization": f"Bearer {wb_token}"}

        # 1. Entraînement ML pour avoir segments & scores
        res_tr = self.client.post("/api/v1/workspace/primebet/churn/train", headers=hdr_pb)
        self.assertEqual(res_tr.status_code, 200)

        # 2. Génération IA Stratège + SMS + PDF + Excel
        res_gen = self.client.post(
            "/api/v1/workspace/primebet/campaigns/generate",
            json={"target_persona": "Parieurs Sportifs Volatils (À Fidéliser)"},
            headers=hdr_pb,
        )
        self.assertEqual(res_gen.status_code, 200)
        cmp_res = res_gen.json()
        cmp_id = cmp_res["campaign_id"]
        self.assertIn("[Ajouter promo/offre", cmp_res["brief"]["sms_draft"]["sms_text"])
        self.assertTrue(Path(cmp_res["pdf_path"]).exists())
        self.assertTrue(Path(cmp_res["excel_path"]).exists())

        # 3. Téléchargement PDF & Excel + blocage cross-tenant (403)
        res_pdf = self.client.get(f"/api/v1/workspace/primebet/campaigns/{cmp_id}/pdf", headers=hdr_pb)
        self.assertEqual(res_pdf.status_code, 200)
        self.assertTrue(res_pdf.content.startswith(b"%PDF"))

        res_xls = self.client.get(f"/api/v1/workspace/primebet/campaigns/{cmp_id}/excel", headers=hdr_pb)
        self.assertEqual(res_xls.status_code, 200)
        self.assertTrue(res_xls.content.startswith(b"PK"))

        res_cross = self.client.get(f"/api/v1/workspace/primebet/campaigns/{cmp_id}/pdf", headers=hdr_wb)
        self.assertEqual(res_cross.status_code, 403)

        # 4. Planification & envoi E-mail (dry_run_eml sans SMTP prod)
        res_sch = self.client.post(
            "/api/v1/workspace/primebet/email-schedules",
            json={"recipient_email": "crm@primebet.co.zw", "frequency": "weekly"},
            headers=hdr_pb,
        )
        self.assertEqual(res_sch.status_code, 201)
        self.assertEqual(res_sch.json()["frequency"], "weekly")

        res_send = self.client.post(
            "/api/v1/workspace/primebet/email-schedules/send-now",
            json={},
            headers=hdr_pb,
        )
        self.assertEqual(res_send.status_code, 200)
        send_res = res_send.json()
        self.assertEqual(send_res["status"], "dry_run_eml")
        self.assertEqual(len(send_res["attachments"]), 2)
        eml_file = Path(send_res["eml_path"])
        self.assertTrue(eml_file.exists())
        eml_text = eml_file.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("Primebet Zimbabwe", eml_text)


if __name__ == "__main__":
    unittest.main()
