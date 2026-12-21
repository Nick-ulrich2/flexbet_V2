"""Outils partagés par tous les routeurs FastAPI (réglages actifs et contrôle d'accès).

CONTEXTE DANS LE PROJET :
- Qui utilise ce fichier ? Tous les fichiers de `app/routers/` (`auth.py`, `market.py`,
  `churn.py`, `campaigns.py`, `emails.py`, `tenants.py`).
- Pourquoi c'est vital pour la sécurité ? La fonction `authorize_workspace` vérifie
  systématiquement DEUX choses avant de renvoyer la moindre donnée :
  1. Que l'utilisateur est bien connecté (jeton valide et non révoqué).
  2. Qu'il a le droit de lire la plateforme demandée dans l'URL (un manager de la
     Plateforme Bet 1 est bloqué avec une erreur 403 s'il tente d'ouvrir Bet 2).
- En cas d'erreur 401/403 inattendue, quoi vérifier ? Que le navigateur envoie bien
  l'en-tête `Authorization: Bearer <token>` et que l'utilisateur appartient à la marque.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.services.auth_service import AuthError, get_current_user_from_header

# Nom du cookie HttpOnly posé lors de la connexion pour protéger la session côté navigateur.
AUTH_COOKIE_NAME = "koraiq_access_token"


def resolve_auth_header(
    authorization: str | None,
    cookie_token: str | None,
) -> str | None:
    """Accepte soit l'en-tête `Authorization: Bearer ...`, soit le cookie HttpOnly sécurisé."""
    if authorization and authorization.strip():
        return authorization
    if cookie_token and cookie_token.strip():
        return f"Bearer {cookie_token.strip()}"
    return None


@dataclass
class AppRuntime:
    """Regroupe les réglages de l'application passés à chaque routeur au démarrage."""

    active_db_url: str
    settings: Settings
    # Les 5 champs *_override servent seulement pendant les tests automatisés.
    scraper_override: Any = None
    dataset_path_override: Path | None = None
    models_dir_override: Path | None = None
    strategy_generator_override: Any = None
    exports_dir_override: Path | None = None
    # Limite de sécurité pour éviter qu'un upload géant ne sature le serveur.
    max_csv_upload_bytes: int = 10 * 1024 * 1024

    def authorize_workspace(
        self,
        slug: str,
        authorization: str | None,
        cookie_token: str | None = None,
    ) -> tuple[str, dict[str, Any], Any]:
        """Vérifie le jeton de connexion et bloque tout accès à une autre plateforme."""
        normalized_platform_slug = slug.strip().lower()
        effective_auth_header = resolve_auth_header(authorization, cookie_token)

        connected_user, decoded_token_data = get_current_user_from_header(
            self.active_db_url,
            effective_auth_header,
            self.settings,
        )

        # Seul l'administrateur groupe (`group_admin`) peut consulter plusieurs marques.
        user_belongs_to_other_brand = decoded_token_data.get("tenant_slug") != normalized_platform_slug
        if connected_user.role != "group_admin" and user_belongs_to_other_brand:
            raise AuthError("Accès interdit hors de votre marque active.", status_code=403)

        return normalized_platform_slug, decoded_token_data, connected_user
