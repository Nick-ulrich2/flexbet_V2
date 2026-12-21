"""Outils de sécurité : brouillage des mots de passe et badges de connexion signés.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/auth_service.py` (quand un utilisateur se
  connecte sur `/login` ou quand une route vérifie son badge `Authorization: Bearer ...`)
  et `app/routers/tenants.py` (quand l'admin groupe crée un nouveau manager sur `/platforms`).
- Ce que ça protège :
  1. On ne stocke JAMAIS un mot de passe en clair en base de données (on stocke une
     empreinte PBKDF2 + un sel aléatoire unique par utilisateur).
  2. Le badge de connexion (token) est signé avec `SECRET_KEY` : si quelqu'un essaie
     de changer son rôle ou sa plateforme dans le badge, la signature ne correspond plus.
- En cas de déconnexion soudaine de tous les utilisateurs, quoi vérifier ? Que
  `SECRET_KEY` n'a pas changé dans `.env` entre deux redémarrages du serveur.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid


def hash_password(password: str, iterations: int = 100_000) -> str:
    """Transforme un mot de passe en texte illisible au format `sel_hex$hash_hex`."""
    # Le sel aléatoire empêche deux utilisateurs ayant le même mot de passe d'avoir la même empreinte.
    random_salt = os.urandom(16)
    password_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        random_salt,
        iterations,
    )
    return f"{random_salt.hex()}${password_digest.hex()}"


def verify_password(password: str, stored_hash: str, iterations: int = 100_000) -> bool:
    """Vérifie si le mot de passe saisi correspond à l'empreinte stockée en base."""
    if "$" not in stored_hash:
        return False

    stored_salt_hex, stored_digest_hex = stored_hash.split("$", 1)
    try:
        salt_bytes = bytes.fromhex(stored_salt_hex)
    except ValueError:
        return False

    recomputed_digest_hex = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        iterations,
    ).hex()

    # compare_digest évite les attaques qui mesurent le temps de comparaison.
    return hmac.compare_digest(recomputed_digest_hex, stored_digest_hex)


def _b64_encode(raw_bytes: bytes) -> str:
    """Encode des octets en texte sûr pour une URL ou un en-tête HTTP."""
    return base64.urlsafe_b64encode(raw_bytes).rstrip(b"=").decode("ascii")


def _b64_decode(encoded_text: str) -> bytes:
    """Inverse l'encodage `_b64_encode` en remettant les signes `=` manquants."""
    missing_padding = "=" * (-len(encoded_text) % 4)
    return base64.urlsafe_b64decode(encoded_text + missing_padding)


def create_access_token(
    user_id: str,
    role: str,
    tenant_id: str | None,
    tenant_slug: str,
    secret_key: str,
    expires_minutes: int = 480,
) -> str:
    """Fabrique un badge de session signé au format `contenu_encode.signature`."""
    current_epoch_seconds = int(time.time())
    expiration_epoch_seconds = current_epoch_seconds + (expires_minutes * 60)

    token_payload = {
        "jti": uuid.uuid4().hex,       # Numéro unique du badge (sert à le révoquer au logout).
        "sub": user_id,                # Identifiant de l'utilisateur.
        "role": role,                  # group_admin ou brand_manager.
        "tenant_id": tenant_id,        # Identifiant interne de la plateforme.
        "tenant_slug": tenant_slug,    # Nom court de la plateforme (ex : plateforme-bet-1).
        "iat": current_epoch_seconds,
        "exp": expiration_epoch_seconds,
    }

    payload_json_bytes = json.dumps(token_payload, separators=(",", ":")).encode("utf-8")
    encoded_payload = _b64_encode(payload_json_bytes)
    signature_bytes = hmac.new(
        secret_key.encode("utf-8"),
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).digest()
    encoded_signature = _b64_encode(signature_bytes)
    return f"{encoded_payload}.{encoded_signature}"


def decode_access_token(token: str, secret_key: str) -> dict:
    """Vérifie la signature et la date d'expiration du badge, puis renvoie son contenu."""
    if "." not in token:
        raise ValueError("Token invalide")

    encoded_payload, encoded_signature = token.split(".", 1)

    try:
        recomputed_signature = hmac.new(
            secret_key.encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        provided_signature = _b64_decode(encoded_signature)

        if not hmac.compare_digest(recomputed_signature, provided_signature):
            raise ValueError("Token invalide")

        decoded_json_text = _b64_decode(encoded_payload).decode("utf-8")
        token_payload = json.loads(decoded_json_text)
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError("Token invalide.") from error

    expiration_time = token_payload.get("exp", 0)
    if expiration_time <= time.time():
        raise ValueError("Token expiré")

    return token_payload
