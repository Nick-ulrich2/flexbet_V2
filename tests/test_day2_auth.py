"""Tests Jour 2 : authentification multi-marques, RBAC et cloisonnement par tenant."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.database import init_database
from app.main import create_app
from app.services.auth_service import seed_default_users
from tests.test_day1_foundation import _asgi_request


class TestDay2Auth(unittest.TestCase):
    def _setup_app(self, tmpdir: str):
        db_url = f"sqlite:///{(Path(tmpdir) / 'day2.db').as_posix()}"
        db_path = init_database(db_url)
        seed_default_users(db_path)
        return create_app(database_url=db_url, enable_scheduler=False)

    def test_login_success_and_wrong_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            asgi_app = self._setup_app(tmpdir)

            status_ok, data_ok = asyncio.run(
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
            self.assertEqual(status_ok, 200)
            self.assertIn("access_token", data_ok)
            self.assertEqual(data_ok["user"]["tenant_slug"], "plateforme-bet-1")

            status_bad, _ = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "MauvaisPassword",
                    },
                )
            )
            self.assertEqual(status_bad, 401)

    def test_cross_tenant_login_forbidden(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            asgi_app = self._setup_app(tmpdir)

            status_cross, _ = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-2",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                    },
                )
            )
            self.assertEqual(status_cross, 403)

            status_admin, data_admin = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-2",
                        "email": "admin@bet-group.local",
                        "password": "AdminPass#2026",
                    },
                )
            )
            self.assertEqual(status_admin, 200)
            self.assertEqual(data_admin["user"]["role"], "group_admin")
            self.assertEqual(data_admin["user"]["tenant_slug"], "plateforme-bet-2")

    def test_auth_me_and_workspace_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            asgi_app = self._setup_app(tmpdir)

            status_noauth, _ = asyncio.run(_asgi_request(asgi_app, "GET", "/api/v1/auth/me"))
            self.assertEqual(status_noauth, 401)

            _, login_data = asyncio.run(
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
            headers = {"Authorization": f"Bearer {login_data['access_token']}"}

            status_me, data_me = asyncio.run(_asgi_request(asgi_app, "GET", "/api/v1/auth/me", extra_headers=headers))
            self.assertEqual(status_me, 200)
            self.assertEqual(data_me["email"], "manager@bet-platform-1.local")

            status_ctx_ok, data_ctx_ok = asyncio.run(
                _asgi_request(asgi_app, "GET", "/api/v1/workspace/plateforme-bet-1/context", extra_headers=headers)
            )
            self.assertEqual(status_ctx_ok, 200)
            self.assertEqual(data_ctx_ok["tenant"]["slug"], "plateforme-bet-1")
            self.assertEqual(data_ctx_ok["counts"], {"matches": 0, "promotions": 0, "player_events": 0})

            status_ctx_forbidden, _ = asyncio.run(
                _asgi_request(asgi_app, "GET", "/api/v1/workspace/plateforme-bet-2/context", extra_headers=headers)
            )
            self.assertEqual(status_ctx_forbidden, 403)

            # Déconnexion (logout) révoque le jeton immédiatement -> /auth/me doit renvoyer 401
            status_out, body_out = asyncio.run(
                _asgi_request(asgi_app, "POST", "/api/v1/auth/logout", extra_headers=headers)
            )
            self.assertEqual(status_out, 200)
            self.assertEqual(body_out["status"], "logged_out")

            status_revoked, _ = asyncio.run(_asgi_request(asgi_app, "GET", "/api/v1/auth/me", extra_headers=headers))
            self.assertEqual(status_revoked, 401)

    def test_remember_me_extends_token_lifetime(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            asgi_app = self._setup_app(tmpdir)
            settings = get_settings()

            st_std, data_std = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                        "remember_me": False,
                    },
                )
            )
            self.assertEqual(st_std, 200)
            self.assertFalse(data_std["remember_me"])
            self.assertEqual(data_std["expires_in_minutes"], settings.token_ttl_minutes)

            st_rem, data_rem = asyncio.run(
                _asgi_request(
                    asgi_app,
                    "POST",
                    "/api/v1/auth/login",
                    body_dict={
                        "tenant_slug": "plateforme-bet-1",
                        "email": "manager@bet-platform-1.local",
                        "password": "BetPlat1#2026",
                        "remember_me": True,
                    },
                )
            )
            self.assertEqual(st_rem, 200)
            self.assertTrue(data_rem["remember_me"])
            self.assertEqual(data_rem["expires_in_minutes"], settings.remember_me_ttl_minutes)

            payload_std = decode_access_token(data_std["access_token"], settings.secret_key)
            payload_rem = decode_access_token(data_rem["access_token"], settings.secret_key)
            self.assertGreater(payload_rem["exp"] - payload_std["exp"], 20 * 24 * 3600)
            self.assertGreater(payload_rem["exp"], int(time.time()) + 20 * 24 * 3600)


if __name__ == "__main__":
    unittest.main()
