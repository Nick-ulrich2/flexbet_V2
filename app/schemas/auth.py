from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    """Données envoyées au login : d'abord la plateforme, puis email et mot de passe."""

    tenant_slug: str = Field(min_length=2, max_length=40)
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=4, max_length=128)
    remember_me: bool = False

    @field_validator("tenant_slug")
    @classmethod
    def _clean_slug(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        value = value.strip().lower()
        if "@" not in value or "." not in value.split("@")[-1]:
            raise ValueError("Email invalide.")
        return value


class UserOut(BaseModel):
    """Profil public utilisateur (sans jamais inclure password_hash)."""

    id: str
    email: str
    full_name: str
    role: str
    tenant_slug: str


class TokenResponse(BaseModel):
    """Réponse renvoyée après connexion réussie."""

    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int | None = None
    remember_me: bool = False
    user: UserOut