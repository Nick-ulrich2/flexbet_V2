"""Client TheSportsDB avec cache disque pour les blasons PNG transparents des équipes.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/ai/poster_exporter.py` lors de la génération d'une
  affiche marketing PNG (`1200x675`).
- Ce qu'il fait : interroge `https://www.thesportsdb.com/api/v1/json/{key}/searchteams.php?t=...`
  pour récupérer le blason transparent (`strBadge` ou `strLogo`) de chaque équipe qui
  s'oppose, puis le met en cache localement dans `data/cache/badges/{slug}.png`.
- Garde-fous :
  - Ignore automatiquement les sports individuels de combat (`combat` / Boxe / MMA).
  - Cache négatif 24h (`_misses.json`) pour ne pas consommer le quota gratuit
    (30 req/min) sur une petite équipe absente de TheSportsDB.
  - Repli silencieux (`None`) si le réseau/DNS échoue : ne bloque jamais la campagne.
"""

from __future__ import annotations

import io
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from app.core.config import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger(__name__)

DEFAULT_BADGE_CACHE_DIR = PROJECT_ROOT / "data" / "cache" / "badges"
_MISSES_FILE = "_misses.json"
_MISS_TTL_SECONDS = 86_400.0  # 24 heures
_BADGE_MAX_SIZE = 220

_THEME_TO_SPORTSDB_SPORT: dict[str, tuple[str, ...]] = {
    "football": ("soccer",),
    "basketball": ("basketball",),
    "american_football": ("american football",),
    "hockey": ("ice hockey", "hockey"),
    "rugby": ("rugby", "australian football"),
    "handball": ("handball",),
    "cricket": ("cricket",),
    "baseball": ("baseball",),
    "tennis": ("tennis",),
}


def _slugify_team(team_name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (team_name or "").lower()).strip("_") or "team"


def _load_misses(cache_dir: Path) -> dict[str, float]:
    path = cache_dir / _MISSES_FILE
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): float(v) for k, v in data.items()}
    except (OSError, ValueError, TypeError):
        pass
    return {}


def _record_miss(cache_dir: Path, slug: str) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        misses = _load_misses(cache_dir)
        now = time.time()
        cleaned = {k: v for k, v in misses.items() if (now - v) < _MISS_TTL_SECONDS}
        cleaned[slug] = now
        (cache_dir / _MISSES_FILE).write_text(json.dumps(cleaned, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _is_recent_miss(cache_dir: Path, slug: str) -> bool:
    ts = _load_misses(cache_dir).get(slug)
    return ts is not None and (time.time() - ts) < _MISS_TTL_SECONDS


def _pick_best_team_match(teams: list[dict[str, Any]], team_name: str, theme_name: str) -> dict[str, Any] | None:
    """Sélectionne la meilleure équipe TheSportsDB selon le nom et le sport."""
    target = (team_name or "").strip().lower()
    expected_sports = _THEME_TO_SPORTSDB_SPORT.get(theme_name, ())

    best_score = -1
    best_item: dict[str, Any] | None = None
    for item in teams:
        if not isinstance(item, dict):
            continue
        badge_url = str(item.get("strBadge") or item.get("strLogo") or "").strip()
        if not badge_url:
            continue
        str_team = str(item.get("strTeam") or "").strip().lower()
        str_alt = str(item.get("strTeamAlternate") or "").strip().lower()
        str_short = str(item.get("strTeamShort") or "").strip().lower()
        str_sport = str(item.get("strSport") or "").strip().lower()

        score = 1
        if target == str_team:
            score += 10
        elif target and (target in str_team or str_team in target):
            score += 5
        if target and str_alt and target in str_alt:
            score += 4
        if target and str_short and target == str_short:
            score += 3
        if expected_sports and any(sp in str_sport for sp in expected_sports):
            score += 6
        if str(item.get("strBadge") or "").strip():
            score += 2

        if score > best_score:
            best_score = score
            best_item = item
    return best_item


def fetch_team_badge(
    team_name: str,
    theme_name: str = "football",
    settings: Settings | None = None,
    cache_dir: Path | None = None,
) -> Image.Image | None:
    """Retourne le blason PNG RGBA d'une équipe (cache disque + TheSportsDB V1) ou `None`."""
    clean_name = (team_name or "").strip()
    if not clean_name or theme_name == "combat":
        return None

    resolved_cache = cache_dir or DEFAULT_BADGE_CACHE_DIR
    slug = _slugify_team(clean_name)
    cached_path = resolved_cache / f"{slug}.png"

    if cached_path.exists() and cached_path.stat().st_size > 200:
        try:
            with Image.open(cached_path) as img:
                return img.convert("RGBA").copy()
        except OSError:
            pass

    if _is_recent_miss(resolved_cache, slug):
        return None

    cfg = settings or get_settings()
    api_key = (cfg.thesportsdb_api_key or "").strip()
    if not api_key:
        return None

    search_url = f"https://www.thesportsdb.com/api/v1/json/{api_key}/searchteams.php"
    try:
        resolved_cache.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=6.0) as client:
            resp: httpx.Response | None = None
            for attempt in range(2):
                try:
                    resp = client.get(search_url, params={"t": clean_name})
                    break
                except (httpx.HTTPError, OSError) as exc:
                    logger.debug("Tentative TheSportsDB %d/2 échouée pour '%s' : %s", attempt + 1, clean_name, exc)
                    if attempt == 0:
                        time.sleep(0.3)
            if resp is None or resp.status_code != 200:
                return None

            payload = resp.json() or {}
            teams = payload.get("teams")
            if not isinstance(teams, list) or not teams:
                # Seul un 200 vide est mis en cache négatif (jamais une coupure DNS).
                _record_miss(resolved_cache, slug)
                return None

            best = _pick_best_team_match(teams, clean_name, theme_name)
            if best is None:
                _record_miss(resolved_cache, slug)
                return None

            badge_url = str(best.get("strBadge") or best.get("strLogo") or "").strip()
            if not badge_url:
                _record_miss(resolved_cache, slug)
                return None

            img_resp = client.get(badge_url)
            if img_resp.status_code != 200 or not img_resp.content:
                return None

            with Image.open(io.BytesIO(img_resp.content)) as loaded:
                rgba = loaded.convert("RGBA")
                rgba.thumbnail((_BADGE_MAX_SIZE, _BADGE_MAX_SIZE), Image.Resampling.LANCZOS)
                rgba.save(cached_path, "PNG", optimize=True)
                return rgba.copy()
    except Exception as exc:
        logger.debug("Blason TheSportsDB ignoré pour '%s' : %s", clean_name, exc)
        return None
