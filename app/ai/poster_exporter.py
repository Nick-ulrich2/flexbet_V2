"""Générateur d'affiches publicitaires B2C carrées (PNG 1080x1080) — 5 templates dynamiques.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/strategy_service.py` lors de la création
  d'une campagne (`POST /api/v1/workspace/{slug}/campaigns/generate`).
- Ce qu'il produit : un vrai flyer sportif carré (`1080x1080` PNG, idéal pour
  WhatsApp, Instagram, Facebook, e-mail et l'aperçu Kora) :
  - **5 mises en page en rotation** inspirées de vrais flyers Match Day :
    1. `diagonal_clash` (bande diagonale + gros MATCH DAY + blasons 165px + VS hexagonal + chevrons),
    2. `stadium_hero` (stade plein cadre + blasons 180px face à face + date/heure XXL),
    3. `vertical_split` (split vertical couleur marque / photo + MATCH DAY géant + chevrons),
    4. `banner_crest` (fanion en pointe en haut avec logo ligue & horaire + blasons 165px + chevrons),
    5. `gameweek_slate` (affiche multi-matchs empilant jusqu'à 3 rencontres phares avec blasons).
  - **Photos Unsplash lumineuses** (cache `v3_`, filtre sémantique anti-hors-sujet, retries DNS,
    registre anti-répétition `_recent_ids.json`, couverture des 58 compétitions de la base).
  - **Blasons PNG transparents** des équipes (`searchteams.php`) et logo officiel de la compétition
    (`lookupleague.php`) via TheSportsDB avec cache disque et repli propre sans blason (Boxe/MMA).
  - **Accroche punchy + texte marketing CTA persuasif + bouton d'action** + cotes officielles + paiements locaux +
    nom commercial de la **plateforme de paris** (jamais `play.kora.ai`) + pictogramme rond `-18`.
"""

from __future__ import annotations

import io
import json
import logging
import math
import re
import secrets
import time
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from app.ai.schemas import MarketingBriefV2
from app.ai.team_badges import fetch_league_badge, fetch_team_badge
from app.core.config import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger(__name__)

POSTER_WIDTH = 1080
POSTER_HEIGHT = 1080
DEFAULT_UNSPLASH_CACHE_DIR = PROJECT_ROOT / "data" / "cache" / "unsplash"

PosterLayout = Literal[
    "diagonal_clash",
    "stadium_hero",
    "vertical_split",
    "banner_crest",
    "gameweek_slate",
]
_SINGLE_MATCH_LAYOUTS: tuple[PosterLayout, ...] = (
    "diagonal_clash",
    "stadium_hero",
    "vertical_split",
    "banner_crest",
)
_ALL_LAYOUTS: tuple[PosterLayout, ...] = (*_SINGLE_MATCH_LAYOUTS, "gameweek_slate")
_LEGACY_LAYOUT_ALIASES: dict[str, PosterLayout] = {
    "matchday_stadium": "stadium_hero",
    "diagonal_split": "diagonal_clash",
    "diagonal_split_reverse": "vertical_split",
    "center_hero": "banner_crest",
    "live_electric": "diagonal_clash",
}

_RECENT_IDS_FILE = "_recent_ids.json"
_MAX_RECENT_IDS = 30
_MAX_CACHED_IMAGES = 150
_LAST_LAYOUT_USED: str | None = None

# Requêtes Unsplash courtes (2-3 mots, zéro mot "college") couvrant tous les sports.
_UNSPLASH_QUERY_POOLS: dict[str, list[str]] = {
    "combat": ["boxing match", "boxing ring", "mma fighting", "boxer ring", "kickboxing ring"],
    "american_football": ["american football", "nfl stadium", "american football player", "american football field"],
    "football": ["soccer match", "football stadium", "soccer stadium", "soccer players", "football fans stadium"],
    "basketball": ["basketball game", "basketball court", "basketball arena", "basketball player"],
    "hockey": ["ice hockey", "ice hockey game", "hockey rink", "ice hockey player"],
    "rugby": ["rugby match", "rugby stadium", "rugby players", "rugby field"],
    "handball": ["handball match", "handball court", "handball player", "indoor sports arena"],
    "cricket": ["cricket match", "cricket stadium", "cricket pitch", "cricket player"],
    "tennis": ["tennis match", "tennis court", "tennis stadium", "tennis player"],
    "baseball": ["baseball game", "baseball stadium", "baseball field", "baseball player"],
    "casino": ["casino roulette", "poker chips", "casino neon", "casino table"],
    "vip": ["sports stadium lights", "championship stadium", "packed sports stadium"],
}

_BANNED_PHOTO_TERMS = (
    "graduation", "commencement", "folding chair", "chair", "chairs", "wedding",
    "ceremony", "concert", "music", "dog", "cat", "food", "coffee", "laptop",
    "office", "kitchen", "flower", "cartoon", "illustration", "drawing", "toy",
    "empty seats", "parking",
)

_THEME_POSITIVE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "combat": ("box", "ring", "fight", "mma", "glove", "punch", "ufc", "bout", "kickbox", "cage", "martial", "wrestl", "fighter"),
    "american_football": ("football", "nfl", "helmet", "quarterback", "touchdown", "stadium", "turf", "yard", "gridiron", "tackle", "player"),
    "football": ("soccer", "football", "pitch", "stadium", "goal", "ball", "match", "crowd", "fans", "field", "player"),
    "basketball": ("basketball", "hoop", "court", "arena", "dunk", "ball", "game", "player", "stadium"),
    "hockey": ("hockey", "ice", "rink", "puck", "stick", "skater", "arena", "goalie"),
    "rugby": ("rugby", "stadium", "field", "pitch", "player", "ball", "match", "scrum", "tackle"),
    "handball": ("handball", "court", "arena", "indoor", "ball", "player", "goal", "match"),
    "cricket": ("cricket", "pitch", "stadium", "bat", "wicket", "ball", "oval", "match"),
    "tennis": ("tennis", "court", "racket", "net", "ball", "stadium", "match", "player"),
    "baseball": ("baseball", "ballpark", "diamond", "pitcher", "batter", "stadium", "field", "mlb"),
    "casino": ("casino", "roulette", "poker", "chip", "slot", "card", "blackjack", "neon", "dice"),
    "vip": ("stadium", "arena", "crowd", "trophy", "floodlight", "spotlight", "field", "match"),
}

_FORBIDDEN_CRM_TERMS = (
    "dormant", "à risque", "a risque", "at risk", "at-risk", "churn",
    "relancer", "réactiver", "reactiver", "reactivate", "segment",
    "tous les profils", "all profiles", "critique", "modéré", "modere",
    "jeu responsable", "responsible gaming", "offre de la campagne",
    "campaign offer", "match phare", "featured match", "cahier des charges",
)

_FR_MONTHS = {
    1: "JANV.", 2: "FÉV.", 3: "MARS", 4: "AVR.", 5: "MAI", 6: "JUIN",
    7: "JUIL.", 8: "AOÛT", 9: "SEPT.", 10: "OCT.", 11: "NOV.", 12: "DÉC.",
}
_EN_MONTHS = {
    1: "JAN", 2: "FEB", 3: "MAR", 4: "APR", 5: "MAY", 6: "JUN",
    7: "JUL", 8: "AUG", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC",
}

# Accroches punchy + texte marketing persuasif guidant le Call-to-Action — FR / EN.
_B2C_VARIANTS_FR: dict[str, list[tuple[str, str, str]]] = {
    "live": [
        ("LE MATCH S'EMBALLE !", "Les cotes évoluent à chaque action. Validez votre pari en direct avant le prochain but !", "PARIER EN DIRECT"),
        ("TOUT SE JOUE MAINTENANT !", "Profitez de la tension du live et saisissez les meilleures cotes instantanément.", "MISER EN LIVE"),
        ("ADRÉNALINE EN DIRECT !", "Le moment décisif approche. Placez votre pronostic live et vibrez à chaque seconde.", "JOUER EN DIRECT"),
    ],
    "football": [
        ("SOIRÉE DE GRAND FOOTBALL !", "Votre pronostic peut faire la différence ce soir. Placez votre mise avant le coup d'envoi !", "PARIER MAINTENANT"),
        ("FAITES VIBRER LE STADE !", "Cotes officielles et paiements rapides : entrez dans le match et visez la victoire.", "JOUER MAINTENANT"),
        ("L'HEURE DU GRAND CHOC !", "Faites confiance à votre instinct et validez votre ticket avant le sifflet initial.", "TENTER MA CHANCE"),
        ("VIVEZ CHAQUE BUT !", "Misez sur votre favori ce soir et profitez d'une expérience de pari rapide et sécurisée.", "ENTRER DANS LE JEU"),
    ],
    "american_football": [
        ("CHAQUE YARD COMPTE !", "Les cotes {comp} sont ouvertes. Soutenez votre équipe favorite jusqu'au touchdown final !", "PARIER MAINTENANT"),
        ("PRÊT POUR LE TOUCHDOWN ?", "Choisissez votre vainqueur avant le coup d'envoi et vivez chaque action à fond.", "JOUER MAINTENANT"),
        ("DUEL SOUS HAUTE TENSION !", "Analysez l'affiche du soir, validez votre mise et décrochez votre victoire.", "CHOISIR MON CAMP"),
    ],
    "basketball": [
        ("LE PARQUET S'ENFLAMME !", "Saisissez les cotes avant l'entre-deux et misez sur l'équipe qui fera la différence.", "PARIER MAINTENANT"),
        ("MONEY TIME CE SOIR !", "Deux équipes, un seul vainqueur. Validez votre ticket et vivez chaque panier décisif.", "JOUER MAINTENANT"),
    ],
    "combat": [
        ("LE GONG VA RETENTIR !", "Choisissez votre champion avant le round 1 et profitez des meilleures cotes du combat.", "PARIER MAINTENANT"),
        ("QUI RESTERA DEBOUT ?", "Un coup peut tout changer : placez votre pronostic avant l'entrée sur le ring.", "JOUER MAINTENANT"),
    ],
    "hockey": [
        ("CHOC SUR LA GLACE !", "Les cotes {comp} sont prêtes. Misez avant le premier engagement et suivez l'action !", "PARIER MAINTENANT"),
        ("FACE-OFF CE SOIR !", "Saisissez votre avantage avant le coup d'envoi sur ce grand duel de hockey.", "JOUER MAINTENANT"),
    ],
    "rugby": [
        ("LE CHOC DES TITANS !", "Placez votre pari avant le coup de sifflet et vibrez sur chaque essai décisif.", "PARIER MAINTENANT"),
        ("ESSAI DÉCISIF EN VUE !", "Vivez toute la puissance de {comp} et validez votre pronostic dès maintenant.", "JOUER MAINTENANT"),
    ],
    "handball": [
        ("DUEL À 100 À L'HEURE !", "Misez sur votre vainqueur en {comp} avant le coup d'envoi et suivez le rythme.", "PARIER MAINTENANT"),
        ("QUI DOMINERA LE PARQUET ?", "Les cotes officielles sont ouvertes : choisissez votre camp et tentez le coup.", "JOUER MAINTENANT"),
    ],
    "cricket": [
        ("CHAQUE RUN COMPTE !", "Choisissez votre équipe sur {comp} et placez votre mise avant la première balle.", "PARIER MAINTENANT"),
        ("PLACE AU GRAND MATCH !", "Les cotes officielles sont ouvertes : faites parler votre intuition dès aujourd'hui.", "JOUER MAINTENANT"),
    ],
    "tennis": [
        ("BALLE DE MATCH !", "Misez avant le premier service et accompagnez votre joueur jusqu'à la victoire.", "PARIER MAINTENANT"),
    ],
    "casino": [
        ("TENTEZ LE COUP D'ÉCLAT !", "Rejoignez les tables maintenant et vivez des sensations fortes à chaque tour.", "JOUER MAINTENANT"),
    ],
    "vip": [
        ("AFFICHE DES GRANDS JOUEURS !", "Vivez {comp} au plus haut niveau avec des cotes exclusives et un jeu sans attente.", "ENTRER MAINTENANT"),
    ],
    "general": [
        ("À VOUS DE JOUER !", "Faites votre pronostic sur {comp} avant le coup d'envoi et profitez de cotes compétitives.", "PARIER MAINTENANT"),
        ("FAITES CONFIANCE À VOTRE INSTINCT !", "Choisissez votre camp dès maintenant et misez en quelques secondes.", "JOUER MAINTENANT"),
    ],
}

_B2C_VARIANTS_EN: dict[str, list[tuple[str, str, str]]] = {
    "live": [
        ("EVERY SECOND COUNTS!", "Odds shift with every play. Lock in your live bet before the next big moment!", "BET LIVE NOW"),
        ("ACTION IS HEATING UP!", "Pick your side right now and grab sharp in-play odds before the next swing.", "PLAY LIVE"),
    ],
    "football": [
        ("BIG MATCHDAY ENERGY!", "Your call can win tonight. Back your favorite before kickoff with top official odds!", "BET NOW"),
        ("SHOWTIME ON THE PITCH!", "Official {comp} odds are live and payouts are fast. Step in and pick your winner!", "PLAY NOW"),
        ("TRUST YOUR INSTINCT!", "Choose your winning side ahead of kickoff and turn matchday passion into action.", "PICK WINNER"),
    ],
    "american_football": [
        ("GRIDIRON SHOWDOWN!", "Every drive counts — back your side before kickoff and ride every touchdown!", "BET NOW"),
        ("READY FOR KICKOFF?", "Sharp {comp} odds are ready now. Lock in your pick before the clock starts!", "PLAY NOW"),
    ],
    "basketball": [
        ("GAME TIME ON COURT!", "Back your team before tip-off and catch every clutch moment with top odds.", "BET NOW"),
    ],
    "combat": [
        ("FIGHT NIGHT IS HERE!", "One punch changes everything. Pick your champion before round one begins!", "BET NOW"),
    ],
    "hockey": [
        ("FACE-OFF ON THE ICE!", "Back your team before puck drop and lock in sharp official odds now.", "BET NOW"),
    ],
    "rugby": [
        ("POWER ON THE PITCH!", "Pick your winner ahead of kickoff and feel every decisive try.", "BET NOW"),
    ],
    "handball": [
        ("FAST-PACED ACTION!", "Back your side before throw-off and play the sharpest odds tonight.", "BET NOW"),
    ],
    "cricket": [
        ("EVERY WICKET MATTERS!", "Make your match call on {comp} before the first ball is bowled.", "BET NOW"),
    ],
    "tennis": [
        ("MATCH POINT ENERGY!", "Back your player ahead of the serve and ride every rally to victory.", "BET NOW"),
    ],
    "casino": [
        ("FEEL THE THRILL!", "Step in now and turn every round into pure excitement with instant payouts.", "PLAY NOW"),
    ],
    "vip": [
        ("PLAY AT THE TOP!", "Exclusive {comp} action awaits — lock in your pick with priority service.", "ENTER NOW"),
    ],
    "general": [
        ("BACK YOUR INSTINCT!", "Official {comp} odds are live now. Place your pick in seconds!", "BET NOW"),
    ],
}


def _hex_to_rgb(hex_color: str | None, fallback: tuple[int, int, int] = (177, 0, 54)) -> tuple[int, int, int]:
    raw = str(hex_color or "").strip().lstrip("#")
    if len(raw) == 6:
        try:
            return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def _load_font(size: int, style: Literal["regular", "bold", "display"] = "regular") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_map = {
        "display": [
            r"C:\Windows\Fonts\impact.ttf",
            r"C:\Windows\Fonts\seguibl.ttf",
            r"C:\Windows\Fonts\ariblk.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ],
        "bold": [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\calibrib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ],
        "regular": [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ],
    }
    for font_path in font_map[style]:
        if Path(font_path).exists():
            try:
                return ImageFont.truetype(font_path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _detect_visual_theme(
    competition: str,
    target_segment: str,
    brand_rgb: tuple[int, int, int],
) -> tuple[str, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    """Détermine le thème visuel et une palette lumineuse couvrant 100% des 58 compétitions."""
    comp_low = (competition or "").lower()
    seg_low = (target_segment or "").lower()

    if "casino" in seg_low or "crash" in seg_low or "aviator" in seg_low:
        return "casino", (88, 22, 118), (190, 40, 120), (245, 179, 66)
    if "vip" in seg_low or "high-roller" in seg_low:
        return "vip", (26, 28, 38), (92, 66, 22), (212, 160, 48)
    if any(k in comp_low for k in ("mma", "ufc", "box", "bellator", "pfl", "kickbox", "wrestl")):
        return "combat", (68, 18, 30), (148, 22, 46), brand_rgb
    if any(k in comp_low for k in ("ncaaf", "nfl", "american football", "football americain", "cfl", "xfl", "ufl", "bowl")):
        return "american_football", (18, 52, 108), (14, 96, 68), brand_rgb
    if any(k in comp_low for k in ("nba", "wnba", "ncaab", "wncaab", "euroleague", "basket", "nbl")):
        return "basketball", (22, 48, 102), (214, 88, 24), (245, 128, 37)
    if any(k in comp_low for k in ("nhl", "ahl", "pwhl", "liiga", "shl", "mestis", "hockey", "allsvenskan", "khl")):
        return "hockey", (16, 66, 124), (22, 126, 182), (14, 165, 233)
    if "handball" in comp_low:
        return "handball", (18, 58, 114), (24, 112, 168), (2, 132, 199)
    if any(k in comp_low for k in ("rugby", "nrl", "six nations", "afl", "top 14", "super rugby")):
        return "rugby", (14, 78, 52), (24, 118, 72), brand_rgb
    if any(k in comp_low for k in ("cricket", "ipl", "t20", "twenty20", "big bash", "test match", "one day international", "odi", "ashes")):
        return "cricket", (14, 78, 92), (22, 128, 96), (16, 185, 129)
    if any(k in comp_low for k in ("tennis", "atp", "wta", "wimbledon", "roland garros")):
        return "tennis", (14, 82, 68), (38, 134, 82), (132, 204, 22)
    if any(k in comp_low for k in ("mlb", "baseball", "npb", "kbo")):
        return "baseball", (20, 48, 104), (156, 28, 48), brand_rgb
    return "football", (14, 62, 112), (22, 118, 66), brand_rgb


def _choose_layout(
    fixture_title: str,
    theme_name: str,
    is_live: bool,
    multi_match_count: int = 1,
    layout_override: str | None = None,
) -> PosterLayout:
    """Alterne dynamiquement entre les 5 layouts carrés sans répéter le précédent."""
    global _LAST_LAYOUT_USED
    if layout_override:
        resolved = _LEGACY_LAYOUT_ALIASES.get(layout_override, layout_override)
        if resolved in _ALL_LAYOUTS:
            _LAST_LAYOUT_USED = resolved
            return resolved  # type: ignore[return-value]

    candidates = list(_SINGLE_MATCH_LAYOUTS)
    if multi_match_count >= 2 and not is_live and theme_name not in ("casino", "vip"):
        candidates.append("gameweek_slate")
    non_repeating = [c for c in candidates if c != _LAST_LAYOUT_USED] or candidates
    chosen = secrets.choice(non_repeating)
    _LAST_LAYOUT_USED = chosen
    return chosen


def _composite_shapes(canvas: Image.Image, draw_fn) -> Image.Image:
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    draw_fn(layer_draw)
    return Image.alpha_composite(canvas, layer)


def _boost_photo_vibrancy(img: Image.Image) -> Image.Image:
    brightened = ImageEnhance.Brightness(img).enhance(1.06)
    saturated = ImageEnhance.Color(brightened).enhance(1.22)
    return ImageEnhance.Contrast(saturated).enhance(1.08)


def _load_recent_photo_ids(cache_dir: Path) -> list[str]:
    reg_path = cache_dir / _RECENT_IDS_FILE
    if not reg_path.exists():
        return []
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x) for x in data[-_MAX_RECENT_IDS:]]
    except (OSError, ValueError):
        pass
    return []


def _record_recent_photo_id(cache_dir: Path, photo_id: str) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        recent = [x for x in _load_recent_photo_ids(cache_dir) if x != photo_id]
        recent.append(photo_id)
        (cache_dir / _RECENT_IDS_FILE).write_text(json.dumps(recent[-_MAX_RECENT_IDS:], ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _prune_unsplash_cache(cache_dir: Path, max_files: int = _MAX_CACHED_IMAGES) -> None:
    try:
        images = sorted(
            (p for p in cache_dir.glob("*.jpg") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in images[max_files:]:
            stale.unlink(missing_ok=True)
    except OSError:
        pass


def _is_photo_relevant_for_theme(item: dict[str, Any], theme_name: str) -> bool:
    combined = " ".join(
        [
            str(item.get("alt_description") or ""),
            str(item.get("description") or ""),
            str(item.get("slug") or ""),
        ]
    ).lower()
    if any(bad in combined for bad in _BANNED_PHOTO_TERMS):
        return False
    if not combined.strip():
        return True
    positives = _THEME_POSITIVE_KEYWORDS.get(theme_name)
    if not positives:
        return True
    return any(good in combined for good in positives)


def _fetch_unsplash_backdrop(
    theme_name: str,
    competition: str,
    fixture_title: str,
    settings: Settings,
    cache_dir: Path | None = None,
) -> Image.Image | None:
    """Récupère une photo sportive pertinente via Unsplash (cache `v3_`, filtre sémantique et retries DNS)."""
    resolved_cache = cache_dir or DEFAULT_UNSPLASH_CACHE_DIR
    access_key = (settings.unsplash_access_key or "").strip()
    query_pool = list(_UNSPLASH_QUERY_POOLS.get(theme_name, [f"{competition} match".strip(), "sports stadium"]))

    def _pick_local_cached() -> Image.Image | None:
        if not resolved_cache.exists():
            return None
        cached_files = sorted(resolved_cache.glob(f"v3_{theme_name}_*.jpg"))
        if not cached_files:
            cached_files = sorted(resolved_cache.glob(f"v2_{theme_name}_*.jpg"))
        if not cached_files:
            cached_files = sorted(resolved_cache.glob(f"{theme_name}_*.jpg"))
        if not cached_files:
            return None
        recent_ids = set(_load_recent_photo_ids(resolved_cache))
        fresh = [
            f for f in cached_files
            if re.sub(r"^(?:v[23]_)?", "", f.stem).removeprefix(f"{theme_name}_") not in recent_ids
        ]
        chosen = secrets.choice(fresh or cached_files)
        try:
            chosen_id = re.sub(r"^(?:v[23]_)?", "", chosen.stem).removeprefix(f"{theme_name}_")
            _record_recent_photo_id(resolved_cache, chosen_id)
            with Image.open(chosen) as img:
                fitted = ImageOps.fit(img.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)
                return _boost_photo_vibrancy(fitted)
        except OSError:
            return None

    if not access_key:
        return _pick_local_cached()

    resolved_cache.mkdir(parents=True, exist_ok=True)
    headers = {"Authorization": f"Client-ID {access_key}", "Accept-Version": "v1"}

    shuffled_queries: list[str] = []
    remaining = query_pool.copy()
    while remaining and len(shuffled_queries) < 2:
        pick = secrets.choice(remaining)
        shuffled_queries.append(pick)
        remaining.remove(pick)

    def _get_with_retry(client: httpx.Client, url: str, params: dict[str, Any] | None = None) -> httpx.Response | None:
        for attempt in range(2):
            try:
                return client.get(url, headers=headers if params is not None else None, params=params)
            except (httpx.HTTPError, OSError) as exc:
                logger.debug("Tentative Unsplash %d/2 échouée (%s) : %s", attempt + 1, url, exc)
                if attempt == 0:
                    time.sleep(0.4)
        return None

    try:
        with httpx.Client(timeout=9.0) as client:
            recent_ids = set(_load_recent_photo_ids(resolved_cache))
            cleaned_items: list[tuple[str, dict[str, Any]]] = []
            for query in shuffled_queries:
                page = 1 + secrets.randbelow(3)
                params: dict[str, Any] = {
                    "query": query,
                    "orientation": "squarish",
                    "per_page": 30,
                    "page": page,
                    "order_by": "relevant",
                    "content_filter": "high",
                }
                resp = _get_with_retry(client, "https://api.unsplash.com/search/photos", params=params)
                if resp is None or resp.status_code != 200:
                    if resp is not None:
                        logger.warning("Unsplash API a répondu %s pour '%s'.", resp.status_code, query)
                    continue
                payload = resp.json() or {}
                results = payload.get("results") or []
                total_pages = int(payload.get("total_pages") or 1)
                if not results and page > 1 and total_pages >= 1:
                    params["page"] = 1
                    resp = _get_with_retry(client, "https://api.unsplash.com/search/photos", params=params)
                    if resp is not None and resp.status_code == 200:
                        results = (resp.json() or {}).get("results") or []
                relevant = [it for it in results if _is_photo_relevant_for_theme(it, theme_name)]
                for raw_item in relevant:
                    raw_id = str(raw_item.get("id") or "")
                    pid = re.sub(r"[^a-zA-Z0-9_-]", "", raw_id)[:32]
                    if pid:
                        cleaned_items.append((pid, raw_item))
                if cleaned_items:
                    break

            if not cleaned_items:
                return _pick_local_cached()

            unseen_items = [(pid, it) for pid, it in cleaned_items if pid not in recent_ids]
            photo_id, item = secrets.choice(unseen_items or cleaned_items)
            cached_path = resolved_cache / f"v3_{theme_name}_{photo_id}.jpg"
            if cached_path.exists() and cached_path.stat().st_size > 1000:
                _record_recent_photo_id(resolved_cache, photo_id)
                with Image.open(cached_path) as img:
                    fitted = ImageOps.fit(img.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)
                    return _boost_photo_vibrancy(fitted)

            photo_url = str((item.get("urls") or {}).get("regular") or "").strip()
            if not photo_url:
                return _pick_local_cached()
            img_resp = _get_with_retry(client, photo_url)
            if img_resp is None or img_resp.status_code != 200 or not img_resp.content:
                return _pick_local_cached()
            with Image.open(io.BytesIO(img_resp.content)) as loaded:
                fitted = ImageOps.fit(loaded.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)
            fitted.save(cached_path, "JPEG", quality=88, optimize=True)
            _record_recent_photo_id(resolved_cache, photo_id)
            _prune_unsplash_cache(resolved_cache)
            return _boost_photo_vibrancy(fitted)
    except Exception as exc:
        logger.debug("Unsplash indisponible (%s) : repli cache/studio.", exc)
        return _pick_local_cached()


def _draw_vibrant_studio_backdrop(
    bg_start: tuple[int, int, int],
    bg_end: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
) -> Image.Image:
    grad_row = Image.new("RGB", (POSTER_WIDTH, 1))
    px = grad_row.load()
    for x in range(POSTER_WIDTH):
        ratio = x / float(POSTER_WIDTH - 1)
        px[x, 0] = (
            int(bg_start[0] + (bg_end[0] - bg_start[0]) * ratio),
            int(bg_start[1] + (bg_end[1] - bg_start[1]) * ratio),
            int(bg_start[2] + (bg_end[2] - bg_start[2]) * ratio),
        )
    base = grad_row.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR).convert("RGBA")

    def _draw_light(gd: ImageDraw.ImageDraw) -> None:
        for radius in range(560, 40, -32):
            alpha = int(max(2, (1.0 - radius / 580.0) * 24))
            gd.ellipse(
                [POSTER_WIDTH // 2 - radius, 260 - radius, POSTER_WIDTH // 2 + radius, 260 + radius],
                fill=(255, 255, 255, alpha),
            )
        gd.polygon([(640, 0), (880, 0), (420, POSTER_HEIGHT), (180, POSTER_HEIGHT)], fill=(*accent_rgb, 48))

    return _composite_shapes(base, _draw_light)


def _contains_forbidden_crm_jargon(text: str) -> bool:
    low = (text or "").lower()
    return any(term in low for term in _FORBIDDEN_CRM_TERMS)


def _resolve_b2c_poster_copy(
    brief: MarketingBriefV2,
    theme_name: str,
    competition: str,
    fixture_title: str,
    promo_note: str,
    is_live: bool,
    is_en: bool,
) -> tuple[str, str, str]:
    clean_promo = (promo_note or "").strip()
    if _contains_forbidden_crm_jargon(clean_promo):
        clean_promo = ""
    pc = getattr(brief, "poster_copy", None)
    if pc is not None:
        raw_h = (pc.headline or "").strip()
        raw_s = (pc.subline or "").strip()
        raw_c = (pc.cta_label or "").strip().upper()
        if (
            raw_h and raw_s and raw_c
            and not _contains_forbidden_crm_jargon(raw_h)
            and not _contains_forbidden_crm_jargon(raw_s)
            and not _contains_forbidden_crm_jargon(raw_c)
        ):
            if clean_promo and clean_promo.lower() not in raw_s.lower():
                raw_s = clean_promo
                raw_c = "CLAIM OFFER" if is_en else "PROFITER DE L'OFFRE"
            return raw_h.upper(), raw_s, raw_c

    comp_clean = competition.strip() or ("Sports" if is_en else "Sport")
    pool = _B2C_VARIANTS_EN if is_en else _B2C_VARIANTS_FR
    bucket_key = "live" if is_live else (theme_name if theme_name in pool else "general")
    headline, sub_tpl, cta = secrets.choice(pool[bucket_key])
    headline = headline.format(comp=comp_clean)
    subline = clean_promo or sub_tpl.format(comp=comp_clean)
    if clean_promo:
        cta = "CLAIM OFFER" if is_en else "PROFITER DE L'OFFRE"
    return headline, subline, cta


def _resolve_platform_display_label(brand_meta: dict[str, Any], fallback_name: str) -> str:
    brand_name = str(brand_meta.get("name") or fallback_name or "").strip()
    raw_domain = str(brand_meta.get("domain") or "").strip()
    domain_low = raw_domain.lower()
    if raw_domain and not domain_low.endswith(".local") and "kora.ai" not in domain_low:
        return raw_domain
    return brand_name or "Sports Betting"


def _format_kickoff_label(kickoff_raw: str, is_en: bool) -> str:
    raw = (kickoff_raw or "").strip()
    if not raw or raw.upper() == "TBD":
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        months = _EN_MONTHS if is_en else _FR_MONTHS
        return f"{dt.day:02d} {months.get(dt.month, f'{dt.month:02d}')} · {dt.strftime('%H:%M')} UTC"
    except ValueError:
        return raw.replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC")[:18]


def _split_teams(fixture_title: str) -> tuple[str, str]:
    for sep in (" vs ", " VS ", " v "):
        if sep in fixture_title:
            parts = fixture_title.split(sep, 1)
            return parts[0].strip(), parts[1].strip()
    return fixture_title.strip(), ""


def _short_team_name(name: str, max_len: int = 18) -> str:
    clean = (name or "").strip().upper()
    if len(clean) <= max_len:
        return clean
    replacements = {
        "MANCHESTER UNITED": "MAN. UNITED",
        "MANCHESTER CITY": "MAN. CITY",
        "JACKSONVILLE STATE": "JACKSONVILLE ST.",
        "LOUISIANA RAGIN": "LA. RAGIN",
        "SOUTH CAROLINA": "S. CAROLINA",
        "EAST CAROLINA": "E. CAROLINA",
    }
    for full, short in replacements.items():
        if full in clean:
            clean = clean.replace(full, short)
    return clean if len(clean) <= max_len else clean[: max_len - 1].rstrip() + "."


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int, max_lines: int = 1) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines - 1:
                break
    used_words = sum(len(line.split()) for line in lines)
    remainder = " ".join(words[used_words:])
    if remainder:
        while remainder:
            bbox = draw.textbbox((0, 0), remainder, font=font)
            if bbox[2] - bbox[0] <= max_width or len(remainder) <= 4:
                break
            remainder = remainder[:-4].rstrip() + "..."
        lines.append(remainder)
    return lines[:max_lines]


def _fit_display_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int = 84,
    min_size: int = 28,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for size in range(start_size, min_size - 1, -3):
        font = _load_font(size, style="display")
        bbox = draw.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return font
    return _load_font(min_size, style="display")


def _draw_shadow_text(
    canvas: Image.Image,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
    shadow_offset: tuple[int, int] = (3, 5),
    anchor: str | None = None,
    stroke_width: int = 0,
    stroke_fill: tuple[int, int, int, int] = (12, 14, 20, 220),
) -> Image.Image:
    shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sx, sy = pos[0] + shadow_offset[0], pos[1] + shadow_offset[1]
    kwargs: dict[str, Any] = {}
    if anchor:
        kwargs["anchor"] = anchor
    sd.text((sx, sy), text, font=font, fill=(0, 0, 0, 195), **kwargs)
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=4.0))
    out = Image.alpha_composite(canvas, shadow_layer)
    if stroke_width > 0:
        kwargs["stroke_width"] = stroke_width
        kwargs["stroke_fill"] = stroke_fill
    ImageDraw.Draw(out).text(pos, text, font=font, fill=fill, **kwargs)
    return out


def _strip_white_background_to_alpha(logo: Image.Image) -> Image.Image:
    rgba = logo.convert("RGBA")
    data = list(rgba.getdata())
    new_data = [
        (r, g, b, 0) if (a > 10 and r > 235 and g > 235 and b > 235) else (r, g, b, a)
        for r, g, b, a in data
    ]
    rgba.putdata(new_data)
    bbox = rgba.getbbox()
    return rgba.crop(bbox) if bbox else rgba


def _paste_logo_transparent(
    canvas: Image.Image,
    logo_path_str: str | None,
    x: int = 38,
    y: int = 30,
    max_w: int = 138,
    max_h: int = 38,
) -> Image.Image:
    kora_light = PROJECT_ROOT / "assets" / "brands" / "kora_light.png"
    candidate: Path | None = None
    if logo_path_str:
        raw_p = Path(logo_path_str)
        resolved_p = raw_p if raw_p.is_absolute() else (PROJECT_ROOT / raw_p)
        if resolved_p.name.lower() in ("kora.png", "kora_pdf.png") and kora_light.exists():
            candidate = kora_light
        elif resolved_p.exists() and resolved_p.is_file():
            candidate = resolved_p
    if candidate is None and kora_light.exists():
        candidate = kora_light
    if candidate is None:
        return canvas
    try:
        logo = Image.open(candidate).convert("RGBA")
        if candidate != kora_light:
            logo = _strip_white_background_to_alpha(logo)
        logo.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        alpha_mask = logo.split()[-1]
        shadow = Image.new("RGBA", logo.size, (0, 0, 0, 0))
        shadow.putalpha(alpha_mask)
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shadow_layer.paste((0, 0, 0, 145), (x + 2, y + 3), shadow)
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=3.0))
        canvas = Image.alpha_composite(canvas, shadow_layer)
        canvas.alpha_composite(logo, (x, y))
    except Exception as exc:
        logger.debug("Logo transparent ignoré (%s) : %s", candidate, exc)
    return canvas


def _paste_image_centered(
    canvas: Image.Image,
    img: Image.Image | None,
    center_x: int,
    center_y: int,
    max_size: int = 165,
    shadow_alpha: int = 165,
) -> Image.Image:
    """Incruste un blason d'équipe ou de ligue transparent avec ombre douce."""
    if img is None:
        return canvas
    try:
        scaled = img.convert("RGBA").copy()
        scaled.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        px = center_x - scaled.width // 2
        py = center_y - scaled.height // 2
        alpha_mask = scaled.split()[-1]
        shadow = Image.new("RGBA", scaled.size, (0, 0, 0, 0))
        shadow.putalpha(alpha_mask)
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shadow_layer.paste((0, 0, 0, shadow_alpha), (px + 3, py + 6), shadow)
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=5.0))
        out = Image.alpha_composite(canvas, shadow_layer)
        out.alpha_composite(scaled, (px, py))
        return out
    except Exception as exc:
        logger.debug("Image transparente ignorée : %s", exc)
        return canvas


def _draw_league_header(
    canvas: Image.Image,
    league_badge: Image.Image | None,
    competition: str,
    center_x: int,
    top_y: int,
    badge_size: int = 72,
    text_color: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> tuple[Image.Image, int]:
    """Affiche le logo officiel de la compétition centré + son nom. Retourne `(canvas, bottom_y)`."""
    y_cur = top_y
    if league_badge is not None:
        canvas = _paste_image_centered(canvas, league_badge, center_x=center_x, center_y=y_cur + badge_size // 2, max_size=badge_size, shadow_alpha=120)
        y_cur += badge_size + 10
    comp_font = _load_font(22, style="bold")
    comp_txt = (competition or "SPORT").upper()[:32]
    canvas = _draw_shadow_text(canvas, (center_x, y_cur + 12), comp_txt, comp_font, fill=text_color, shadow_offset=(1, 2), anchor="mm")
    return canvas, y_cur + 30


def _draw_matchday_title(
    canvas: Image.Image,
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_en: bool,
    center_x: int,
    center_y: int,
    max_width: int = 940,
    start_size: int = 112,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
    stroke_color: tuple[int, int, int, int] = (14, 14, 18, 210),
    stroke_width: int = 4,
) -> Image.Image:
    if is_live:
        score = ""
        if live_score and live_score.get("home") is not None and live_score.get("away") is not None:
            score = f" {live_score['home']}-{live_score['away']}"
        title_txt = f"LIVE NOW{score}" if is_en else f"EN DIRECT{score}"
    else:
        title_txt = "MATCH DAY" if is_en else "JOUR DE MATCH"
    font = _fit_display_font(ImageDraw.Draw(canvas), title_txt, max_width=max_width, start_size=start_size, min_size=52)
    return _draw_shadow_text(
        canvas,
        (center_x, center_y),
        title_txt,
        font,
        fill=fill,
        shadow_offset=(4, 7),
        anchor="mm",
        stroke_width=stroke_width,
        stroke_fill=stroke_color,
    )


def _draw_vs_emblem(
    canvas: Image.Image,
    center_x: int,
    center_y: int,
    style: Literal["hex", "circle", "text"],
    accent_rgb: tuple[int, int, int],
    radius: int = 44,
) -> Image.Image:
    """Dessine un emblème `VS` stylisé (hexagone, cercle ou typographie inclinée)."""
    if style == "hex":
        pts = [
            (center_x + radius * math.cos(math.radians(60 * i - 30)), center_y + radius * math.sin(math.radians(60 * i - 30)))
            for i in range(6)
        ]
        canvas = _composite_shapes(
            canvas,
            lambda d: (
                d.polygon([(x + 2, y + 4) for x, y in pts], fill=(0, 0, 0, 110)),
                d.polygon(pts, fill=(*accent_rgb, 245), outline=(255, 255, 255, 255), width=4),
            ),
        )
        ImageDraw.Draw(canvas).text((center_x, center_y), "VS", font=_load_font(34, style="display"), fill=(255, 255, 255, 255), anchor="mm")
        return canvas
    if style == "circle":
        canvas = _composite_shapes(
            canvas,
            lambda d: (
                d.ellipse([center_x - radius + 2, center_y - radius + 4, center_x + radius + 2, center_y + radius + 4], fill=(0, 0, 0, 110)),
                d.ellipse([center_x - radius, center_y - radius, center_x + radius, center_y + radius], fill=(255, 255, 255, 250), outline=(*accent_rgb, 255), width=5),
            ),
        )
        ImageDraw.Draw(canvas).text((center_x, center_y), "VS", font=_load_font(34, style="display"), fill=(*accent_rgb, 255), anchor="mm")
        return canvas
    return _draw_shadow_text(canvas, (center_x, center_y), "VS", _load_font(62, style="display"), shadow_offset=(3, 4), anchor="mm")


def _draw_chevron_banner(
    canvas: Image.Image,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    text: str,
    fill_rgba: tuple[int, int, int, int],
    text_rgba: tuple[int, int, int, int],
    point_side: Literal["right", "left"] = "right",
    tip_depth: int = 28,
) -> Image.Image:
    """Dessine un ruban pointu façon flyers Match Day (#1, #3, #5, #8, #10)."""
    mid_y = (y0 + y1) // 2
    if point_side == "right":
        pts = [(x0, y0), (x1 - tip_depth, y0), (x1, mid_y), (x1 - tip_depth, y1), (x0, y1)]
        text_cx = (x0 + x1 - tip_depth) // 2
        max_w = (x1 - x0) - tip_depth - 24
    else:
        pts = [(x0 + tip_depth, y0), (x1, y0), (x1, y1), (x0 + tip_depth, y1), (x0, mid_y)]
        text_cx = (x0 + tip_depth + x1) // 2
        max_w = (x1 - x0) - tip_depth - 24

    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon([(x + 2, y + 4) for x, y in pts], fill=(0, 0, 0, 100)),
            d.polygon(pts, fill=fill_rgba),
        ),
    )
    font = _fit_display_font(ImageDraw.Draw(canvas), text.upper(), max_width=max(120, max_w), start_size=34, min_size=19)
    ImageDraw.Draw(canvas).text((text_cx, mid_y), text.upper(), font=font, fill=text_rgba, anchor="mm")
    return canvas


def _draw_odds_centered(
    canvas: Image.Image,
    odds_map: dict[str, Any],
    center_x: int,
    y: int,
    accent_rgb: tuple[int, int, int],
    is_en: bool,
    card_w: int = 128,
    card_h: int = 78,
    gap: int = 16,
    show_caption: bool = False,
) -> Image.Image:
    """Dessine des cotes officielles bien aérées et centrées (`1 / 2` ou `1 / X / 2`)."""
    has_draw_odd = isinstance(odds_map.get("X"), (int, float))
    entries = [("1", odds_map.get("1")), ("X", odds_map.get("X")), ("2", odds_map.get("2"))] if has_draw_odd else [("1", odds_map.get("1")), ("2", odds_map.get("2"))]
    total_w = card_w * len(entries) + gap * (len(entries) - 1)
    start_x = center_x - total_w // 2

    if show_caption:
        canvas = _draw_shadow_text(
            canvas,
            (center_x, y - 16),
            "OFFICIAL ODDS" if is_en else "COTES OFFICIELLES",
            _load_font(13, style="bold"),
            shadow_offset=(1, 1),
            anchor="mm",
        )

    def _cards(d: ImageDraw.ImageDraw) -> None:
        for idx in range(len(entries)):
            x0 = start_x + idx * (card_w + gap)
            is_hi = idx == 0
            d.rounded_rectangle([x0 + 2, y + 4, x0 + card_w + 2, y + card_h + 4], radius=12, fill=(0, 0, 0, 100))
            d.rounded_rectangle(
                [x0, y, x0 + card_w, y + card_h],
                radius=12,
                fill=(*accent_rgb, 255) if is_hi else (255, 255, 255, 248),
                outline=(255, 255, 255, 255) if is_hi else (18, 22, 32, 30),
                width=2,
            )

    canvas = _composite_shapes(canvas, _cards)
    draw = ImageDraw.Draw(canvas)
    is_compact = card_h < 62
    lbl_font = _load_font(11 if is_compact else 14, style="bold")
    val_font = _load_font(21 if is_compact else 30, style="display")
    lbl_y = y + (13 if is_compact else 18)
    val_y = y + (34 if is_compact else 49)
    for idx, (label, val) in enumerate(entries):
        x0 = start_x + idx * (card_w + gap)
        is_hi = idx == 0
        txt_col = (255, 255, 255, 255) if is_hi else (18, 22, 32, 255)
        sub_col = (255, 238, 242, 230) if is_hi else (75, 85, 99, 235)
        draw.text((x0 + card_w // 2, lbl_y), label, font=lbl_font, fill=sub_col, anchor="mm")
        val_txt = f"{float(val):.2f}" if isinstance(val, (int, float)) else "—"
        draw.text((x0 + card_w // 2, val_y), val_txt, font=val_font, fill=txt_col, anchor="mm")
    return canvas


def _draw_cta_centered(
    canvas: Image.Image,
    center_x: int,
    center_y: int,
    label: str,
    fill_rgb: tuple[int, int, int],
    text_rgb: tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    btn_font = _load_font(22, style="display")
    clean_lbl = (label or "PARIER MAINTENANT").strip().upper()
    measure = ImageDraw.Draw(canvas)
    tb = measure.textbbox((0, 0), clean_lbl, font=btn_font)
    btn_w = max(210, (tb[2] - tb[0]) + 76)
    btn_h = 54
    x0 = center_x - btn_w // 2
    y0 = center_y - btn_h // 2
    x1 = x0 + btn_w
    y1 = y0 + btn_h

    def _paint(d: ImageDraw.ImageDraw) -> None:
        d.rounded_rectangle([x0 + 2, y0 + 5, x1 + 2, y1 + 5], radius=27, fill=(0, 0, 0, 125))
        d.rounded_rectangle([x0, y0, x1, y1], radius=27, fill=(*fill_rgb, 255))
        ax = x1 - 26
        d.line([(ax - 6, center_y - 7), (ax + 2, center_y), (ax - 6, center_y + 7)], fill=(*text_rgb, 255), width=3)

    canvas = _composite_shapes(canvas, _paint)
    text_cx = center_x - 10
    ImageDraw.Draw(canvas).text((text_cx, center_y), clean_lbl, font=btn_font, fill=(*text_rgb, 255), anchor="mm")
    return canvas


def _draw_marketing_cta_block(
    canvas: Image.Image,
    center_x: int,
    headline_y: int,
    cta_y: int,
    headline: str,
    subline: str,
    cta: str,
    max_width: int,
    cta_fill: tuple[int, int, int],
    cta_text: tuple[int, int, int],
) -> Image.Image:
    """Affiche le bloc marketing complet : accroche punchy + argumentaire persuasif (1-2 lignes) + bouton CTA."""
    measure = ImageDraw.Draw(canvas)
    h_text = (headline or "").strip().upper()
    if h_text:
        h_font = _fit_display_font(measure, h_text, max_width=max_width, start_size=34, min_size=22)
        canvas = _draw_shadow_text(
            canvas,
            (center_x, headline_y),
            h_text,
            h_font,
            fill=(255, 255, 255, 255),
            shadow_offset=(2, 3),
            anchor="mm",
        )

    clean_sub = (subline or "").strip()
    if clean_sub:
        sub_font = _load_font(20 if max_width >= 600 else 19, style="bold")
        lines = _wrap_text(ImageDraw.Draw(canvas), clean_sub, sub_font, max_width=max_width, max_lines=2)
        # Si le texte est encore trop long sur 2 lignes en colonne étroite, descend légèrement le corps.
        if len(lines) == 2 and lines[-1].endswith("...") and max_width < 600:
            sub_font = _load_font(17, style="bold")
            lines = _wrap_text(ImageDraw.Draw(canvas), clean_sub, sub_font, max_width=max_width, max_lines=2)
        line_h = 25 if max_width >= 600 else 23
        avail_top = headline_y + 24
        avail_bot = cta_y - 34
        total_h = len(lines) * line_h
        extra = max(0, avail_bot - avail_top - total_h)
        block_top = avail_top + min(12, extra // 3)
        for i, line in enumerate(lines):
            ly = block_top + i * line_h + line_h // 2
            canvas = _draw_shadow_text(
                canvas,
                (center_x, ly),
                line,
                sub_font,
                fill=(255, 248, 240, 250),
                shadow_offset=(1, 2),
                anchor="mm",
            )

    return _draw_cta_centered(canvas, center_x=center_x, center_y=cta_y, label=cta, fill_rgb=cta_fill, text_rgb=cta_text)


def _draw_minus_18_badge(canvas: Image.Image, center_x: int, center_y: int, radius: int = 19) -> Image.Image:
    canvas = _composite_shapes(
        canvas,
        lambda d: d.ellipse(
            [center_x - radius, center_y - radius, center_x + radius, center_y + radius],
            fill=(220, 38, 38, 255),
            outline=(255, 255, 255, 240),
            width=2,
        ),
    )
    ImageDraw.Draw(canvas).text((center_x, center_y), "-18", font=_load_font(16, style="bold"), fill=(255, 255, 255, 255), anchor="mm")
    return canvas


def _draw_footer_bar(canvas: Image.Image, payments: list[str], platform_label: str, is_en: bool) -> Image.Image:
    canvas = _composite_shapes(canvas, lambda d: d.rectangle([0, 1006, POSTER_WIDTH, POSTER_HEIGHT], fill=(10, 14, 22, 232)))
    draw = ImageDraw.Draw(canvas)
    f_font = _load_font(16, style="bold")
    payments_str = " · ".join(str(p) for p in payments[:4]) if payments else ("Instant deposits" if is_en else "Dépôts instantanés")
    draw.text((38, 1043), payments_str[:46], font=f_font, fill=(255, 255, 255, 235), anchor="lm")
    draw.text((POSTER_WIDTH // 2, 1043), platform_label, font=_load_font(18, style="bold"), fill=(255, 255, 255, 255), anchor="mm")
    return _draw_minus_18_badge(canvas, center_x=POSTER_WIDTH - 56, center_y=1043, radius=19)


def _draw_live_pill(canvas: Image.Image, is_live: bool, live_score: dict[str, Any] | None, is_vip: bool, is_en: bool) -> Image.Image:
    if is_live:
        score = f" {live_score['home']}-{live_score['away']}" if (live_score and live_score.get("home") is not None and live_score.get("away") is not None) else ""
        txt = f"LIVE{score}" if is_en else f"EN DIRECT{score}"
        fill = (220, 38, 38, 255)
    elif is_vip:
        txt = "VIP EXCLUSIVE" if is_en else "VIP"
        fill = (186, 126, 18, 255)
    else:
        return canvas
    font = _load_font(16, style="bold")
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), txt, font=font)
    w = (tb[2] - tb[0]) + 46
    x0 = POSTER_WIDTH - 36 - w
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rounded_rectangle([x0, 28, POSTER_WIDTH - 36, 66], radius=19, fill=fill, outline=(255, 255, 255, 200), width=2),
            d.ellipse([x0 + 15, 42, x0 + 25, 52], fill=(255, 255, 255, 255)),
        ),
    )
    ImageDraw.Draw(canvas).text((x0 + 34, 47), txt, font=font, fill=(255, 255, 255, 255), anchor="lm")
    return canvas


def _draw_dual_crest_showcase(
    canvas: Image.Image,
    badge_a: Image.Image | None,
    badge_b: Image.Image | None,
    team_a: str,
    team_b: str,
    center_y: int,
    crest_size: int,
    accent_rgb: tuple[int, int, int],
    vs_style: Literal["hex", "circle", "text"] = "hex",
    spacing: int = 230,
) -> Image.Image:
    """Affiche 2 très gros blasons face à face autour du `VS`, ou un titre XXL si absents (Boxe/MMA)."""
    mid_x = POSTER_WIDTH // 2
    if badge_a is not None or badge_b is not None:
        if badge_a is not None:
            canvas = _paste_image_centered(canvas, badge_a, center_x=mid_x - spacing, center_y=center_y, max_size=crest_size)
        if badge_b is not None:
            canvas = _paste_image_centered(canvas, badge_b, center_x=mid_x + spacing, center_y=center_y, max_size=crest_size)
        return _draw_vs_emblem(canvas, mid_x, center_y, style=vs_style, accent_rgb=accent_rgb, radius=42)

    # Repli sportif net (Boxe/MMA ou équipe sans blason TheSportsDB).
    canvas = _draw_shadow_text(canvas, (mid_x, center_y - 46), _short_team_name(team_a, 24), _fit_display_font(ImageDraw.Draw(canvas), _short_team_name(team_a, 24), 900, 62, 34), anchor="mm")
    canvas = _draw_vs_emblem(canvas, mid_x, center_y + 12, style=vs_style, accent_rgb=accent_rgb, radius=28)
    if team_b:
        canvas = _draw_shadow_text(canvas, (mid_x, center_y + 68), _short_team_name(team_b, 24), _fit_display_font(ImageDraw.Draw(canvas), _short_team_name(team_b, 24), 900, 62, 34), anchor="mm")
    return canvas


def _apply_soft_vignette(canvas: Image.Image, top_alpha: int = 120, mid_alpha: int = 42, bot_alpha: int = 195) -> Image.Image:
    vert = Image.new("RGBA", (1, POSTER_HEIGHT))
    vp = vert.load()
    for y in range(POSTER_HEIGHT):
        r = y / float(POSTER_HEIGHT - 1)
        if r < 0.28:
            t = r / 0.28
            a = int(top_alpha * (1.0 - t) + mid_alpha * t)
        elif r > 0.56:
            t = (r - 0.56) / 0.44
            a = int(mid_alpha + t * (bot_alpha - mid_alpha))
        else:
            a = mid_alpha
        vp[0, y] = (10, 14, 22, a)
    return Image.alpha_composite(canvas, vert.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR))


def _render_diagonal_clash(ctx: dict[str, Any]) -> Image.Image:
    """Layout 1 (images #1, #10) : Bande diagonale vive + MATCH DAY + gros blasons + chevrons."""
    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=125, mid_alpha=68, bot_alpha=190)
    accent = ctx["accent_rgb"]

    # Grande bande diagonale couleur marque (calques séparés).
    canvas = _composite_shapes(
        canvas,
        lambda d: d.polygon([(190, 0), (1080, 0), (880, 1080), (0, 1080)], fill=(*accent, 212)),
    )
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon([(180, 0), (192, 0), (2, 1080), (-10, 1080)], fill=(255, 255, 255, 225)),
            d.polygon([(1072, 0), (1084, 0), (884, 1080), (872, 1080)], fill=(255, 255, 255, 190)),
        ),
    )

    canvas = _paste_logo_transparent(canvas, ctx["brand_meta"].get("logo_path"), x=36, y=28, max_w=134, max_h=38)
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"])

    canvas, y_after = _draw_league_header(canvas, ctx["league_badge"], ctx["competition"], center_x=540, top_y=56, badge_size=76)
    canvas = _draw_matchday_title(canvas, ctx["is_live"], ctx["live_score"], ctx["is_en"], center_x=540, center_y=y_after + 68, start_size=118)

    # Date/heure encapsulée.
    if ctx["kickoff_label"]:
        kf = _load_font(26, style="display")
        tb = ImageDraw.Draw(canvas).textbbox((0, 0), ctx["kickoff_label"], font=kf)
        kw = (tb[2] - tb[0]) + 46
        canvas = _composite_shapes(
            canvas,
            lambda d: d.rounded_rectangle([540 - kw // 2, 326, 540 + kw // 2, 372], radius=8, fill=(14, 16, 24, 215), outline=(255, 255, 255, 220), width=2),
        )
        ImageDraw.Draw(canvas).text((540, 349), ctx["kickoff_label"], font=kf, fill=(255, 255, 255, 255), anchor="mm")

    # Très gros blasons face à face + VS hexagonal.
    canvas = _draw_dual_crest_showcase(
        canvas, ctx["badge_a"], ctx["badge_b"], ctx["team_a"], ctx["team_b"],
        center_y=496, crest_size=170, accent_rgb=accent, vs_style="hex", spacing=230,
    )

    # Rubans chevrons blancs opposés portant les noms d'équipes.
    if ctx["badge_a"] is not None or ctx["badge_b"] is not None:
        canvas = _draw_chevron_banner(canvas, 0, 612, 520, 672, _short_team_name(ctx["team_a"], 19), (255, 255, 255, 250), (14, 18, 28, 255), point_side="right")
        if ctx["team_b"]:
            canvas = _draw_chevron_banner(canvas, 560, 612, 1080, 672, _short_team_name(ctx["team_b"], 19), (255, 255, 255, 250), (14, 18, 28, 255), point_side="left")

    canvas = _draw_odds_centered(canvas, ctx["odds_map"], center_x=540, y=696, accent_rgb=(18, 22, 32), is_en=ctx["is_en"], card_w=132, card_h=78)

    # Bloc marketing complet : accroche + argumentaire persuasif + CTA blanc contrasté.
    canvas = _draw_marketing_cta_block(
        canvas,
        center_x=540,
        headline_y=816,
        cta_y=928,
        headline=ctx["headline"],
        subline=ctx["subline"],
        cta=ctx["cta"],
        max_width=880,
        cta_fill=(255, 255, 255),
        cta_text=accent,
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"])


def _render_stadium_hero(ctx: dict[str, Any]) -> Image.Image:
    """Layout 2 (images #7, #12, #13) : Stade plein cadre + blasons géants 180px + date/heure XXL."""
    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=125, mid_alpha=46, bot_alpha=208)
    accent = ctx["accent_rgb"]

    canvas = _paste_logo_transparent(canvas, ctx["brand_meta"].get("logo_path"), x=36, y=28, max_w=134, max_h=38)
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"])

    canvas, y_after = _draw_league_header(canvas, ctx["league_badge"], ctx["competition"], center_x=540, top_y=64, badge_size=82)
    canvas = _draw_matchday_title(canvas, ctx["is_live"], ctx["live_score"], ctx["is_en"], center_x=540, center_y=y_after + 56, start_size=92)

    # Blasons XXL 180px + noms centrés dessous.
    crest_y = 404
    canvas = _draw_dual_crest_showcase(
        canvas, ctx["badge_a"], ctx["badge_b"], ctx["team_a"], ctx["team_b"],
        center_y=crest_y, crest_size=180, accent_rgb=accent, vs_style="text", spacing=250,
    )
    if ctx["badge_a"] is not None or ctx["badge_b"] is not None:
        name_font_a = _fit_display_font(ImageDraw.Draw(canvas), _short_team_name(ctx["team_a"], 18), 380, 44, 26)
        canvas = _draw_shadow_text(canvas, (290, 534), _short_team_name(ctx["team_a"], 18), name_font_a, anchor="mm")
        if ctx["team_b"]:
            name_font_b = _fit_display_font(ImageDraw.Draw(canvas), _short_team_name(ctx["team_b"], 18), 380, 44, 26)
            canvas = _draw_shadow_text(canvas, (790, 534), _short_team_name(ctx["team_b"], 18), name_font_b, anchor="mm")

    if ctx["kickoff_label"]:
        canvas = _draw_shadow_text(canvas, (540, 602), ctx["kickoff_label"], _load_font(38, style="display"), fill=(255, 255, 255, 255), shadow_offset=(2, 3), anchor="mm", stroke_width=2)

    canvas = _draw_odds_centered(canvas, ctx["odds_map"], center_x=540, y=654, accent_rgb=accent, is_en=ctx["is_en"], card_w=136, card_h=78)
    canvas = _draw_marketing_cta_block(
        canvas,
        center_x=540,
        headline_y=800,
        cta_y=922,
        headline=ctx["headline"],
        subline=ctx["subline"],
        cta=ctx["cta"],
        max_width=900,
        cta_fill=accent,
        cta_text=(255, 255, 255),
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"])


def _render_vertical_split(ctx: dict[str, Any]) -> Image.Image:
    """Layout 3 (images #3, #11) : Split vertical couleur marque / photo + MATCH DAY géant en haut."""
    canvas = ctx["base_bg"].convert("RGBA")
    accent = ctx["accent_rgb"]

    # Pan gauche couleur marque (52% largeur) + liseré blanc net.
    split_x = 562
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rectangle([0, 0, split_x, POSTER_HEIGHT], fill=(*accent, 236)),
            d.rectangle([split_x - 3, 0, split_x + 3, POSTER_HEIGHT], fill=(255, 255, 255, 245)),
        ),
    )
    # Voile léger en haut à droite pour KORA + MATCH DAY géant.
    top_shade = Image.new("RGBA", (1, 340))
    tp = top_shade.load()
    for y in range(340):
        tp[0, y] = (10, 14, 22, int(140 * (1.0 - y / 340.0)))
    canvas.alpha_composite(top_shade.resize((POSTER_WIDTH, 340), Image.Resampling.BILINEAR), (0, 0))

    # Logo KORA côté photo en haut à droite (le R rouge ressort parfaitement !).
    canvas = _paste_logo_transparent(canvas, ctx["brand_meta"].get("logo_path"), x=POSTER_WIDTH - 172, y=28, max_w=134, max_h=38)
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"]) if (ctx["is_live"] or ctx["is_vip"]) else canvas

    # Compétition à gauche en haut.
    canvas, y_lg = _draw_league_header(canvas, ctx["league_badge"], ctx["competition"], center_x=split_x // 2, top_y=36, badge_size=64)

    # Titre MATCH DAY XXL traversant la séparation.
    canvas = _draw_matchday_title(canvas, ctx["is_live"], ctx["live_score"], ctx["is_en"], center_x=540, center_y=max(216, y_lg + 62), max_width=980, start_size=128)

    # Duel empilé à gauche : [Blason 135px] + [Chevron noir/blanc nom].
    if ctx["badge_a"] is not None:
        canvas = _paste_image_centered(canvas, ctx["badge_a"], center_x=118, center_y=392, max_size=128)
        canvas = _draw_chevron_banner(canvas, 198, 362, split_x - 20, 422, _short_team_name(ctx["team_a"], 16), (16, 18, 26, 245), (255, 255, 255, 255), point_side="right")
    else:
        canvas = _draw_chevron_banner(canvas, 34, 360, split_x - 24, 424, _short_team_name(ctx["team_a"], 20), (16, 18, 26, 245), (255, 255, 255, 255), point_side="right")

    canvas = _draw_vs_emblem(canvas, split_x // 2, 474, style="circle", accent_rgb=accent, radius=28)

    if ctx["team_b"]:
        if ctx["badge_b"] is not None:
            canvas = _paste_image_centered(canvas, ctx["badge_b"], center_x=118, center_y=556, max_size=128)
            canvas = _draw_chevron_banner(canvas, 198, 526, split_x - 20, 586, _short_team_name(ctx["team_b"], 16), (255, 255, 255, 250), (16, 18, 26, 255), point_side="right")
        else:
            canvas = _draw_chevron_banner(canvas, 34, 524, split_x - 24, 588, _short_team_name(ctx["team_b"], 20), (255, 255, 255, 250), (16, 18, 26, 255), point_side="right")

    if ctx["kickoff_label"]:
        canvas = _draw_shadow_text(canvas, (split_x // 2, 638), ctx["kickoff_label"], _load_font(28, style="display"), anchor="mm")

    canvas = _draw_odds_centered(canvas, ctx["odds_map"], center_x=split_x // 2, y=680, accent_rgb=(16, 18, 26), is_en=ctx["is_en"], card_w=122, card_h=72, gap=12)

    # Bloc marketing complet dans la colonne marque : accroche + argumentaire + CTA blanc contrasté.
    canvas = _draw_marketing_cta_block(
        canvas,
        center_x=split_x // 2,
        headline_y=798,
        cta_y=930,
        headline=ctx["headline"],
        subline=ctx["subline"],
        cta=ctx["cta"],
        max_width=split_x - 64,
        cta_fill=(255, 255, 255),
        cta_text=accent,
    )

    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"])


def _render_banner_crest(ctx: dict[str, Any]) -> Image.Image:
    """Layout 4 (image #5) : Fanion de championnat en pointe en haut + blasons géants + rubans chevrons."""
    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=100, mid_alpha=52, bot_alpha=210)
    accent = ctx["accent_rgb"]

    # Grand fanion vertical en pointe centré en haut.
    pennant = [(210, 0), (870, 0), (870, 360), (540, 466), (210, 360)]
    pennant_inner = [(226, 0), (854, 0), (854, 348), (540, 446), (226, 348)]
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon([(x, y + 8) for x, y in pennant], fill=(0, 0, 0, 120)),
            d.polygon(pennant, fill=(*accent, 252)),
            d.polygon(pennant_inner, outline=(255, 255, 255, 130), width=3),
        ),
    )

    canvas = _paste_logo_transparent(canvas, ctx["brand_meta"].get("logo_path"), x=36, y=28, max_w=134, max_h=38)
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"])

    canvas, y_lg = _draw_league_header(canvas, ctx["league_badge"], ctx["competition"], center_x=540, top_y=36, badge_size=92)
    canvas = _draw_matchday_title(canvas, ctx["is_live"], ctx["live_score"], ctx["is_en"], center_x=540, center_y=y_lg + 58, max_width=580, start_size=76, stroke_width=2)
    if ctx["kickoff_label"]:
        canvas = _draw_shadow_text(canvas, (540, 346), ctx["kickoff_label"], _load_font(34, style="display"), anchor="mm")

    # Blasons XXL face à face juste sous la pointe du fanion.
    canvas = _draw_dual_crest_showcase(
        canvas, ctx["badge_a"], ctx["badge_b"], ctx["team_a"], ctx["team_b"],
        center_y=548, crest_size=166, accent_rgb=accent, vs_style="text", spacing=255,
    )

    if ctx["badge_a"] is not None or ctx["badge_b"] is not None:
        canvas = _draw_chevron_banner(canvas, 36, 650, 514, 706, _short_team_name(ctx["team_a"], 18), (*accent, 248), (255, 255, 255, 255), point_side="right")
        if ctx["team_b"]:
            canvas = _draw_chevron_banner(canvas, 566, 650, 1044, 706, _short_team_name(ctx["team_b"], 18), (*accent, 248), (255, 255, 255, 255), point_side="left")

    canvas = _draw_odds_centered(canvas, ctx["odds_map"], center_x=540, y=732, accent_rgb=accent, is_en=ctx["is_en"], card_w=128, card_h=72)
    canvas = _draw_marketing_cta_block(
        canvas,
        center_x=540,
        headline_y=838,
        cta_y=944,
        headline=ctx["headline"],
        subline=ctx["subline"],
        cta=ctx["cta"],
        max_width=900,
        cta_fill=(255, 255, 255),
        cta_text=accent,
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"])


def _render_gameweek_slate(ctx: dict[str, Any]) -> Image.Image:
    """Layout 5 (image #15 Gameweek 38) : Multi-matchs empilés avec blasons face à face et cotes."""
    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=140, mid_alpha=115, bot_alpha=215)
    accent = ctx["accent_rgb"]

    canvas = _paste_logo_transparent(canvas, ctx["brand_meta"].get("logo_path"), x=36, y=28, max_w=134, max_h=38)

    # Bandeau titre en haut centré façon GAMEWEEK.
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([200, 48, 880, 142], radius=16, fill=(255, 255, 255, 250)),
    )
    gw_title = "TOP FIXTURES" if ctx["is_en"] else "AFFICHE DE LA JOURNÉE"
    ImageDraw.Draw(canvas).text((540, 84), gw_title, font=_fit_display_font(ImageDraw.Draw(canvas), gw_title, 620, 52, 32), fill=(18, 22, 32, 255), anchor="mm")
    comp_sub = (ctx["competition"] or "MULTI-MATCH").upper()[:36]
    ImageDraw.Draw(canvas).text((540, 122), comp_sub, font=_load_font(20, style="bold"), fill=(*accent, 255), anchor="mm")

    if ctx["league_badge"] is not None:
        canvas = _paste_image_centered(canvas, ctx["league_badge"], center_x=540, center_y=194, max_size=70)

    # Jusqu'à 3 lignes de matchs empilées.
    slate_matches = ctx["slate_matches"][:3]
    row_y_positions = [242, 412, 582]
    for idx, entry in enumerate(slate_matches):
        ry = row_y_positions[idx]
        ta = _short_team_name(entry["team_a"], 15)
        tb = _short_team_name(entry["team_b"], 15)
        ba = entry.get("badge_a")
        bb = entry.get("badge_b")
        odds = entry.get("odds") or {}

        # Deux rubans opposés (couleur marque à gauche, blanc pur à droite).
        canvas = _draw_chevron_banner(canvas, 38, ry + 12, 502, ry + 90, "", (*accent, 240), (255, 255, 255, 255), point_side="right", tip_depth=26)
        canvas = _draw_chevron_banner(canvas, 578, ry + 12, 1042, ry + 90, "", (255, 255, 255, 246), (18, 22, 32, 255), point_side="left", tip_depth=26)

        if ba is not None:
            canvas = _paste_image_centered(canvas, ba, center_x=108, center_y=ry + 51, max_size=72)
            ImageDraw.Draw(canvas).text((314, ry + 51), ta, font=_fit_display_font(ImageDraw.Draw(canvas), ta, 280, 32, 18), fill=(255, 255, 255, 255), anchor="mm")
        else:
            ImageDraw.Draw(canvas).text((262, ry + 51), ta, font=_fit_display_font(ImageDraw.Draw(canvas), ta, 360, 32, 18), fill=(255, 255, 255, 255), anchor="mm")

        canvas = _draw_vs_emblem(canvas, 540, ry + 51, style="circle", accent_rgb=accent, radius=28)

        if bb is not None:
            canvas = _paste_image_centered(canvas, bb, center_x=972, center_y=ry + 51, max_size=72)
            ImageDraw.Draw(canvas).text((766, ry + 51), tb, font=_fit_display_font(ImageDraw.Draw(canvas), tb, 280, 32, 18), fill=(18, 22, 32, 255), anchor="mm")
        else:
            ImageDraw.Draw(canvas).text((818, ry + 51), tb, font=_fit_display_font(ImageDraw.Draw(canvas), tb, 360, 32, 18), fill=(18, 22, 32, 255), anchor="mm")

        # Ligne compacte de cotes sous chaque rencontre.
        canvas = _draw_odds_centered(canvas, odds, center_x=540, y=ry + 100, accent_rgb=accent, is_en=ctx["is_en"], card_w=108, card_h=50, gap=12)

    canvas = _draw_marketing_cta_block(
        canvas,
        center_x=540,
        headline_y=794,
        cta_y=926,
        headline=ctx["headline"],
        subline=ctx["subline"],
        cta=ctx["cta"],
        max_width=900,
        cta_fill=accent,
        cta_text=(255, 255, 255),
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"])


def export_campaign_poster(
    brief: MarketingBriefV2,
    output_path: Path,
    brand_meta: dict[str, Any],
    featured_match_raw: dict[str, Any] | None = None,
    kpi_meta: dict[str, Any] | None = None,
    promo_note: str = "",
    enable_ai_backdrop: bool = True,
    settings: Settings | None = None,
    unsplash_cache_dir: Path | None = None,
    layout_override: PosterLayout | str | None = None,
    badge_cache_dir: Path | None = None,
    league_cache_dir: Path | None = None,
    featured_matches_raw: list[dict[str, Any]] | None = None,
) -> Path:
    """Crée un flyer publicitaire B2C carré 1080x1080 avec blasons, photo Unsplash et 5 templates."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    meta = kpi_meta or {}
    is_en = str(meta.get("language", "fr")).lower() == "en"
    brand_name = str(brand_meta.get("name") or brief.brand_name or "Sports Betting")
    brand_rgb = _hex_to_rgb(brand_meta.get("primary_color"), (177, 0, 54))

    lead_rec = brief.featured_matches[0] if brief.featured_matches else None
    raw_match = featured_match_raw or (featured_matches_raw[0] if featured_matches_raw else {})
    competition = str(raw_match.get("competition") or (lead_rec.competition if lead_rec else "Sports"))
    if raw_match.get("home_team") and raw_match.get("away_team"):
        fixture_title = f"{raw_match['home_team']} vs {raw_match['away_team']}"
    elif lead_rec is not None:
        fixture_title = lead_rec.match_label
    else:
        fixture_title = brief.brief_title

    team_a, team_b = _split_teams(fixture_title)
    is_live = str(raw_match.get("match_status") or "").lower() == "live"
    is_vip = "vip" in brief.target_segment.lower()
    live_score = raw_match.get("live_score") if isinstance(raw_match.get("live_score"), dict) else None
    odds_map = raw_match.get("odds") if isinstance(raw_match.get("odds"), dict) else {}
    kickoff_raw = str(raw_match.get("kickoff_at_utc") or (lead_rec.kickoff_time_utc if lead_rec else ""))
    kickoff_label = _format_kickoff_label(kickoff_raw, is_en)

    # Construit la liste jusqu'à 3 rencontres pour le mode `gameweek_slate`.
    raw_list: list[dict[str, Any]] = []
    if raw_match:
        raw_list.append(raw_match)
    if featured_matches_raw:
        lead_key = f"{raw_match.get('home_team', '')}|{raw_match.get('away_team', '')}".lower()
        for m in featured_matches_raw:
            mk = f"{m.get('home_team', '')}|{m.get('away_team', '')}".lower()
            if mk != lead_key and m not in raw_list:
                raw_list.append(m)
            if len(raw_list) >= 3:
                break

    theme_name, bg_start, bg_end, accent_rgb = _detect_visual_theme(
        competition=competition,
        target_segment=brief.target_segment,
        brand_rgb=brand_rgb,
    )
    layout = _choose_layout(
        fixture_title,
        theme_name,
        is_live,
        multi_match_count=len(raw_list),
        layout_override=layout_override,
    )

    photo_bg = None
    badge_a = None
    badge_b = None
    league_badge = None
    slate_matches: list[dict[str, Any]] = []

    cfg = settings or get_settings()
    if enable_ai_backdrop:
        photo_bg = _fetch_unsplash_backdrop(
            theme_name=theme_name,
            competition=competition,
            fixture_title=fixture_title,
            settings=cfg,
            cache_dir=unsplash_cache_dir,
        )
        league_badge = fetch_league_badge(competition, settings=cfg, cache_dir=league_cache_dir)
        if team_a:
            badge_a = fetch_team_badge(team_a, theme_name=theme_name, settings=cfg, cache_dir=badge_cache_dir)
        if team_b:
            badge_b = fetch_team_badge(team_b, theme_name=theme_name, settings=cfg, cache_dir=badge_cache_dir)

    if layout == "gameweek_slate":
        for idx, m in enumerate(raw_list[:3]):
            ta = str(m.get("home_team") or team_a)
            tb = str(m.get("away_team") or team_b)
            m_theme, _, _, _ = _detect_visual_theme(str(m.get("competition") or competition), brief.target_segment, brand_rgb)
            if idx == 0:
                ba, bb = badge_a, badge_b
            elif enable_ai_backdrop:
                ba = fetch_team_badge(ta, theme_name=m_theme, settings=cfg, cache_dir=badge_cache_dir)
                bb = fetch_team_badge(tb, theme_name=m_theme, settings=cfg, cache_dir=badge_cache_dir)
            else:
                ba, bb = None, None
            slate_matches.append({"team_a": ta, "team_b": tb, "badge_a": ba, "badge_b": bb, "odds": m.get("odds") or {}})

    base_bg = photo_bg if photo_bg is not None else _draw_vibrant_studio_backdrop(bg_start, bg_end, accent_rgb)
    headline, subline, cta = _resolve_b2c_poster_copy(
        brief=brief,
        theme_name=theme_name,
        competition=competition,
        fixture_title=fixture_title,
        promo_note=promo_note,
        is_live=is_live,
        is_en=is_en,
    )
    # Si le marketeur saisit explicitement une promo, elle est mise en avant en subline
    # complète sous une accroche courte punchy avec un CTA orienté offre.
    clean_promo = (promo_note or "").strip()
    if clean_promo and not _contains_forbidden_crm_jargon(clean_promo):
        headline = "SPECIAL MATCHDAY OFFER!" if is_en else "OFFRE SPÉCIALE DU JOUR !"
        subline = clean_promo
        cta = "CLAIM OFFER" if is_en else "PROFITER DE L'OFFRE"

    raw_payments = brand_meta.get("payment_methods")
    payments = [str(p) for p in raw_payments] if isinstance(raw_payments, list) and raw_payments else list(brief.local_payment_integration[:4])
    platform_label = _resolve_platform_display_label(brand_meta, brand_name)

    ctx: dict[str, Any] = {
        "base_bg": base_bg,
        "brand_meta": brand_meta,
        "competition": competition,
        "kickoff_label": kickoff_label,
        "team_a": team_a,
        "team_b": team_b,
        "badge_a": badge_a,
        "badge_b": badge_b,
        "league_badge": league_badge,
        "odds_map": odds_map,
        "headline": headline,
        "subline": subline,
        "cta": cta,
        "accent_rgb": accent_rgb,
        "is_live": is_live,
        "live_score": live_score,
        "is_vip": is_vip,
        "payments": payments,
        "platform_label": platform_label,
        "is_en": is_en,
        "slate_matches": slate_matches or [{"team_a": team_a, "team_b": team_b, "badge_a": badge_a, "badge_b": badge_b, "odds": odds_map}],
    }

    renderer = {
        "diagonal_clash": _render_diagonal_clash,
        "stadium_hero": _render_stadium_hero,
        "vertical_split": _render_vertical_split,
        "banner_crest": _render_banner_crest,
        "gameweek_slate": _render_gameweek_slate,
    }[layout]

    final_canvas = renderer(ctx)
    final_canvas.convert("RGB").save(output_path, "PNG", optimize=True)
    return output_path
