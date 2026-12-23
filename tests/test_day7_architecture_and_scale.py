"""Tests Jour 7 : architecture modulaire (app/ml, app/routers) et briques de scalabilité."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.state_backend import DistributedRateLimiter, SharedCache
from app.db.database import _prepare_sql_and_params, get_connection, init_database
from app.main import create_app
from app.routers.deps import AUTH_COOKIE_NAME
from app.collector.base import BasePlatformScraper, MatchRecord, ScrapeBatch
from app.services.auth_service import seed_default_users
from app.ml.churn_engine import (
    CHURN_FEATURES,
    EUR_TO_USD,
    LEAKAGE_AND_EXCLUDED_COLS,
    _prune_old_model_artifacts,
    prepare_usd_dataframe,
    train_and_score_tenant_churn,
)
from app.ml.explainability import assign_risk_level, estimate_horizon
from app.ml.models import compute_top_decile_lift
from app.ml.segmentation import assign_persona_names
from app.services.email_service import send_tenant_campaign_email
from app.services.job_service import recover_interrupted_jobs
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
            self.assertIn("cv_roc_auc", result["metrics"]["champion_metrics"])
            self.assertTrue(
                all("cv_roc_auc" in m for m in result["metrics"]["benchmark"].values())
            )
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
                "/api/v1/workspace/{slug}/campaigns/{campaign_id}/poster",
                "/api/v1/workspace/{slug}/email-schedules",
                "/api/v1/workspace/{slug}/email-schedules/{schedule_id}",
                "/api/v1/workspace/{slug}/email-schedules/send-now",
                "/api/v1/workspace/{slug}/email-schedules/eml/{filename}",
            }
            self.assertTrue(expected.issubset(route_paths))

    def test_sql_literal_question_mark_preserved(self) -> None:
        sql = "SELECT * FROM matches WHERE match_url = 'https://example.com?a=1' AND tenant_id = ? AND note <> 'ok?'"
        bound_sql, params = _prepare_sql_and_params(sql, ("ten_primebet_zw",))
        self.assertEqual(
            bound_sql,
            "SELECT * FROM matches WHERE match_url = 'https://example.com?a=1' AND tenant_id = :p0 AND note <> 'ok?'",
        )
        self.assertEqual(params, {"p0": "ten_primebet_zw"})

    def test_recover_interrupted_jobs_respects_stale_minutes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'jobs.db').as_posix()}"
            init_database(db_url)
            now = datetime.now(timezone.utc)
            stale_iso = (now - timedelta(minutes=30)).isoformat()
            fresh_iso = (now - timedelta(minutes=2)).isoformat()
            with get_connection(db_url) as conn:
                conn.execute(
                    "INSERT INTO scrape_jobs (id, tenant_id, mode, status, started_at_utc) VALUES (?, ?, ?, ?, ?)",
                    ("job_stale", "ten_primebet_zw", "fast", "running", stale_iso),
                )
                conn.execute(
                    "INSERT INTO scrape_jobs (id, tenant_id, mode, status, started_at_utc) VALUES (?, ?, ?, ?, ?)",
                    ("job_fresh", "ten_primebet_zw", "fast", "running", fresh_iso),
                )
                conn.commit()

            recovered = recover_interrupted_jobs(db_url, stale_minutes=15)
            self.assertEqual(recovered, 1)

            with get_connection(db_url) as conn:
                rows = {
                    r["id"]: r["status"]
                    for r in conn.execute("SELECT id, status FROM scrape_jobs").fetchall()
                }
            self.assertEqual(rows["job_stale"], "failed")
            self.assertEqual(rows["job_fresh"], "running")

    def test_redis_rate_limiter_sets_expire_only_on_first_failure(self) -> None:
        class _FakeRedis:
            def __init__(self) -> None:
                self.counts: dict[str, int] = {}
                self.expire_calls: list[tuple[str, int]] = []

            def incr(self, key: str) -> int:
                self.counts[key] = self.counts.get(key, 0) + 1
                return self.counts[key]

            def expire(self, key: str, ttl: int) -> None:
                self.expire_calls.append((key, ttl))

            def get(self, key: str):
                return self.counts.get(key)

            def delete(self, key: str) -> None:
                self.counts.pop(key, None)

        fake_redis = _FakeRedis()
        limiter = DistributedRateLimiter(max_failures=3, window_seconds=300, redis_url="")
        limiter._redis = fake_redis

        limiter.record_failure("1.2.3.4:user@test.local")
        limiter.record_failure("1.2.3.4:user@test.local")
        limiter.record_failure("1.2.3.4:user@test.local")

        self.assertEqual(len(fake_redis.expire_calls), 1)
        self.assertEqual(fake_redis.expire_calls[0], ("ratelimit:1.2.3.4:user@test.local", 300))
        self.assertTrue(limiter.is_blocked("1.2.3.4:user@test.local"))

    def test_email_dispatch_isolates_recipient_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_url = f"sqlite:///{(root / 'emails.db').as_posix()}"
            init_database(db_url)
            now_iso = datetime.now(timezone.utc).isoformat()
            with get_connection(db_url) as conn:
                conn.execute(
                    """
                    INSERT INTO campaigns (id, tenant_id, title, target_segment, brief_json, sms_text, model_used, created_at_utc)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("cmp_iso_1", "ten_primebet_zw", "Test", "Tous", json.dumps({}), "SMS test", "test", now_iso),
                )
                conn.execute(
                    """
                    INSERT INTO email_schedules (id, tenant_id, recipient_email, frequency, include_pdf, include_excel, is_active, created_at_utc)
                    VALUES (?, ?, ?, 'daily', 0, 0, 1, ?)
                    """,
                    ("sch_ok", "ten_primebet_zw", "ok@example.com", now_iso),
                )
                conn.execute(
                    """
                    INSERT INTO email_schedules (id, tenant_id, recipient_email, frequency, include_pdf, include_excel, is_active, created_at_utc)
                    VALUES (?, ?, ?, 'daily', 0, 0, 1, ?)
                    """,
                    ("sch_fail", "ten_primebet_zw", "fail@example.com", now_iso),
                )
                conn.commit()

            def _fake_deliver(*, recipient_email: str, **_kwargs):
                if recipient_email == "fail@example.com":
                    raise RuntimeError("SMTP refused")
                return {
                    "recipient_email": recipient_email,
                    "status": "sent_smtp",
                    "mode": "sent_smtp",
                    "include_pdf": False,
                    "include_excel": False,
                    "attachments": [],
                    "eml_path": "",
                    "eml_filename": "",
                    "sent_at_utc": now_iso,
                }

            with patch("app.services.email_service._deliver_single_recipient", side_effect=_fake_deliver):
                res = send_tenant_campaign_email(
                    db_url,
                    "plateforme-bet-1",
                    campaign_id="cmp_iso_1",
                    settings=Settings(smtp_host="", smtp_user="", smtp_password="", smtp_from=""),
                    exports_root=root / "exports",
                )

            self.assertEqual(res["sent_count"], 1)
            self.assertEqual(res["failed_count"], 1)
            self.assertEqual(res["errors"][0]["recipient_email"], "fail@example.com")

            with get_connection(db_url) as conn:
                rows = {
                    r["id"]: r["last_sent_at_utc"]
                    for r in conn.execute("SELECT id, last_sent_at_utc FROM email_schedules").fetchall()
                }
            self.assertEqual(rows["sch_ok"], now_iso)
            self.assertIsNone(rows["sch_fail"])

    def test_security_headers_and_httponly_cookie_auth_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'sec.db').as_posix()}"
            init_database(db_url)
            seed_default_users(db_url)
            asgi_app = create_app(database_url=db_url, enable_scheduler=False)

            with TestClient(asgi_app) as client:
                health_resp = client.get("/health")
                self.assertEqual(health_resp.status_code, 200)
                self.assertEqual(health_resp.headers.get("x-content-type-options"), "nosniff")
                self.assertEqual(health_resp.headers.get("x-frame-options"), "DENY")
                self.assertEqual(
                    health_resp.headers.get("referrer-policy"),
                    "strict-origin-when-cross-origin",
                )

                login_resp = client.post(
                    "/api/v1/auth/login",
                    json={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                    },
                )
                self.assertEqual(login_resp.status_code, 200)
                set_cookie = (login_resp.headers.get("set-cookie") or "").lower()
                self.assertIn(f"{AUTH_COOKIE_NAME}=", set_cookie)
                self.assertIn("httponly", set_cookie)
                self.assertIn("samesite=lax", set_cookie)

                # Les routes protégées doivent fonctionner avec le SEUL cookie HttpOnly (sans en-tête Authorization).
                me_resp = client.get("/api/v1/auth/me")
                self.assertEqual(me_resp.status_code, 200)
                self.assertEqual(me_resp.json()["tenant_slug"], "plateforme-bet-1")

                ctx_resp = client.get("/api/v1/workspace/plateforme-bet-1/context")
                self.assertEqual(ctx_resp.status_code, 200)

                logout_resp = client.post("/api/v1/auth/logout")
                self.assertEqual(logout_resp.status_code, 200)

                after_logout = client.get("/api/v1/auth/me")
                self.assertEqual(after_logout.status_code, 401)

    def test_request_id_header_and_model_artifact_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_url = f"sqlite:///{(root / 'obs.db').as_posix()}"
            init_database(db_url)
            asgi_app = create_app(database_url=db_url, enable_scheduler=False)

            with TestClient(asgi_app) as client:
                resp = client.get("/health")
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(bool(resp.headers.get("x-request-id")))

            models_dir = root / "models"
            models_dir.mkdir()
            for idx in range(5):
                (models_dir / f"plateforme-bet-1_churn_v2.2026122{idx}.000000.joblib").write_bytes(b"ok")

            removed = _prune_old_model_artifacts(models_dir, "plateforme-bet-1", keep_last=3)
            self.assertEqual(removed, 2)
            remaining = sorted(p.name for p in models_dir.glob("*.joblib"))
            self.assertEqual(len(remaining), 3)
            self.assertTrue(remaining[-1].endswith("20261224.000000.joblib"))

    def test_gemini_failure_uses_deterministic_fallback_campaign(self) -> None:
        class _MiniScraper(BasePlatformScraper):
            def collect_all(self) -> ScrapeBatch:
                return ScrapeBatch(
                    matches=[
                        MatchRecord(
                            external_match_id="fb_match_1",
                            competition="Premier League",
                            home_team="Arsenal",
                            away_team="Chelsea",
                            kickoff_at_utc="2026-12-28T18:00:00Z",
                            match_status="upcoming",
                            odd_1=1.95,
                            odd_x=3.40,
                            odd_2=3.60,
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_url = f"sqlite:///{(root / 'fb.db').as_posix()}"
            csv_path = root / "players.csv"
            _build_synthetic_players_csv(csv_path, n_unique=120)
            init_database(db_url)
            seed_default_users(db_url)

            from app.core.config import Settings

            asgi_app = create_app(
                database_url=db_url,
                scraper_override=_MiniScraper("plateforme-bet-1"),
                dataset_path_override=csv_path,
                models_dir_override=root / "models",
                exports_dir_override=root / "exports",
                enable_scheduler=False,
                settings_override=Settings(unsplash_access_key=""),
            )

            with TestClient(asgi_app) as client:
                login = client.post(
                    "/api/v1/auth/login",
                    json={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                    },
                )
                self.assertEqual(login.status_code, 200)
                client.post("/api/v1/workspace/plateforme-bet-1/churn/train")

                with patch(
                    "app.services.strategy_service.generate_structured_output",
                    side_effect=RuntimeError("Simulated Gemini 503 outage"),
                ):
                    gen = client.post(
                        "/api/v1/workspace/plateforme-bet-1/campaigns/generate",
                        json={"target_persona": "ALL", "risk_scope": "at_risk", "language": "fr"},
                    )

                self.assertEqual(gen.status_code, 200)
                body = gen.json()
                self.assertEqual(body["model_used"], "deterministic-fallback-v2")
                self.assertEqual(body["brief"]["brand_name"], "Plateforme Bet 1")
                poster_copy = body["brief"]["poster_copy"]
                self.assertIsNotNone(poster_copy)
                combined_copy = f"{poster_copy['headline']} {poster_copy['subline']} {poster_copy['cta_label']}".lower()
                for forbidden in ("dormant", "à risque", "churn"):
                    self.assertNotIn(forbidden, combined_copy)
                self.assertTrue(Path(body["pdf_path"]).exists())
                self.assertTrue(Path(body["excel_path"]).exists())
                self.assertTrue(Path(body["poster_path"]).exists())

    def test_campaign_poster_adapts_visually_to_campaign_context(self) -> None:
        from app.ai.poster_exporter import export_campaign_poster
        from app.ai.schemas import CampaignKPIs, MarketingBriefV2, MatchRecommendation, SmsCampaignDraft

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            brand = {
                "name": "Plateforme Bet 1",
                "domain": "play.kora.ai",
                "primary_color": "#B10036",
                "payment_methods": ["EcoCash", "OneMoney", "InnBucks"],
                "logo_path": "assets/brands/kora_pdf.png",
            }
            brief_foot = MarketingBriefV2(
                brief_title="Plan Live EPL",
                brand_name="Plateforme Bet 1",
                target_segment="Parieurs Sportifs Fidèles · Critique",
                eligible_critical_players=42,
                responsible_gambling_excluded_count=7,
                recommended_lever="Pari Flash Live (+10 % gains)",
                campaign_objective="Réactiver autour d'Arsenal vs Liverpool.",
                mechanics=["Cibler hors RG"],
                local_payment_integration=["EcoCash"],
                operational_instructions=["Envoyer le SMS"],
                compliance_guardrails=["Hors RG"],
                featured_matches=[
                    MatchRecommendation(
                        match_label="Arsenal vs Liverpool",
                        competition="Premier League",
                        kickoff_time_utc="2026-12-28T18:00:00Z",
                        suggested_odds_angle="1: 2.15 / X: 3.30 / 2: 3.10",
                        campaign_hook="Affiche en direct très serrée !",
                    )
                ],
                sms_draft=SmsCampaignDraft(
                    sms_text="Arsenal vs Liverpool est en direct !",
                    target_url="https://play.kora.ai",
                    featured_match="Arsenal vs Liverpool",
                ),
                kpis=CampaignKPIs(
                    primary_metric="Réactivation 14j",
                    target_horizon_days=14,
                    success_criteria=["+10%"],
                ),
            )
            brief_casino = brief_foot.model_copy(
                update={
                    "brief_title": "Soirée Casino VIP",
                    "target_segment": "Passionnés Casino & Crash Games · Modéré",
                    "recommended_lever": "Bonus Crash & Aviator 100 %",
                }
            )
            p_foot = export_campaign_poster(
                brief=brief_foot,
                output_path=root / "foot.png",
                brand_meta=brand,
                featured_match_raw={
                    "competition": "Premier League",
                    "home_team": "Arsenal",
                    "away_team": "Liverpool",
                    "match_status": "live",
                    "live_score": {"home": 2, "away": 1},
                    "odds": {"1": 2.15, "X": 3.30, "2": 3.10},
                    "kickoff_at_utc": "2026-12-28T18:00:00Z",
                },
                kpi_meta={"language": "fr", "risk_scope": "Critique"},
                enable_ai_backdrop=False,
            )
            p_casino = export_campaign_poster(
                brief=brief_casino,
                output_path=root / "casino.png",
                brand_meta=brand,
                featured_match_raw={
                    "competition": "NBA",
                    "home_team": "Lakers",
                    "away_team": "Celtics",
                    "match_status": "upcoming",
                    "odds": {"1": 1.85, "X": None, "2": 2.05},
                    "kickoff_at_utc": "2026-12-29T01:00:00Z",
                },
                kpi_meta={"language": "en", "risk_scope": "Modéré"},
                promo_note="Up to $10 instant cashback on Crash & Aviator!",
                enable_ai_backdrop=False,
            )
            bytes_foot = p_foot.read_bytes()
            bytes_casino = p_casino.read_bytes()
            self.assertTrue(bytes_foot.startswith(b"\x89PNG"))
            self.assertTrue(bytes_casino.startswith(b"\x89PNG"))
            self.assertNotEqual(bytes_foot, bytes_casino)

    def test_unsplash_backdrop_cache_jargon_filter_and_two_way_odds(self) -> None:
        import io
        from unittest.mock import MagicMock, patch

        from PIL import Image

        from app.ai.poster_exporter import (
            _detect_visual_theme,
            _fetch_unsplash_backdrop,
            _resolve_b2c_poster_copy,
            export_campaign_poster,
        )
        from app.ai.schemas import (
            CampaignKPIs,
            MarketingBriefV2,
            MatchRecommendation,
            PosterCreativeCopy,
            SmsCampaignDraft,
        )
        from app.core.config import Settings

        theme, _, _, _ = _detect_visual_theme("NCAAF", "Tous les profils · Tous à risque", (177, 0, 54))
        self.assertEqual(theme, "american_football")

        buf = io.BytesIO()
        Image.new("RGB", (640, 360), (24, 64, 48)).save(buf, format="JPEG")
        fake_jpeg = buf.getvalue()

        search_resp = MagicMock(status_code=200)
        search_resp.json.return_value = {
            "total_pages": 1,
            "results": [
                {
                    "id": "stadium01",
                    "alt_description": "american football players on stadium turf",
                    "urls": {"regular": "https://images.unsplash.com/photo-fake-01"},
                },
            ],
        }
        img_resp = MagicMock(status_code=200, content=fake_jpeg)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cache_dir = root / "unsplash_cache"
            cfg = Settings(unsplash_access_key="fake-unsplash-key")

            mock_client = MagicMock()
            mock_client.get.side_effect = [search_resp, img_resp]
            mock_client_cm = MagicMock()
            mock_client_cm.__enter__.return_value = mock_client

            with patch("app.ai.poster_exporter.httpx.Client", return_value=mock_client_cm):
                first_img = _fetch_unsplash_backdrop(
                    "american_football", "NCAAF", "Miami vs Delaware", cfg, cache_dir=cache_dir
                )
            self.assertIsNotNone(first_img)
            self.assertEqual(first_img.size, (1080, 1080))
            cached_files = list(cache_dir.glob("v3_american_football_*.jpg"))
            self.assertEqual(len(cached_files), 1)

            # Vérifie le mapping des 58 compétitions de The Odds API / SQLite.
            for comp, expected in [
                ("Boxing", "combat"),
                ("MMA", "combat"),
                ("Liiga", "hockey"),
                ("AHL", "hockey"),
                ("SHL", "hockey"),
                ("PWHL", "hockey"),
                ("Mestis", "hockey"),
                ("HockeyAllsvenskan", "hockey"),
                ("NBL", "basketball"),
                ("WNCAAB", "basketball"),
                ("AFL", "rugby"),
                ("NRL", "rugby"),
                ("Handball-Bundesliga", "handball"),
                ("Big Bash", "cricket"),
                ("Test Matches", "cricket"),
                ("One Day Internationals", "cricket"),
                ("International Twenty20", "cricket"),
            ]:
                mapped, _, _, _ = _detect_visual_theme(comp, "Parieurs", (177, 0, 54))
                self.assertEqual(mapped, expected, f"Mauvais thème pour {comp}")

            # Vérifie le filtre sémantique anti-hors-sujet.
            from app.ai.poster_exporter import _is_photo_relevant_for_theme

            self.assertFalse(
                _is_photo_relevant_for_theme(
                    {"alt_description": "rows of white folding chairs on a college football field for graduation"},
                    "american_football",
                )
            )
            self.assertTrue(
                _is_photo_relevant_for_theme(
                    {"alt_description": "two boxers fighting inside a boxing ring"},
                    "combat",
                )
            )
            self.assertTrue(
                _is_photo_relevant_for_theme(
                    {"alt_description": "american football players on stadium turf"},
                    "american_football",
                )
            )

            # En cas d'erreur réseau Unsplash, le cache local est réutilisé sans crash.
            failing_client = MagicMock()
            failing_client.get.side_effect = RuntimeError("Network offline")
            failing_cm = MagicMock()
            failing_cm.__enter__.return_value = failing_client
            with patch("app.ai.poster_exporter.httpx.Client", return_value=failing_cm):
                cached_img = _fetch_unsplash_backdrop(
                    "american_football", "NCAAF", "Miami vs Delaware", cfg, cache_dir=cache_dir
                )
            self.assertIsNotNone(cached_img)

            # Filtre anti-jargon CRM : rejette les phrases internes et génère une accroche B2C propre.
            dirty_brief = MarketingBriefV2(
                brief_title="Plan interne",
                brand_name="Plateforme Bet 1",
                target_segment="Tous les profils · Tous à risque",
                eligible_critical_players=50,
                responsible_gambling_excluded_count=5,
                recommended_lever="Relance match phare",
                campaign_objective="Objectif interne.",
                mechanics=["Action"],
                local_payment_integration=["EcoCash"],
                operational_instructions=["Étape"],
                compliance_guardrails=["RG"],
                featured_matches=[
                    MatchRecommendation(
                        match_label="Miami (OH) RedHawks vs Delaware Blue Hens",
                        competition="NCAAF",
                        kickoff_time_utc="2026-12-22T18:30:00Z",
                        suggested_odds_angle="1: 2.25 / 2: 1.69",
                        campaign_hook="Relancer les joueurs dormants",
                    )
                ],
                sms_draft=SmsCampaignDraft(
                    sms_text="Miami vs Delaware ce soir !",
                    target_url="https://play.kora.ai",
                    featured_match="Miami (OH) RedHawks vs Delaware Blue Hens",
                ),
                kpis=CampaignKPIs(
                    primary_metric="Réactivation",
                    target_horizon_days=14,
                    success_criteria=["+10%"],
                ),
                poster_copy=PosterCreativeCopy(
                    headline="Relancer les joueurs dormants à risque",
                    subline="Segment churn critique",
                    cta_label="OK",
                ),
            )
            h, s, c = _resolve_b2c_poster_copy(
                dirty_brief, "american_football", "NCAAF", "Miami (OH) RedHawks vs Delaware Blue Hens", "", False, False
            )
            joined = f"{h} {s} {c}".lower()
            for term in ("dormant", "à risque", "churn", "segment", "relancer"):
                self.assertNotIn(term, joined)
            self.assertIn(c, {"PARIER MAINTENANT", "JOUER MAINTENANT", "TENTER MA CHANCE", "CHOISIR MON CAMP"})

            out_2way = export_campaign_poster(
                brief=dirty_brief,
                output_path=root / "ncaaf_2way.png",
                brand_meta={"name": "Plateforme Bet 1", "domain": "play.kora.ai", "primary_color": "#B10036", "payment_methods": ["EcoCash"]},
                featured_match_raw={
                    "competition": "NCAAF",
                    "home_team": "Miami (OH) RedHawks",
                    "away_team": "Delaware Blue Hens",
                    "match_status": "upcoming",
                    "odds": {"1": 2.25, "X": None, "2": 1.69},
                    "kickoff_at_utc": "2026-12-22T18:30:00Z",
                },
                kpi_meta={"language": "fr"},
                enable_ai_backdrop=False,
                unsplash_cache_dir=cache_dir,
            )
            self.assertTrue(out_2way.read_bytes().startswith(b"\x89PNG"))

            # Vérifie que le nom de la plateforme de paris est affiché (jamais play.kora.ai).
            from app.ai.poster_exporter import _resolve_platform_display_label

            self.assertEqual(
                _resolve_platform_display_label({"name": "Plateforme Bet 1", "domain": "play.kora.ai"}, "Fallback"),
                "Plateforme Bet 1",
            )
            self.assertEqual(
                _resolve_platform_display_label({"name": "Plateforme Bet 1", "domain": "bet-platform-1.local"}, "Fallback"),
                "Plateforme Bet 1",
            )
            self.assertEqual(
                _resolve_platform_display_label({"name": "Plateforme Bet 1", "domain": "bet1.example.com"}, "Fallback"),
                "bet1.example.com",
            )

            # Vérifie la diversité des accroches B2C sur plusieurs tirages (sans répétition figée).
            copies = {
                _resolve_b2c_poster_copy(dirty_brief, "football", "Premier League", m, "", False, False)[0]
                for m in (
                    "Arsenal vs Liverpool", "Chelsea vs City", "Spurs vs United",
                    "Newcastle vs Villa", "Everton vs Leeds", "Brighton vs Wolves",
                    "Lyon vs Marseille", "PSG vs Monaco", "Inter vs Milan", "Barca vs Real",
                )
            }
            self.assertGreaterEqual(len(copies), 2)

            # Vérifie que les 5 layouts multi-formats produisent 5 flyers distincts aux bonnes dimensions.
            from app.ai.poster_exporter import LAYOUT_DIMENSIONS

            rendered = []
            observed_sizes = set()
            for lay in ("diagonal_clash", "stadium_hero", "vertical_split", "banner_crest", "gameweek_slate"):
                lp = export_campaign_poster(
                    brief=dirty_brief,
                    output_path=root / f"{lay}.png",
                    brand_meta={"name": "Plateforme Bet 1", "domain": "play.kora.ai", "primary_color": "#B10036", "payment_methods": ["EcoCash"]},
                    featured_match_raw={
                        "competition": "Premier League",
                        "home_team": "Arsenal",
                        "away_team": "Liverpool",
                        "match_status": "live" if lay == "diagonal_clash" else "upcoming",
                        "live_score": {"home": 2, "away": 1} if lay == "diagonal_clash" else None,
                        "odds": {"1": 2.15, "X": 3.30, "2": 3.10},
                        "kickoff_at_utc": "2026-12-26T20:00:00Z",
                    },
                    featured_matches_raw=[
                        {"competition": "Premier League", "home_team": "Arsenal", "away_team": "Liverpool", "odds": {"1": 2.15, "X": 3.30, "2": 3.10}},
                        {"competition": "Premier League", "home_team": "Chelsea", "away_team": "Newcastle", "odds": {"1": 2.05, "X": 3.45, "2": 3.40}},
                    ],
                    kpi_meta={"language": "fr"},
                    enable_ai_backdrop=False,
                    unsplash_cache_dir=cache_dir,
                    layout_override=lay,
                )
                with Image.open(lp) as im_check:
                    self.assertEqual(im_check.size, LAYOUT_DIMENSIONS[lay])
                    observed_sizes.add(im_check.size)
                rendered.append(lp.read_bytes())
                self.assertTrue(rendered[-1].startswith(b"\x89PNG"))
            self.assertEqual(len(set(rendered)), 5)
            # Doit inclure au moins un carré, un paysage et un portrait.
            self.assertIn((1080, 1080), observed_sizes)
            self.assertIn((1280, 720), observed_sizes)
            self.assertIn((1200, 750), observed_sizes)
            self.assertIn((1080, 1350), observed_sizes)

            # Vérifie que 2 appels successifs Unsplash sur le MÊME match écartent le photo_id déjà utilisé.
            buf2 = io.BytesIO()
            Image.new("RGB", (640, 360), (14, 92, 138)).save(buf2, format="JPEG")
            multi_search = MagicMock(status_code=200)
            multi_search.json.return_value = {
                "total_pages": 1,
                "results": [
                    {
                        "id": "stadium01",
                        "alt_description": "american football stadium turf",
                        "urls": {"regular": "https://images.unsplash.com/photo-fake-01"},
                    },
                    {
                        "id": "stadium02",
                        "alt_description": "nfl football players on field",
                        "urls": {"regular": "https://images.unsplash.com/photo-fake-02"},
                    },
                ],
            }
            img_resp2 = MagicMock(status_code=200, content=buf2.getvalue())
            multi_client = MagicMock()
            multi_client.get.side_effect = [multi_search, img_resp2]
            multi_cm = MagicMock()
            multi_cm.__enter__.return_value = multi_client
            with patch("app.ai.poster_exporter.httpx.Client", return_value=multi_cm):
                second_img = _fetch_unsplash_backdrop(
                    "american_football", "NCAAF", "Miami vs Delaware", cfg, cache_dir=cache_dir
                )
            self.assertIsNotNone(second_img)
            self.assertEqual(len(list(cache_dir.glob("v3_american_football_*.jpg"))), 2)

    def test_thesportsdb_team_badges_cache_and_poster_rendering(self) -> None:
        import io
        from unittest.mock import MagicMock, patch

        from PIL import Image, ImageDraw

        from app.ai.poster_exporter import export_campaign_poster
        from app.ai.schemas import CampaignKPIs, MarketingBriefV2, MatchRecommendation, SmsCampaignDraft
        from app.ai.team_badges import fetch_team_badge
        from app.core.config import Settings

        def _make_shield_bytes(color: tuple[int, int, int, int]) -> bytes:
            im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.polygon([(20, 16), (108, 16), (104, 72), (64, 114), (24, 72)], fill=color, outline=(255, 255, 255, 255), width=5)
            out = io.BytesIO()
            im.save(out, format="PNG")
            return out.getvalue()

        arsenal_png = _make_shield_bytes((220, 38, 38, 255))
        liverpool_png = _make_shield_bytes((14, 116, 144, 255))

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            badge_dir = root / "badges"
            cfg = Settings(unsplash_access_key="", thesportsdb_api_key="123")

            # Les sports individuels de combat ne doivent jamais interroger TheSportsDB.
            with patch("app.ai.team_badges.httpx.Client") as mock_cls:
                self.assertIsNone(fetch_team_badge("Alistair Overeem", theme_name="combat", settings=cfg, cache_dir=badge_dir))
                mock_cls.assert_not_called()

            # 1er appel : télécharge et met en cache les 2 blasons.
            def _mock_search(team_name: str, badge_url: str) -> MagicMock:
                r = MagicMock(status_code=200)
                r.json.return_value = {
                    "teams": [{"strTeam": team_name, "strSport": "Soccer", "strBadge": badge_url}]
                }
                return r

            mock_client = MagicMock()
            mock_client.get.side_effect = [
                _mock_search("Arsenal", "https://r2.thesportsdb.com/arsenal.png"),
                MagicMock(status_code=200, content=arsenal_png),
                _mock_search("Liverpool", "https://r2.thesportsdb.com/liverpool.png"),
                MagicMock(status_code=200, content=liverpool_png),
            ]
            mock_cm = MagicMock()
            mock_cm.__enter__.return_value = mock_client

            with patch("app.ai.team_badges.httpx.Client", return_value=mock_cm):
                b1 = fetch_team_badge("Arsenal", theme_name="football", settings=cfg, cache_dir=badge_dir)
                b2 = fetch_team_badge("Liverpool", theme_name="football", settings=cfg, cache_dir=badge_dir)
            self.assertIsNotNone(b1)
            self.assertIsNotNone(b2)
            self.assertTrue((badge_dir / "arsenal.png").exists())
            self.assertTrue((badge_dir / "liverpool.png").exists())

            # 2e appel : réutilise le cache local sans appel réseau.
            with patch("app.ai.team_badges.httpx.Client") as mock_cls_cached:
                b1_cached = fetch_team_badge("Arsenal", theme_name="football", settings=cfg, cache_dir=badge_dir)
                self.assertIsNotNone(b1_cached)
                mock_cls_cached.assert_not_called()

            brief = MarketingBriefV2(
                brief_title="Plan EPL",
                brand_name="Plateforme Bet 1",
                target_segment="Parieurs",
                eligible_critical_players=50,
                responsible_gambling_excluded_count=5,
                recommended_lever="Freebet",
                campaign_objective="Interne.",
                mechanics=["M"],
                local_payment_integration=["EcoCash"],
                operational_instructions=["E"],
                compliance_guardrails=["RG"],
                featured_matches=[
                    MatchRecommendation(
                        match_label="Arsenal vs Liverpool",
                        competition="Premier League",
                        kickoff_time_utc="2026-12-26T20:00:00Z",
                        suggested_odds_angle="1 / X / 2",
                        campaign_hook="Choc",
                    )
                ],
                sms_draft=SmsCampaignDraft(sms_text="Arsenal vs Liverpool", target_url="https://bet1.com", featured_match="Arsenal vs Liverpool"),
                kpis=CampaignKPIs(primary_metric="Réactivation", target_horizon_days=14, success_criteria=["+10%"]),
            )
            match = {
                "competition": "Premier League",
                "home_team": "Arsenal",
                "away_team": "Liverpool",
                "match_status": "upcoming",
                "odds": {"1": 2.15, "X": 3.30, "2": 3.10},
                "kickoff_at_utc": "2026-12-26T20:00:00Z",
            }
            # Test fetch_league_badge (mock TheSportsDB lookupleague + cache disque).
            from app.ai.team_badges import fetch_league_badge

            league_dir = root / "leagues"
            lg_search = MagicMock(status_code=200)
            lg_search.json.return_value = {
                "leagues": [{"strLeague": "English Premier League", "strBadge": "https://r2.thesportsdb.com/epl.png"}]
            }
            lg_client = MagicMock()
            lg_client.get.side_effect = [lg_search, MagicMock(status_code=200, content=arsenal_png)]
            lg_cm = MagicMock()
            lg_cm.__enter__.return_value = lg_client
            with patch("app.ai.team_badges.httpx.Client", return_value=lg_cm):
                lg_img = fetch_league_badge("Premier League", settings=cfg, cache_dir=league_dir)
            self.assertIsNotNone(lg_img)
            self.assertTrue((league_dir / "premier_league.png").exists())

            with patch("app.ai.team_badges.httpx.Client") as lg_cls_cached:
                self.assertIsNotNone(fetch_league_badge("Premier League", settings=cfg, cache_dir=league_dir))
                lg_cls_cached.assert_not_called()

            for lay in ("diagonal_clash", "stadium_hero", "vertical_split", "banner_crest", "gameweek_slate"):
                with_badges = export_campaign_poster(
                    brief=brief,
                    output_path=root / f"{lay}_badges.png",
                    brand_meta={"name": "Plateforme Bet 1", "primary_color": "#B10036", "payment_methods": ["EcoCash"]},
                    featured_match_raw=match,
                    featured_matches_raw=[match],
                    kpi_meta={"language": "fr"},
                    enable_ai_backdrop=True,
                    settings=cfg,
                    unsplash_cache_dir=root / "empty_unsplash",
                    badge_cache_dir=badge_dir,
                    league_cache_dir=league_dir,
                    layout_override=lay,
                )
                without_badges = export_campaign_poster(
                    brief=brief,
                    output_path=root / f"{lay}_nobadges.png",
                    brand_meta={"name": "Plateforme Bet 1", "primary_color": "#B10036", "payment_methods": ["EcoCash"]},
                    featured_match_raw=match,
                    featured_matches_raw=[match],
                    kpi_meta={"language": "fr"},
                    enable_ai_backdrop=False,
                    settings=cfg,
                    layout_override=lay,
                )
                self.assertTrue(with_badges.read_bytes().startswith(b"\x89PNG"))
                self.assertNotEqual(with_badges.read_bytes(), without_badges.read_bytes())


if __name__ == "__main__":
    unittest.main()
