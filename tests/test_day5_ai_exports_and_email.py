"""Tests Jour 5 : IA Stratège V2, garde-fous SQL/SMS, export PDF/Excel et E-mails multi-destinataires."""

from __future__ import annotations

import io
import smtplib
import tempfile
import unittest
import zipfile
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.ai.schemas import (
    CampaignKPIs,
    MarketingBriefV2,
    MatchRecommendation,
    SmsCampaignDraft,
)
from app.collector.base import BasePlatformScraper, MatchRecord, ScrapeBatch
from app.core.config import Settings
from app.db.database import init_database
from app.main import create_app
from app.services.auth_service import seed_default_users
from app.services.collector_service import CollectorError
from app.services.email_service import _send_via_smtp, run_due_email_schedules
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
                ),
                MatchRecord(
                    external_match_id="ucl_202",
                    competition="UEFA Champions League",
                    home_team="Real Madrid",
                    away_team="PSG",
                    kickoff_at_utc="2026-12-20T20:00:00Z",
                    match_status="upcoming",
                    odd_1=2.05,
                    odd_x=3.50,
                    odd_2=3.35,
                ),
            ]
        )


def _hallucinating_strategy_generator(
    user_prompt: str,
    system_prompt: str,
    response_schema: type[MarketingBriefV2],
    use_prod_fallback: bool,
) -> tuple[MarketingBriefV2, str]:
    """Simule une IA qui hallucine de mauvais compteurs et oublie la balise promo SMS."""
    assert "<sports_market_data>" in user_prompt
    brief = MarketingBriefV2(
        brief_title="Plan Rétention Premier League — Parieurs Volatils",
        brand_name="MauvaiseMarqueHallucinee",
        target_segment="Parieurs Sportifs Volatils (À Fidéliser)",
        eligible_critical_players=9999,
        responsible_gambling_excluded_count=8888,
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
            sms_text="Ne ratez pas Arsenal vs Liverpool samedi sur https://bet-platform-1.local",
            target_url="https://bet-platform-1.local",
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

        self.test_settings = Settings(smtp_host="", smtp_user="", smtp_password="", smtp_from="")
        self.app = create_app(
            database_url=f"sqlite:///{self.db_path}",
            scraper_override=_FakeLegalScraper("plateforme-bet-1"),
            dataset_path_override=self.csv_path,
            models_dir_override=self.models_dir,
            strategy_generator_override=_hallucinating_strategy_generator,
            exports_dir_override=self.exports_dir,
            enable_scheduler=False,
            settings_override=self.test_settings,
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

    def test_campaign_guardrails_pdf_excel_and_multi_recipient_emails(self) -> None:
        pb_token = self._login("plateforme-bet-1", "manager@bet-platform-1.local", "BetPlat1#2026")
        wb_token = self._login("plateforme-bet-2", "manager@bet-platform-2.local", "BetPlat2#2026")
        hdr_pb = {"Authorization": f"Bearer {pb_token}"}
        hdr_wb = {"Authorization": f"Bearer {wb_token}"}

        # 1. Entraînement ML pour avoir segments & scores
        res_tr = self.client.post("/api/v1/workspace/plateforme-bet-1/churn/train", headers=hdr_pb)
        self.assertEqual(res_tr.status_code, 200)

        # 2. Génération IA Stratège + vérif garde-fous post-LLM
        res_gen = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/campaigns/generate",
            json={"target_persona": "Parieurs Sportifs Volatils (À Fidéliser)"},
            headers=hdr_pb,
        )
        self.assertEqual(res_gen.status_code, 200)
        cmp_res = res_gen.json()
        cmp_id = cmp_res["campaign_id"]

        # Les compteurs SQL réels ont écrasé les hallucinations 9999 / 8888 / MauvaiseMarqueHallucinee
        self.assertEqual(cmp_res["brief"]["brand_name"], "Plateforme Bet 1")
        self.assertNotEqual(cmp_res["brief"]["eligible_critical_players"], 9999)
        self.assertEqual(cmp_res["brief"]["responsible_gambling_excluded_count"], 22)
        self.assertIn("promo", cmp_res["brief"]["sms_draft"]["sms_text"].lower())
        self.assertIn("gsm_segments", cmp_res["sms_meta"])
        self.assertTrue(Path(cmp_res["pdf_path"]).exists())
        self.assertTrue(Path(cmp_res["excel_path"]).exists())
        self.assertTrue(Path(cmp_res["poster_path"]).exists())

        # 3. Téléchargement PDF, Excel & Affiche PNG + blocage cross-tenant (403)
        res_pdf = self.client.get(f"/api/v1/workspace/plateforme-bet-1/campaigns/{cmp_id}/pdf", headers=hdr_pb)
        self.assertEqual(res_pdf.status_code, 200)
        self.assertTrue(res_pdf.content.startswith(b"%PDF"))

        res_xls = self.client.get(f"/api/v1/workspace/plateforme-bet-1/campaigns/{cmp_id}/excel", headers=hdr_pb)
        self.assertEqual(res_xls.status_code, 200)
        self.assertTrue(res_xls.content.startswith(b"PK"))

        res_poster = self.client.get(f"/api/v1/workspace/plateforme-bet-1/campaigns/{cmp_id}/poster", headers=hdr_pb)
        self.assertEqual(res_poster.status_code, 200)
        self.assertTrue(res_poster.content.startswith(b"\x89PNG"))

        res_cross = self.client.get(f"/api/v1/workspace/plateforme-bet-1/campaigns/{cmp_id}/pdf", headers=hdr_wb)
        self.assertEqual(res_cross.status_code, 403)
        res_poster_cross = self.client.get(f"/api/v1/workspace/plateforme-bet-1/campaigns/{cmp_id}/poster", headers=hdr_wb)
        self.assertEqual(res_poster_cross.status_code, 403)

        # 4. Multi-destinataires + respect strict des drapeaux include_pdf / include_excel
        r1 = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/email-schedules",
            json={"recipient_email": "crm1@bet-platform-1.local", "frequency": "daily", "include_pdf": True, "include_excel": True},
            headers=hdr_pb,
        )
        self.assertEqual(r1.status_code, 201)

        r2 = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/email-schedules",
            json={"recipient_email": "crm2@bet-platform-1.local", "frequency": "weekly", "include_pdf": False, "include_excel": True},
            headers=hdr_pb,
        )
        self.assertEqual(r2.status_code, 201)

        # Doublon interdit (409)
        r_dup = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/email-schedules",
            json={"recipient_email": "CRM2@bet-platform-1.local", "frequency": "daily", "include_pdf": True, "include_excel": True},
            headers=hdr_pb,
        )
        self.assertEqual(r_dup.status_code, 409)

        # Le scheduler automatique trouve et exécute les 2 planifications échues
        due_runs = run_due_email_schedules(
            self.db_path,
            settings=self.test_settings,
            exports_root=self.exports_dir,
        )
        self.assertEqual(len(due_runs), 2)

        by_email = {d["recipient_email"]: d for d in due_runs}
        self.assertEqual(len(by_email["crm1@bet-platform-1.local"]["attachments"]), 3)
        self.assertTrue(any(f.endswith(".pdf") for f in by_email["crm1@bet-platform-1.local"]["attachments"]))
        self.assertTrue(any(f.endswith(".xlsx") for f in by_email["crm1@bet-platform-1.local"]["attachments"]))
        self.assertTrue(any(f.endswith(".png") for f in by_email["crm1@bet-platform-1.local"]["attachments"]))
        self.assertEqual(len(by_email["crm2@bet-platform-1.local"]["attachments"]), 2)
        self.assertTrue(any(f.endswith(".xlsx") for f in by_email["crm2@bet-platform-1.local"]["attachments"]))
        self.assertTrue(any(f.endswith(".png") for f in by_email["crm2@bet-platform-1.local"]["attachments"]))

        # Un second passage immédiat n'envoie rien (car last_sent_at_utc vient d'être mis à jour)
        self.assertEqual(
            run_due_email_schedules(
                self.db_path,
                settings=self.test_settings,
                exports_root=self.exports_dir,
            ),
            [],
        )

        # send-now manuel touche bien les 2 destinataires actifs (plus de LIMIT 1) et aligne mode/status/eml_filename
        res_send = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/email-schedules/send-now",
            json={},
            headers=hdr_pb,
        )
        self.assertEqual(res_send.status_code, 200)
        send_res = res_send.json()
        self.assertEqual(send_res["sent_count"], 2)
        self.assertEqual(send_res["mode"], "dry_run_eml")
        self.assertEqual(send_res["status"], "dry_run_eml")
        self.assertTrue(send_res["eml_filename"].endswith(".eml"))
        eml_text = Path(send_res["eml_path"]).read_text(encoding="utf-8", errors="ignore")
        self.assertIn("Plateforme Bet 1", eml_text)

        # Téléchargement sécurisé de l'aperçu .eml + blocage cross-tenant (403)
        res_eml = self.client.get(
            f"/api/v1/workspace/plateforme-bet-1/email-schedules/eml/{send_res['eml_filename']}",
            headers=hdr_pb,
        )
        self.assertEqual(res_eml.status_code, 200)
        res_eml_cross = self.client.get(
            f"/api/v1/workspace/plateforme-bet-1/email-schedules/eml/{send_res['eml_filename']}",
            headers=hdr_wb,
        )
        self.assertEqual(res_eml_cross.status_code, 403)

        # Edition SMS longue (360 chars) met bien à jour le PDF sans erreur silencieuse
        long_sms = ("Offre speciale match Arsenal vs Liverpool sur votre plateforme : profitez-en ce soir ! " * 4)[:360]
        res_patch = self.client.patch(
            f"/api/v1/workspace/plateforme-bet-1/campaigns/{cmp_id}/sms",
            json={"sms_text": long_sms},
            headers=hdr_pb,
        )
        self.assertEqual(res_patch.status_code, 200)
        self.assertTrue(res_patch.json()["pdf_updated"])

        # L'Excel ne contient plus le mot technique GGR
        with zipfile.ZipFile(cmp_res["excel_path"], "r") as zf:
            shared = zf.read("xl/sharedStrings.xml").decode("utf-8", errors="ignore")
        self.assertNotIn("GGR", shared)

    def test_summary_synergy_all_personas_risk_scope_and_featured_match(self) -> None:
        pb_token = self._login("plateforme-bet-1", "manager@bet-platform-1.local", "BetPlat1#2026")
        hdr_pb = {"Authorization": f"Bearer {pb_token}"}

        # Injecte 350 joueurs pour dépasser l'ancien plafond caché de 200 cibles
        big_csv = self.root / "big_players.csv"
        _build_synthetic_players_csv(big_csv, n_unique=350)
        res_imp = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/players/import",
            json={"csv_content": big_csv.read_text(encoding="utf-8")},
            headers=hdr_pb,
        )
        self.assertEqual(res_imp.status_code, 200)
        self.assertEqual(self.client.post("/api/v1/workspace/plateforme-bet-1/churn/train", headers=hdr_pb).status_code, 200)

        # Vérifie que by_persona exclut les joueurs RG exactement comme /churn/targets
        sum_res = self.client.get("/api/v1/workspace/plateforme-bet-1/churn/summary", headers=hdr_pb)
        self.assertEqual(sum_res.status_code, 200)
        by_persona = sum_res.json()["by_persona"]
        total_crit_non_rg = sum(p["critical_count"] for p in by_persona)
        total_mod_non_rg = sum(p["moderate_count"] for p in by_persona)

        tgt_crit = self.client.get(
            "/api/v1/workspace/plateforme-bet-1/churn/targets?exclude_rg=true&risk_level=Critique&limit=1",
            headers=hdr_pb,
        ).json()
        tgt_mod = self.client.get(
            "/api/v1/workspace/plateforme-bet-1/churn/targets?exclude_rg=true&risk_level=Mod%C3%A9r%C3%A9&limit=1",
            headers=hdr_pb,
        ).json()
        self.assertEqual(total_crit_non_rg, tgt_crit["total_matching"])
        self.assertEqual(total_mod_non_rg, tgt_mod["total_matching"])

        # Génère une campagne sur ALL + at_risk + match précis ucl_202
        res_gen = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/campaigns/generate",
            json={
                "target_persona": "ALL",
                "risk_scope": "at_risk",
                "featured_match_id": "ucl_202",
            },
            headers=hdr_pb,
        )
        self.assertEqual(res_gen.status_code, 200)
        data = res_gen.json()
        expected_at_risk = total_crit_non_rg + total_mod_non_rg
        self.assertGreater(expected_at_risk, 10)
        self.assertEqual(data["exported_targets_count"], expected_at_risk)
        self.assertEqual(data["brief"]["eligible_critical_players"], expected_at_risk)
        self.assertEqual(data["brief"]["target_segment"], "Tous les profils · Tous à risque")

        # Vérifie la génération bilingue EN + export PDF associé
        res_en = self.client.post(
            "/api/v1/workspace/plateforme-bet-1/campaigns/generate",
            json={
                "target_persona": "ALL",
                "risk_scope": "Critique",
                "language": "en",
                "lever": "Live flash freebet",
            },
            headers=hdr_pb,
        )
        self.assertEqual(res_en.status_code, 200)
        en_data = res_en.json()
        self.assertEqual(en_data["kpi_meta"].get("language"), "en")
        self.assertTrue(Path(en_data["pdf_path"]).exists())
        pdf_res = self.client.get(
            f"/api/v1/workspace/plateforme-bet-1/campaigns/{en_data['campaign_id']}/pdf",
            headers=hdr_pb,
        )
        self.assertEqual(pdf_res.status_code, 200)
        self.assertGreater(len(pdf_res.content), 1000)

        xlsx_res = self.client.get(
            f"/api/v1/workspace/plateforme-bet-1/campaigns/{en_data['campaign_id']}/excel",
            headers=hdr_pb,
        )
        self.assertEqual(xlsx_res.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(xlsx_res.content)) as zf_en:
            wb_xml = zf_en.read("xl/workbook.xml").decode("utf-8", errors="ignore")
            shared_en = zf_en.read("xl/sharedStrings.xml").decode("utf-8", errors="ignore")
        self.assertIn("Platform_Summary", wb_xml)
        self.assertIn("Priority_Targets", wb_xml)
        self.assertIn("Top 3 churn drivers", shared_en)
        self.assertIn("Risk Level", shared_en)
        self.assertNotIn("GGR", shared_en)

    def test_smtp_ssl_465_and_fallback_from_blocked_587(self) -> None:
        msg = EmailMessage()
        msg["Subject"] = "Test SMTP"
        msg["From"] = "sender@example.com"
        msg["To"] = "dest@example.com"
        msg.set_content("Hello")

        # 1. Port 465 : utilise SMTP_SSL directement sans appeler SMTP
        cfg_465 = Settings(
            smtp_host="smtp.gmail.com",
            smtp_port=465,
            smtp_user="sender@example.com",
            smtp_password="app-password-test",
        )
        mock_ssl_server = MagicMock()
        with (
            patch("app.services.email_service.smtplib.SMTP") as mock_smtp_cls,
            patch("app.services.email_service.smtplib.SMTP_SSL") as mock_ssl_cls,
        ):
            mock_ssl_cls.return_value.__enter__.return_value = mock_ssl_server
            _send_via_smtp(msg, cfg_465)

            mock_smtp_cls.assert_not_called()
            mock_ssl_cls.assert_called_once()
            self.assertEqual(mock_ssl_cls.call_args.args[:2], ("smtp.gmail.com", 465))
            mock_ssl_server.login.assert_called_once_with("sender@example.com", "app-password-test")
            mock_ssl_server.send_message.assert_called_once_with(msg)

        # 2. Port 587 bloqué (TimeoutError) : bascule automatique sur SMTP_SSL port 465
        cfg_587 = Settings(
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user="sender@example.com",
            smtp_password="app-password-test",
        )
        mock_ssl_fallback = MagicMock()
        with (
            patch("app.services.email_service.smtplib.SMTP", side_effect=TimeoutError("timed out")) as mock_smtp_cls,
            patch("app.services.email_service.smtplib.SMTP_SSL") as mock_ssl_cls,
        ):
            mock_ssl_cls.return_value.__enter__.return_value = mock_ssl_fallback
            _send_via_smtp(msg, cfg_587)

            mock_smtp_cls.assert_called_once()
            mock_ssl_cls.assert_called_once()
            self.assertEqual(mock_ssl_cls.call_args.args[:2], ("smtp.gmail.com", 465))
            mock_ssl_fallback.login.assert_called_once_with("sender@example.com", "app-password-test")
            mock_ssl_fallback.send_message.assert_called_once_with(msg)

        # 3. Port 587 erreur d'authentification : CollectorError 502 sans basculer vers 465
        with (
            patch(
                "app.services.email_service.smtplib.SMTP",
                side_effect=smtplib.SMTPAuthenticationError(535, b"Bad credentials"),
            ) as mock_smtp_cls,
            patch("app.services.email_service.smtplib.SMTP_SSL") as mock_ssl_cls,
        ):
            with self.assertRaises(CollectorError) as ctx:
                _send_via_smtp(msg, cfg_587)

            self.assertEqual(ctx.exception.status_code, 502)
            mock_smtp_cls.assert_called_once()
            mock_ssl_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
