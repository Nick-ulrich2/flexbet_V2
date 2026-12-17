"""Schémas Pydantic pour la gestion des plateformes multi-marques."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, field_validator, model_validator

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,30}$")
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class TenantCreate(BaseModel):
    """Données requises pour enregistrer une nouvelle plateforme de betting."""

    slug: str
    name: str = Field(min_length=2, max_length=80)
    domain: str = Field(min_length=3, max_length=120)
    country_code: str = Field(min_length=2, max_length=2)
    currency: str = Field(default="USD", min_length=3, max_length=5)
    primary_color: str = "#B10036"
    secondary_color: str = "#18181B"
    payment_methods: list[str] = Field(default_factory=list)
    scraper_adapter: str = Field(default="legal_sports_feed", min_length=2, max_length=60)
    manager_email: str | None = None
    manager_password: str | None = Field(default=None, min_length=8, max_length=128)
    manager_full_name: str | None = Field(default=None, max_length=100)

    @field_validator("slug")
    @classmethod
    def _validate_slug(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _SLUG_RE.match(clean):
            raise ValueError("Le slug doit contenir 2 à 31 caractères (a-z, 0-9, -, _).")
        return clean

    @field_validator("country_code", "currency")
    @classmethod
    def _normalize_upper(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("primary_color", "secondary_color")
    @classmethod
    def _validate_hex(cls, value: str) -> str:
        clean = value.strip().upper()
        if not _HEX_RE.match(clean):
            raise ValueError("Couleur invalide (format attendu : #RRGGBB).")
        return clean

    @field_validator("manager_email")
    @classmethod
    def _validate_manager_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip().lower()
        if not clean:
            return None
        local, sep, domain = clean.partition("@")
        if not sep or not local or "." not in domain:
            raise ValueError("Adresse e-mail du manager invalide.")
        return clean

    @field_validator("manager_full_name")
    @classmethod
    def _clean_manager_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip()
        return clean or None

    @model_validator(mode="after")
    def _validate_manager_pair(self) -> "TenantCreate":
        if self.manager_email and not self.manager_password:
            raise ValueError(
                "Un mot de passe (min. 8 caractères) est requis pour créer le compte manager."
            )
        return self


class TenantOut(BaseModel):
    """Représentation publique d'une plateforme configurée (pour sélecteur login)."""

    id: str
    slug: str
    name: str
    domain: str
    country_code: str
    currency: str
    primary_color: str
    secondary_color: str
    payment_methods: list[str] = Field(default_factory=list)
    scraper_adapter: str
    is_active: bool

    @classmethod
    def from_row(cls, row) -> "TenantOut":
        """Construit un objet validé depuis une ligne SQL."""
        return cls(
            id=row["id"],
            slug=row["slug"],
            name=row["name"],
            domain=row["domain"],
            country_code=row["country_code"],
            currency=row["currency"],
            primary_color=row["primary_color"],
            secondary_color=row["secondary_color"],
            payment_methods=json.loads(row["payment_methods_json"] or "[]"),
            scraper_adapter=row["scraper_adapter"],
            is_active=bool(row["is_active"]),
        )
