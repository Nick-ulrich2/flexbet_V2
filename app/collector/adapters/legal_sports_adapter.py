"""Adaptateur légal des matchs et cotes sportives (The Odds API + repli démo contrôlé)."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.collector.base import BasePlatformScraper, MatchRecord, ScrapeBatch

logger = logging.getLogger(__name__)

THE_ODDS_API_BASE = "https://api.the-odds-api.com/v4"
FetcherFn = Callable[[str, dict[str, Any]], Any]

_DEFAULT_LEAGUES = [
    ("soccer_epl", "Premier League"),
    ("soccer_uefa_champs_league", "UEFA Champions League"),
    ("basketball_nba", "NBA"),
]


def _extract_1x2_from_bookmakers(
    bookmakers: list[dict[str, Any]],
    home_team: str,
    away_team: str,
) -> tuple[float | None, float | None, float | None]:
    """Calcule la moyenne ou la première cote h2h disponible (1 / X / 2)."""
    for bk in bookmakers or []:
        for mkt in bk.get("markets") or []:
            if mkt.get("key") != "h2h":
                continue
            odd_1 = odd_x = odd_2 = None
            for out in mkt.get("outcomes") or []:
                name = str(out.get("name") or "").strip()
                price = out.get("price")
                try:
                    val = float(price)
                except (TypeError, ValueError):
                    continue
                if name == home_team:
                    odd_1 = val
                elif name == away_team:
                    odd_2 = val
                elif name.lower() == "draw":
                    odd_x = val
            if odd_1 is not None or odd_2 is not None:
                return odd_1, odd_x, odd_2
    return None, None, None


class LegalSportsFeedAdapter(BasePlatformScraper):
    """Collecte légale via The Odds API (ou jeu de démonstration propre si aucune clé API)."""

    def __init__(
        self,
        tenant_slug: str = "primebet",
        api_key: str | None = None,
        regions: str = "eu,uk",
        timeout_s: float = 12.0,
        allow_demo_fallback: bool = True,
        fetcher: FetcherFn | None = None,
    ) -> None:
        super().__init__(tenant_slug=tenant_slug)
        self.api_key = (api_key if api_key is not None else os.getenv("ODDS_API_KEY", "")).strip()
        self.regions = regions
        self.timeout_s = timeout_s
        self.allow_demo_fallback = allow_demo_fallback
        self._fetcher = fetcher
        self._session = self._build_session() if fetcher is None else None

    def _build_session(self) -> requests.Session:
        session = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        return session

    def _fetch_sport_odds(self, sport_key: str, errors: list[str]) -> list[MatchRecord]:
        url = f"{THE_ODDS_API_BASE}/sports/{sport_key}/odds"
        params = {
            "apiKey": self.api_key,
            "regions": self.regions,
            "markets": "h2h",
            "oddsFormat": "decimal",
        }
        try:
            if self._fetcher is not None:
                payload = self._fetcher(url, params)
            else:
                assert self._session is not None
                resp = self._session.get(url, params=params, timeout=self.timeout_s)
                resp.raise_for_status()
                payload = resp.json()
        except (requests.RequestException, TimeoutError, ValueError) as exc:
            logger.warning("API sportive (%s) indisponible : %s", sport_key, exc)
            errors.append(f"legal_api({sport_key}): {exc}")
            return []

        if not isinstance(payload, list):
            return []

        now_utc = datetime.now(timezone.utc)
        records: list[MatchRecord] = []
        for ev in payload:
            if not isinstance(ev, dict):
                continue
            home = str(ev.get("home_team") or "").strip()
            away = str(ev.get("away_team") or "").strip()
            ext_id = str(ev.get("id") or f"{sport_key}_{home}_{away}").strip()
            if not home or not away:
                continue

            commence_raw = ev.get("commence_time")
            status = "upcoming"
            if isinstance(commence_raw, str):
                try:
                    dt = datetime.fromisoformat(commence_raw.replace("Z", "+00:00"))
                    if dt <= now_utc:
                        status = "live"
                except ValueError:
                    pass

            odd_1, odd_x, odd_2 = _extract_1x2_from_bookmakers(ev.get("bookmakers") or [], home, away)
            comp = str(ev.get("sport_title") or sport_key)
            records.append(
                MatchRecord(
                    external_match_id=ext_id,
                    competition=comp,
                    home_team=home,
                    away_team=away,
                    kickoff_at_utc=str(commence_raw) if commence_raw else None,
                    match_status=status,
                    match_url=None,
                    odd_1=odd_1,
                    odd_x=odd_x,
                    odd_2=odd_2,
                    pre_match_stats={
                        "source": "the_odds_api_v4",
                        "sport_key": sport_key,
                        "bookmakers_count": len(ev.get("bookmakers") or []),
                    },
                )
            )
        return records

    def _demo_fixtures(self) -> list[MatchRecord]:
        """Jeu d'affiches réalistes hors-ligne utilisé uniquement si ODDS_API_KEY est absente."""
        now = datetime.now(timezone.utc)
        return [
            MatchRecord(
                external_match_id=f"demo_{self.tenant_slug}_pl_1",
                competition="Premier League",
                home_team="Arsenal",
                away_team="Manchester City",
                kickoff_at_utc=(now + timedelta(hours=3)).isoformat(),
                match_status="upcoming",
                odd_1=2.35,
                odd_x=3.40,
                odd_2=2.85,
                pre_match_stats={"source": "demo_seed_no_key", "sport_key": "soccer_epl"},
            ),
            MatchRecord(
                external_match_id=f"demo_{self.tenant_slug}_ucl_1",
                competition="UEFA Champions League",
                home_team="Real Madrid",
                away_team="Liverpool",
                kickoff_at_utc=(now - timedelta(minutes=25)).isoformat(),
                match_status="live",
                odd_1=2.10,
                odd_x=3.55,
                odd_2=3.20,
                pre_match_stats={"source": "demo_seed_no_key", "sport_key": "soccer_uefa_champs_league"},
            ),
            MatchRecord(
                external_match_id=f"demo_{self.tenant_slug}_nba_1",
                competition="NBA",
                home_team="LA Lakers",
                away_team="Boston Celtics",
                kickoff_at_utc=(now + timedelta(hours=8)).isoformat(),
                match_status="upcoming",
                odd_1=2.05,
                odd_x=None,
                odd_2=1.80,
                pre_match_stats={"source": "demo_seed_no_key", "sport_key": "basketball_nba"},
            ),
        ]

    def collect_live_fast(self) -> ScrapeBatch:
        """Voie rapide légale : affiches imminentes / live via API 'upcoming'."""
        errors: list[str] = []
        if not self.api_key and self._fetcher is None:
            msg = "ODDS_API_KEY non configurée : mode démo local utilisé sans appel réseau."
            errors.append(msg)
            matches = [m for m in self._demo_fixtures() if m.match_status == "live"] if self.allow_demo_fallback else []
            return ScrapeBatch(matches=matches, errors=errors)

        matches = self._fetch_sport_odds("upcoming", errors)
        return ScrapeBatch(matches=matches, errors=errors)

    def collect_all(self) -> ScrapeBatch:
        """Voie complète légale : championnats majeurs (matchs + cotes 1X2 officielles)."""
        errors: list[str] = []
        if not self.api_key and self._fetcher is None:
            msg = "ODDS_API_KEY non configurée : mode démo local utilisé sans appel réseau."
            errors.append(msg)
            matches = self._demo_fixtures() if self.allow_demo_fallback else []
            return ScrapeBatch(matches=matches, errors=errors)

        by_id: dict[str, MatchRecord] = {}
        for sport_key, _title in _DEFAULT_LEAGUES:
            for m in self._fetch_sport_odds(sport_key, errors):
                by_id[m.external_match_id] = m

        return ScrapeBatch(matches=list(by_id.values()), errors=errors)
