"""Tests du socle Jour 1 : migrations SQL, multi-tenant, isolation FK et API Core."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.db.database import apply_migrations, get_connection, init_database, seed_default_tenants
from app.main import create_app
from app.services.auth_service import seed_default_users


async def _asgi_request(
    asgi_app,
    method: str,
    path: str,
    body_dict: dict | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    """Exécute une requête HTTP directement contre l'application ASGI."""
    raw_body = json.dumps(body_dict).encode("utf-8") if body_dict is not None else b""
    headers = [(b"host", b"testserver")]
    if body_dict is not None:
        headers.append((b"content-type", b"application/json"))
    if extra_headers:
        for k, v in extra_headers.items():
            headers.append((k.lower().encode("ascii"), v.encode("utf-8")))

    clean_path, _, query_str = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": clean_path,
        "raw_path": clean_path.encode("ascii"),
        "query_string": query_str.encode("ascii"),
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    sent_messages: list[dict] = []
    body_sent = False

    async def receive():
        nonlocal body_sent
        if body_sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        body_sent = True
        return {"type": "http.request", "body": raw_body, "more_body": False}

    async def send(message: dict):
        sent_messages.append(message)

    await asgi_app(scope, receive, send)
    start = next(m for m in sent_messages if m["type"] == "http.response.start")
    body_bytes = b"".join(m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body")
    return start["status"], json.loads(body_bytes.decode("utf-8"))


class TestDay1Foundation(unittest.TestCase):
    def test_migrations_and_seed_are_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_v2.db"
            self.assertEqual(
                apply_migrations(db_path),
                [
                    "001_init_multi_tenant",
                    "002_scrape_jobs_and_player_scores",
                    "003_clean_adapters",
                    "004_white_label_email_and_revocation",
                ],
            )
            self.assertEqual(apply_migrations(db_path), [])
            self.assertEqual(seed_default_tenants(db_path), 2)
            self.assertEqual(seed_default_tenants(db_path), 0)

    def test_tenant_foreign_key_enforces_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'fk_test.db').as_posix()}"
            db_path = init_database(db_url)
            with get_connection(db_path) as conn:
                with self.assertRaises((sqlite3.IntegrityError, IntegrityError)):
                    conn.execute(
                        """
                        INSERT INTO player_events (id, tenant_id, player_ref, event_type, event_at_utc)
                        VALUES ('ev_1', 'tenant_inconnu', 'usr_99', 'bet_placed', '2026-12-07T09:00:00Z')
                        """
                    )

    def test_api_health_and_tenants_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_url = f"sqlite:///{(Path(tmpdir) / 'api_test.db').as_posix()}"
            db_path = init_database(db_url)
            seed_default_users(db_path)
            asgi_app = create_app(database_url=db_url)

            status_h, data_h = asyncio.run(_asgi_request(asgi_app, "GET", "/health"))
            self.assertEqual(status_h, 200)
            self.assertEqual(data_h["status"], "ok")
            self.assertEqual(data_h["active_tenants"], 2)

            status_list, data_list = asyncio.run(_asgi_request(asgi_app, "GET", "/api/v1/tenants"))
            self.assertEqual(status_list, 200)
            self.assertEqual([t["slug"] for t in data_list["tenants"]], ["plateforme-bet-1", "plateforme-bet-2"])

            status_one, data_one = asyncio.run(_asgi_request(asgi_app, "GET", "/api/v1/tenants/plateforme-bet-1"))
            self.assertEqual(status_one, 200)
            self.assertEqual(data_one["primary_color"], "#B10036")

            new_brand = {
                "slug": "betstar",
                "name": "BetStar Africa",
                "domain": "betstar.example",
                "country_code": "zm",
                "currency": "usd",
                "primary_color": "#0f766e",
                "payment_methods": ["MTN", "Airtel"],
            }
            # Sécurité : POST /tenants sans token -> 401
            st_anon, _ = asyncio.run(_asgi_request(asgi_app, "POST", "/api/v1/tenants", new_brand))
            self.assertEqual(st_anon, 401)

            # Sécurité : POST /tenants avec un brand_manager -> 403
            _, mgr_login = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    {"tenant_slug": "plateforme-bet-1", "email": "manager@bet-platform-1.local", "password": "BetPlat1#2026"},
                )
            )
            st_mgr, _ = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/tenants",
                    new_brand,
                    extra_headers={"Authorization": f"Bearer {mgr_login['access_token']}"},
                )
            )
            self.assertEqual(st_mgr, 403)

            # Création autorisée uniquement pour group_admin -> 201
            _, admin_login = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    {"tenant_slug": "plateforme-bet-1", "email": "admin@bet-group.local", "password": "AdminPass#2026"},
                )
            )
            admin_hdr = {"Authorization": f"Bearer {admin_login['access_token']}"}
            st_create, created = asyncio.run(
                _asgi_request(asgi_app, "POST", "/api/v1/tenants", new_brand, extra_headers=admin_hdr)
            )
            self.assertEqual(st_create, 201)
            self.assertEqual(created["country_code"], "ZM")
            self.assertEqual(created["primary_color"], "#0F766E")
            self.assertEqual(created["scraper_adapter"], "legal_sports_feed")

            # Création avec manager dédié + connexion immédiate
            managed_brand = {
                "slug": "betcam",
                "name": "BetCam Sports",
                "domain": "betcam.example",
                "country_code": "CM",
                "currency": "XAF",
                "primary_color": "#047857",
                "payment_methods": ["MTN Mobile Money", "Orange Money"],
                "manager_email": "manager@betcam.example",
                "manager_password": "BetCam#2026",
                "manager_full_name": "Nadia Cam",
            }
            st_m, created_m = asyncio.run(
                _asgi_request(asgi_app, "POST", "/api/v1/tenants", managed_brand, extra_headers=admin_hdr)
            )
            self.assertEqual(st_m, 201)
            self.assertEqual(created_m["slug"], "betcam")
            st_m_login, m_login_res = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    {
                        "tenant_slug": "betcam",
                        "email": "manager@betcam.example",
                        "password": "BetCam#2026",
                    },
                )
            )
            self.assertEqual(st_m_login, 200)
            self.assertEqual(m_login_res["user"]["tenant_slug"], "betcam")
            self.assertEqual(m_login_res["user"]["role"], "brand_manager")

            # Doublon interdit (409)
            st_dup, _ = asyncio.run(
                _asgi_request(asgi_app, "POST", "/api/v1/tenants", new_brand, extra_headers=admin_hdr)
            )
            self.assertEqual(st_dup, 409)

            # Couleur invalide refusée (422)
            st_bad, _ = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/tenants",
                    {**new_brand, "slug": "other", "primary_color": "red"},
                    extra_headers=admin_hdr,
                )
            )
            self.assertEqual(st_bad, 422)

            st_404, _ = asyncio.run(_asgi_request(asgi_app, "GET", "/api/v1/tenants/unknown_brand"))
            self.assertEqual(st_404, 404)

    def test_production_rejects_default_secret(self) -> None:
        with self.assertRaises(RuntimeError):
            Settings(app_env="production", secret_key="dev-secret-change-me-32-chars-minimum").validate_production_security()


if __name__ == "__main__":
    unittest.main()
