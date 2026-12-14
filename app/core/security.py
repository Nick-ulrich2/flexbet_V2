from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid


def hash_password(password: str, iterations: int = 100_000) -> str:
    """Retourne une empreinte sécurisée au format 'sel_hex$hash_hex'."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str, iterations: int = 100_000) -> bool:
    """Vérifie qu'un mot de passe correspond à l'empreinte stockée."""
    if "$" not in stored_hash:
        return False

    salt_hex, expected_hex = stored_hash.split("$", 1)
    try:
        salt_bytes = bytes.fromhex(salt_hex)
    except ValueError:
        return False

    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, iterations).hex()
    return hmac.compare_digest(digest, expected_hex)


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64_decode(token_part: str) -> bytes:
    padding = "=" * (-len(token_part) % 4)
    return base64.urlsafe_b64decode(token_part + padding)


def create_access_token(
    user_id: str,
    role: str,
    tenant_id: str | None,
    tenant_slug: str,
    secret_key: str,
    expires_minutes: int = 480,
) -> str:
    """Fabrique un jeton signé 'payload_b64.signature_b64' avec expiration."""
    payload = {
        "jti": uuid.uuid4().hex,
        "sub": user_id,
        "role": role,
        "tenant_id": tenant_id,
        "tenant_slug": tenant_slug,
        "iat": int(time.time()),
        "exp": int(time.time()) + expires_minutes * 60,
    }
    body_b64 = _b64_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(
        secret_key.encode("utf-8"),
        body_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{body_b64}.{_b64_encode(signature)}"


def decode_access_token(token: str, secret_key: str) -> dict:
    """Vérifie la signature et l'expiration du token puis retourne son contenu."""
    if "." not in token:
        raise ValueError("Token invalide")
    body_b64, sig_b64 = token.split(".", 1)
    try:
        expected_sig = hmac.new(secret_key.encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected_sig, _b64_decode(sig_b64)):
            raise ValueError("Token invalide")
        payload = json.loads(_b64_decode(body_b64).decode("utf-8"))
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc: raise ValueError("Token invalide.") from exc

    if payload.get("exp", 0) <= time.time():
        raise ValueError("Token expiré")
    return payload