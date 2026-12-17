"""Service d'authentification multi-marques et contrôle d'accès par enseigne."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.database import get_connection
from app.schemas.auth import LoginRequest, TokenResponse, UserOut


class AuthError(Exception):
    """Erreur métier d'authentification accompagnée d'un code HTTP."""

    def __init__(self, detail: str, status_code: int = 401) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class _LoginRateLimiter:
    """Protection anti brute-force en mémoire par (client_ip, email)."""

    def __init__(self, max_failures: int = 10, window_seconds: int = 300) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        recent = [ts for ts in self._failures[key] if ts >= cutoff]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._prune(key, now)) >= self.max_failures:
                raise AuthError(
                    "Trop de tentatives de connexion échouées. Réessayez dans quelques minutes.",
                    status_code=429,
                )

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            recent = self._prune(key, now)
            recent.append(now)
            self._failures[key] = recent

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


LOGIN_RATE_LIMITER = _LoginRateLimiter()


DEFAULT_USERS = [
    {
        "id": "usr_group_admin",
        "tenant_id": None,
        "email": "admin@bet-group.local",
        "full_name": "Admin Groupe",
        "password": os.getenv("DEV_ADMIN_PASSWORD", "AdminPass#2026"),
        "role": "group_admin",
    },
    {
        "id": "usr_primebet_mgr",
        "tenant_id": "ten_primebet_zw",
        "email": "manager@bet-platform-1.local",
        "full_name": "Manager Plateforme Bet 1",
        "password": os.getenv("DEV_BRAND1_PASSWORD", "BetPlat1#2026"),
        "role": "brand_manager",
    },
    {
        "id": "usr_wandabet_mgr",
        "tenant_id": "ten_wandabet",
        "email": "manager@bet-platform-2.local",
        "full_name": "Manager Plateforme Bet 2",
        "password": os.getenv("DEV_BRAND2_PASSWORD", "BetPlat2#2026"),
        "role": "brand_manager",
    },
]


def _row_to_user_out(user_row, tenant_slug: str) -> UserOut:
    """Convertit une ligne SQL users en UserOut public sans mot de passe."""
    return UserOut(
        id=user_row["id"],
        email=user_row["email"],
        full_name=user_row["full_name"],
        role=user_row["role"],
        tenant_slug=tenant_slug,
    )


def seed_default_users(db_target: str | Path) -> int:
    """Insère les comptes de test par défaut avec mots de passe hachés (sans doublon)."""
    inserted = 0
    with get_connection(db_target) as conn:
        for user in DEFAULT_USERS:
            pwd_hash = hash_password(user["password"])
            cur = conn.execute(
                """
                INSERT INTO users (id, tenant_id, email, full_name, password_hash, role, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (email) DO NOTHING
                """,
                (
                    user["id"],
                    user["tenant_id"],
                    user["email"],
                    user["full_name"],
                    pwd_hash,
                    user["role"],
                    1,
                ),
            )
            inserted += max(0, cur.rowcount or 0)
        conn.commit()
    return inserted


def authenticate_user(
    db_target: str | Path,
    login_req: LoginRequest,
    settings: Settings,
    client_key: str = "local",
) -> TokenResponse:
    """Vérifie la plateforme choisie, le rate-limit, les identifiants et retourne un TokenResponse."""
    rate_key = f"{client_key}:{login_req.email}"
    LOGIN_RATE_LIMITER.check(rate_key)

    with get_connection(db_target) as conn:
        tenant = conn.execute(
            "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
            (login_req.tenant_slug,),
        ).fetchone()
        if tenant is None:
            raise AuthError(f"Plateforme inconnue : {login_req.tenant_slug}", status_code=404)

        user = conn.execute(
            "SELECT * FROM users WHERE email = ? AND is_active = 1",
            (login_req.email,),
        ).fetchone()

    if user is None or not verify_password(login_req.password, user["password_hash"]):
        LOGIN_RATE_LIMITER.record_failure(rate_key)
        raise AuthError("Email ou mot de passe incorrect.", status_code=401)

    if user["role"] != "group_admin" and user["tenant_id"] != tenant["id"]:
        LOGIN_RATE_LIMITER.record_failure(rate_key)
        raise AuthError("Accès refusé pour cette plateforme.", status_code=403)

    LOGIN_RATE_LIMITER.reset(rate_key)
    effective_ttl = (
        settings.remember_me_ttl_minutes
        if login_req.remember_me
        else settings.token_ttl_minutes
    )
    access_token = create_access_token(
        user_id=user["id"],
        role=user["role"],
        tenant_id=tenant["id"],
        tenant_slug=tenant["slug"],
        secret_key=settings.secret_key,
        expires_minutes=effective_ttl,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in_minutes=effective_ttl,
        remember_me=login_req.remember_me,
        user=_row_to_user_out(user, tenant["slug"]),
    )


def get_current_user_from_header(
    db_target: str | Path,
    authorization_header: str | None,
    settings: Settings,
) -> tuple[UserOut, dict]:
    """Lit 'Bearer <token>', valide le badge et renvoie (UserOut, payload_token)."""
    if not authorization_header or not authorization_header.startswith("Bearer "):
        raise AuthError("En-tête Authorization Bearer manquant.", status_code=401)

    token = authorization_header[len("Bearer ") :].strip()

    try:
        payload = decode_access_token(token, settings.secret_key)
    except ValueError as exc:
        raise AuthError(str(exc), status_code=401)

    with get_connection(db_target) as conn:
        jti = payload.get("jti")
        if jti:
            revoked = conn.execute(
                "SELECT 1 FROM revoked_tokens WHERE jti = ?",
                (jti,),
            ).fetchone()
            if revoked is not None:
                raise AuthError("Session révoquée. Veuillez vous reconnecter.", status_code=401)
        user = conn.execute(
            "SELECT * FROM users WHERE id = ? AND is_active = 1",
            (payload["sub"],),
        ).fetchone()

    if user is None:
        raise AuthError("Utilisateur introuvable.", status_code=401)

    return _row_to_user_out(user, payload["tenant_slug"]), payload


def revoke_access_token(
    db_target: str | Path,
    authorization_header: str | None,
    settings: Settings,
) -> dict[str, str]:
    """Révoque le jeton actif (logout) dans revoked_tokens jusqu'à son expiration."""
    _user_out, payload = get_current_user_from_header(db_target, authorization_header, settings)
    now_epoch = int(time.time())
    jti = payload.get("jti") or payload.get("sub", "unknown")
    exp = int(payload.get("exp") or now_epoch + 3600)
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_connection(db_target) as conn:
        conn.execute(
            "DELETE FROM revoked_tokens WHERE expires_at_epoch < ?",
            (now_epoch,),
        )
        conn.execute(
            """
            INSERT INTO revoked_tokens (jti, revoked_at_utc, expires_at_epoch)
            VALUES (?, ?, ?)
            ON CONFLICT (jti) DO NOTHING
            """,
            (jti, now_iso, exp),
        )
        conn.commit()
    return {"status": "logged_out", "jti": str(jti)}
