"""Adaptateur légal des matchs et cotes sportives (The Odds API + repli démo contrôlé)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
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
    ("soccer_uefa_europa_league", "UEFA Europa League"),
    ("soccer_uefa_europa_conference_league", "UEFA Europa Conference League"),
    ("soccer_france_ligue_one", "Ligue 1 - France"),
    ("soccer_spain_la_liga", "La Liga - Spain"),
    ("soccer_italy_serie_a", "Serie A - Italy"),
    ("soccer_germany_bundesliga", "Bundesliga - Germany"),
    ("soccer_portugal_primeira_liga", "Primeira Liga - Portugal"),
    ("soccer_netherlands_eredivisie", "Dutch Eredivisie"),
    ("soccer_turkey_super_league", "Turkey Super League"),
    ("soccer_saudi_arabia_pro_league", "Saudi Pro League"),
    ("basketball_nba", "NBA"),
    ("basketball_euroleague", "Basketball Euroleague"),
    ("americanfootball_nfl", "NFL"),
    ("icehockey_nhl", "NHL"),
    ("mma_mixed_martial_arts", "MMA"),
    ("boxing_boxing", "Boxing"),
]

_SPORT_GROUP_LABELS_FR: dict[str, str] = {
    "soccer": "Football",
    "basketball": "Basketball",
    "americanfootball": "Football américain",
    "icehockey": "Hockey sur glace",
    "mma": "MMA",
    "boxing": "Boxe",
    "rugbyleague": "Rugby",
    "rugbyunion": "Rugby",
    "cricket": "Cricket",
    "handball": "Handball",
    "aussierules": "Football australien",
    "tennis": "Tennis",
}


def infer_sport_group(sport_key: str, raw_group: str | None = None) -> str:
    """Retourne un libellé de discipline lisible en français à partir de la clé The Odds API."""
    prefix = (sport_key or "").split("_", 1)[0].lower()
    if prefix in _SPORT_GROUP_LABELS_FR:
        return _SPORT_GROUP_LABELS_FR[prefix]
    if raw_group:
        return str(raw_group)
    return "Autres sports"


def _extract_scores_for_teams(
    scores_list: Any,
    home_team: str,
    away_team: str,
) -> tuple[str | None, str | None]:
    """Extrait le score domicile / extérieur depuis le tableau scores de The Odds API."""
    if not isinstance(scores_list, list):
        return None, None
    home_score: str | None = None
    away_score: str | None = None
    home_low = home_team.strip().lower()
    away_low = away_team.strip().lower()
    for item in scores_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        raw_score = item.get("score")
        if raw_score is None or str(raw_score).strip() == "":
            continue
        score_str = str(raw_score).strip()
        if name == home_team or name.lower() == home_low:
            home_score = score_str
        elif name == away_team or name.lower() == away_low:
            away_score = score_str
    return home_score, away_score


def _extract_bookmakers_details(
    bookmakers: list[dict[str, Any]],
    home_team: str,
    away_team: str,
) -> tuple[float | None, float | None, float | None, str | None, list[dict[str, Any]]]:
    """Extrait les cotes 1 / X / 2 ainsi que le premier bookmaker et un aperçu multi-bookmakers."""
    best_1: float | None = None
    best_x: float | None = None
    best_2: float | None = None
    best_bk: str | None = None
    preview: list[dict[str, Any]] = []

    for bk in bookmakers or []:
        bk_title = str(bk.get("title") or bk.get("key") or "").strip()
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
                if best_bk is None:
                    best_1, best_x, best_2 = odd_1, odd_x, odd_2
                    best_bk = bk_title or None
                if len(preview) < 4 and bk_title:
                    preview.append({"name": bk_title, "1": odd_1, "X": odd_x, "2": odd_2})
    return best_1, best_x, best_2, best_bk, preview


def _extract_1x2_from_bookmakers(
    bookmakers: list[dict[str, Any]],
    home_team: str,
    away_team: str,
) -> tuple[float | None, float | None, float | None]:
    """Calcule la première cote h2h disponible (1 / X / 2)."""
    odd_1, odd_x, odd_2, _bk_name, _preview = _extract_bookmakers_details(bookmakers, home_team, away_team)
    return odd_1, odd_x, odd_2


class LegalSportsFeedAdapter(BasePlatformScraper):
    """Collecte légale via The Odds API (ou jeu de démonstration propre si aucune clé API)."""

    def __init__(
        self,
        tenant_slug: str = "primebet",
        api_key: str | None = None,
        regions: str = "eu",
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
        self.last_quota: dict[str, int | None] = {
            "remaining": None,
            "used": None,
            "last_cost": None,
        }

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

    def _update_quota_from_headers(self, headers: Any) -> None:
        if not headers:
            return
        for hdr_name, key in (
            ("x-requests-remaining", "remaining"),
            ("x-requests-used", "used"),
            ("x-requests-last", "last_cost"),
        ):
            raw = headers.get(hdr_name)
            if raw is not None:
                try:
                    self.last_quota[key] = int(float(str(raw).strip()))
                except (TypeError, ValueError):
                    pass

    def fetch_active_sports(self, include_outrights: bool = False) -> list[dict[str, Any]]:
        """Liste toutes les compétitions actives sur The Odds API (appel gratuit : 0 crédit)."""
        if not self.api_key and self._fetcher is None:
            return [
                {
                    "key": "soccer_epl",
                    "group": "Soccer",
                    "group_fr": "Football",
                    "title": "Premier League",
                    "description": "English Premier League",
                    "active": True,
                    "has_outrights": False,
                },
                {
                    "key": "soccer_uefa_champs_league",
                    "group": "Soccer",
                    "group_fr": "Football",
                    "title": "UEFA Champions League",
                    "description": "European Champions League",
                    "active": True,
                    "has_outrights": False,
                },
                {
                    "key": "basketball_nba",
                    "group": "Basketball",
                    "group_fr": "Basketball",
                    "title": "NBA",
                    "description": "US Basketball",
                    "active": True,
                    "has_outrights": False,
                },
            ]

        url = f"{THE_ODDS_API_BASE}/sports"
        params: dict[str, Any] = {"apiKey": self.api_key}
        try:
            if self._fetcher is not None:
                payload = self._fetcher(url, params)
            else:
                assert self._session is not None
                resp = self._session.get(url, params=params, timeout=self.timeout_s)
                self._update_quota_from_headers(resp.headers)
                resp.raise_for_status()
                payload = resp.json()
        except (requests.RequestException, TimeoutError, ValueError) as exc:
            logger.warning("Catalogue sports The Odds API indisponible : %s", exc)
            return []

        if not isinstance(payload, list):
            return []

        sports: list[dict[str, Any]] = []
        for item in payload:
            if not isinstance(item, dict) or not item.get("active"):
                continue
            has_outrights = bool(item.get("has_outrights"))
            if not include_outrights and has_outrights:
                continue
            key = str(item.get("key") or "").strip()
            if not key:
                continue
            raw_group = str(item.get("group") or "").strip()
            sports.append(
                {
                    "key": key,
                    "group": raw_group,
                    "group_fr": infer_sport_group(key, raw_group),
                    "title": str(item.get("title") or key).strip(),
                    "description": str(item.get("description") or "").strip(),
                    "active": True,
                    "has_outrights": has_outrights,
                }
            )
        return sports

    def _fetch_sport_odds(
        self,
        sport_key: str,
        errors: list[str],
        session: requests.Session | None = None,
    ) -> list[MatchRecord]:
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
                active_sess = session or self._session
                assert active_sess is not None
                resp = active_sess.get(url, params=params, timeout=self.timeout_s)
                self._update_quota_from_headers(resp.headers)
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

            bookmakers = ev.get("bookmakers") or []
            odd_1, odd_x, odd_2, best_bk, bk_preview = _extract_bookmakers_details(bookmakers, home, away)
            ev_sport_key = str(ev.get("sport_key") or sport_key).strip()
            comp = str(ev.get("sport_title") or ev_sport_key)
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
                        "sport_key": ev_sport_key,
                        "sport_group": infer_sport_group(ev_sport_key),
                        "bookmakers_count": len(bookmakers),
                        "best_bookmaker": best_bk,
                        "bookmakers": bk_preview,
                    },
                )
            )
        return records

    def fetch_sport_scores(
        self,
        sport_key: str,
        errors: list[str],
        days_from: int | None = None,
        session: requests.Session | None = None,
    ) -> list[MatchRecord]:
        """Récupère les scores en direct et le statut terminé sur /v4/sports/{sport}/scores."""
        clean_key = (sport_key or "").strip()
        if not clean_key or clean_key == "upcoming":
            return []

        url = f"{THE_ODDS_API_BASE}/sports/{clean_key}/scores"
        params: dict[str, Any] = {"apiKey": self.api_key}
        if days_from is not None:
            params["daysFrom"] = int(days_from)

        try:
            if self._fetcher is not None:
                payload = self._fetcher(url, params)
            else:
                active_sess = session or self._session
                assert active_sess is not None
                resp = active_sess.get(url, params=params, timeout=self.timeout_s)
                self._update_quota_from_headers(resp.headers)
                resp.raise_for_status()
                payload = resp.json()
        except (requests.RequestException, TimeoutError, ValueError) as exc:
            logger.warning("Scores sportifs (%s) indisponibles : %s", clean_key, exc)
            errors.append(f"legal_scores({clean_key}): {exc}")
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
            ext_id = str(ev.get("id") or f"{clean_key}_{home}_{away}").strip()
            if not home or not away:
                continue

            completed = bool(ev.get("completed"))
            scores_raw = ev.get("scores")
            home_score, away_score = _extract_scores_for_teams(scores_raw, home, away)
            commence_raw = ev.get("commence_time")
            started = False
            if isinstance(commence_raw, str):
                try:
                    dt = datetime.fromisoformat(commence_raw.replace("Z", "+00:00"))
                    started = dt <= now_utc
                except ValueError:
                    pass

            # Ne remonter que les matchs en direct, terminés ou déjà dotés d'un score
            if not completed and not started and home_score is None and away_score is None:
                continue

            if completed:
                status = "finished"
            elif started or home_score is not None or away_score is not None:
                status = "live"
            else:
                status = "upcoming"

            ev_sport_key = str(ev.get("sport_key") or clean_key).strip()
            comp = str(ev.get("sport_title") or ev_sport_key)
            last_update = str(ev.get("last_update") or "").strip() or None
            records.append(
                MatchRecord(
                    external_match_id=ext_id,
                    competition=comp,
                    home_team=home,
                    away_team=away,
                    kickoff_at_utc=str(commence_raw) if commence_raw else None,
                    match_status=status,
                    match_url=None,
                    odd_1=None,
                    odd_x=None,
                    odd_2=None,
                    pre_match_stats={
                        "source": "the_odds_api_v4",
                        "sport_key": ev_sport_key,
                        "sport_group": infer_sport_group(ev_sport_key),
                        "live_score": {
                            "home": home_score,
                            "away": away_score,
                            "completed": completed,
                            "last_update": last_update,
                        },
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
                pre_match_stats={"source": "demo_seed_no_key", "sport_key": "soccer_epl", "sport_group": "Football"},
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
                pre_match_stats={
                    "source": "demo_seed_no_key",
                    "sport_key": "soccer_uefa_champs_league",
                    "sport_group": "Football",
                    "live_score": {
                        "home": "1",
                        "away": "1",
                        "completed": False,
                        "last_update": now.isoformat(),
                    },
                },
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
                pre_match_stats={"source": "demo_seed_no_key", "sport_key": "basketball_nba", "sport_group": "Basketball"},
            ),
        ]

    @staticmethod
    def _merge_score_into_record(existing: MatchRecord, score_rec: MatchRecord) -> MatchRecord:
        merged_stats = {**(existing.pre_match_stats or {}), **(score_rec.pre_match_stats or {})}
        return existing.model_copy(
            update={
                "match_status": score_rec.match_status,
                "pre_match_stats": merged_stats,
            }
        )

    def collect_live_fast(
        self,
        extra_live_sport_keys: list[str] | None = None,
        include_scores: bool = True,
    ) -> ScrapeBatch:
        """Voie rapide légale : affiches imminentes / live ('upcoming') + scores en direct."""
        errors: list[str] = []
        if not self.api_key and self._fetcher is None:
            msg = "ODDS_API_KEY non configurée : mode démo local utilisé sans appel réseau."
            errors.append(msg)
            matches = [m for m in self._demo_fixtures() if m.match_status == "live"] if self.allow_demo_fallback else []
            return ScrapeBatch(matches=matches, errors=errors)

        by_id: dict[str, MatchRecord] = {}
        for m in self._fetch_sport_odds("upcoming", errors):
            by_id[m.external_match_id] = m

        if include_scores:
            candidate_keys: list[str] = []
            seen_keys: set[str] = set()
            for m in by_id.values():
                sk = str((m.pre_match_stats or {}).get("sport_key") or "").strip()
                if sk and sk != "upcoming" and sk not in seen_keys and m.match_status == "live":
                    seen_keys.add(sk)
                    candidate_keys.append(sk)
            for sk in extra_live_sport_keys or []:
                clean_sk = str(sk or "").strip()
                if clean_sk and clean_sk != "upcoming" and clean_sk not in seen_keys:
                    seen_keys.add(clean_sk)
                    candidate_keys.append(clean_sk)

            # Plafonné à 8 ligues max par clic pour protéger le quota mensuel gratuit
            for sk in candidate_keys[:8]:
                for s_rec in self.fetch_sport_scores(sk, errors):
                    if s_rec.external_match_id in by_id:
                        by_id[s_rec.external_match_id] = self._merge_score_into_record(
                            by_id[s_rec.external_match_id],
                            s_rec,
                        )
                    else:
                        by_id[s_rec.external_match_id] = s_rec

        return ScrapeBatch(matches=list(by_id.values()), errors=errors)

    def collect_sport(self, sport_key: str, include_scores: bool = True) -> ScrapeBatch:
        """Collecte une compétition unique (cotes + score si un match est en direct)."""
        clean_key = (sport_key or "").strip()
        if not clean_key:
            return self.collect_live_fast()
        errors: list[str] = []
        if not self.api_key and self._fetcher is None:
            msg = "ODDS_API_KEY non configurée : mode démo local utilisé sans appel réseau."
            errors.append(msg)
            matches = [
                m
                for m in self._demo_fixtures()
                if (m.pre_match_stats or {}).get("sport_key") == clean_key
            ] if self.allow_demo_fallback else []
            return ScrapeBatch(matches=matches, errors=errors)

        by_id: dict[str, MatchRecord] = {}
        for m in self._fetch_sport_odds(clean_key, errors):
            by_id[m.external_match_id] = m

        has_live = any(m.match_status == "live" for m in by_id.values())
        if include_scores and clean_key != "upcoming" and has_live:
            for s_rec in self.fetch_sport_scores(clean_key, errors):
                if s_rec.external_match_id in by_id:
                    by_id[s_rec.external_match_id] = self._merge_score_into_record(
                        by_id[s_rec.external_match_id],
                        s_rec,
                    )
                else:
                    by_id[s_rec.external_match_id] = s_rec

        return ScrapeBatch(matches=list(by_id.values()), errors=errors)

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

    def collect_every_active_sport(self) -> ScrapeBatch:
        """Synchronise TOUTES les compétitions actives H2H + les matchs en direct ('upcoming')."""
        errors: list[str] = []
        if not self.api_key and self._fetcher is None:
            msg = "ODDS_API_KEY non configurée : mode démo local utilisé sans appel réseau."
            errors.append(msg)
            matches = self._demo_fixtures() if self.allow_demo_fallback else []
            return ScrapeBatch(matches=matches, errors=errors)

        active_sports = self.fetch_active_sports(include_outrights=False)
        keys_to_fetch = ["upcoming"] + [
            s["key"] for s in active_sports if s.get("key") and s["key"] != "upcoming"
        ]
        if len(keys_to_fetch) == 1:
            keys_to_fetch.extend(k for k, _ in _DEFAULT_LEAGUES if k not in keys_to_fetch)

        by_id: dict[str, MatchRecord] = {}
        if self._fetcher is not None:
            for key in keys_to_fetch:
                for m in self._fetch_sport_odds(key, errors):
                    by_id[m.external_match_id] = m
        else:
            def _worker(sport_k: str) -> tuple[list[MatchRecord], list[str]]:
                local_err: list[str] = []
                sess = self._build_session()
                try:
                    recs = self._fetch_sport_odds(sport_k, local_err, session=sess)
                finally:
                    sess.close()
                return recs, local_err

            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(_worker, key) for key in keys_to_fetch]
                for fut in as_completed(futures):
                    recs, local_err = fut.result()
                    errors.extend(local_err)
                    for m in recs:
                        by_id[m.external_match_id] = m

        return ScrapeBatch(matches=list(by_id.values()), errors=errors)
