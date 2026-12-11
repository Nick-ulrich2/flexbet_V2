"""Contrat générique multi-plateformes pour tous les adaptateurs de scraping."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field, field_validator

_ALLOWED_MATCH_STATUSES = {"upcoming", "live", "finished"}


class MatchRecord(BaseModel):
    """Format standard d'un match (pré-match ou live) pour toute enseigne."""

    external_match_id: str = Field(min_length=1, max_length=120)
    competition: str = Field(min_length=1, max_length=150)
    home_team: str = Field(min_length=1, max_length=120)
    away_team: str = Field(min_length=1, max_length=120)
    kickoff_at_utc: str | None = None
    match_status: str = "upcoming"  # upcoming | live | finished
    match_url: str | None = None
    odd_1: float | None = None
    odd_x: float | None = None
    odd_2: float | None = None
    pre_match_stats: dict[str, Any] = Field(default_factory=dict)

    @field_validator("match_status")
    @classmethod
    def _validate_status(cls, value: str) -> str:
        clean = value.strip().lower()
        if clean not in _ALLOWED_MATCH_STATUSES:
            raise ValueError("Statut match invalide.")
        return clean


class PromotionRecord(BaseModel):
    """Format standard d'une promotion active sur le site."""

    title: str = Field(min_length=1, max_length=200)
    category: str = "Other"
    summary: str = ""
    promo_url: str | None = None
    is_free_bet: bool = False

    @classmethod
    def detect_free_bet(cls, title: str, summary: str) -> bool:
        """Retourne True si l'offre parle de Free Bet."""
        text = f"{title} {summary}".lower()
        return "free bet" in text or "freebet" in text


class CasinoGameRecord(BaseModel):
    """Format standard d'un jeu casino / crash / virtuel."""

    name: str = Field(min_length=1, max_length=160)
    category: str = "Crash Games"
    min_stake_usd: float | None = None
    max_win_usd: float | None = None
    game_url: str | None = None
    priority: int = 0


class ScrapeBatch(BaseModel):
    """Lot complet renvoyé par un adaptateur lors d'une collecte."""

    matches: list[MatchRecord] = Field(default_factory=list)
    promotions: list[PromotionRecord] = Field(default_factory=list)
    casino_games: list[CasinoGameRecord] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    def summary_counts(self) -> dict[str, int]:
        """Retourne le résumé chiffré du lot collecté."""
        return {
            "matches": len(self.matches),
            "promotions": len(self.promotions),
            "casino_games": len(self.casino_games),
            "errors": len(self.errors),
        }


class BasePlatformScraper(ABC):
    """Classe mère : chaque marque (Primebet, Wandabet...) doit implémenter collect_all()."""

    def __init__(self, tenant_slug: str) -> None:
        self.tenant_slug = tenant_slug

    @abstractmethod
    def collect_all(self) -> ScrapeBatch:
        """Collecte matchs, promotions et jeux casino sans faire planter tout le lot en cas d'erreur partielle."""
        raise NotImplementedError
