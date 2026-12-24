"""Générateur d'affiches publicitaires B2C marque blanche multi-formats (PNG HD).

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/strategy_service.py` (V2 et Agent Kora V3).
- Ce qu'il produit : de vraies affiches de paris sportifs **100 % marque blanche** :
  - **Met en avant la PLATEFORME DE PARIS** (ex : `Plateforme Bet 1` ou son domaine
    commercial et son vrai logo s'il est configuré) — **jamais le logo KORA**.
  - **5 formats distincts** en rotation :
    1. `diagonal_clash`  (1080×1080 — Carré 1:1)
    2. `stadium_hero`    (1280×720  — Paysage 16:9 broadcast 2 colonnes)
    3. `vertical_split`  (1200×750  — Éditorial 16:10 blanc lumineux + photo)
    4. `banner_crest`    (1080×1350 — Portrait 4:5 fanion + panneau score)
    5. `gameweek_slate`  (1080×1350 — Portrait 4:5 multi-matchs moderne)
  - **3 ambiances couleurs pro cohérentes** dérivées de la couleur officielle de la
    plateforme (`broadcast_dark`, `brand_signature`, `editorial_light`).
  - **Symétrie stricte** : les blasons d'équipes ne s'affichent que si les **2 vrais
    blasons officiels** sont disponibles (jamais un blason seul face à du texte), et
    les deux noms d'équipes partagent **exactement la même taille de police**.
  - **Typographie broadcast moderne** (`Segoe UI Black` / `Bahnschrift`, sans contours
    cartoon) + **bloc marketing complet** (accroche + argumentaire + CTA centré).
"""

from __future__ import annotations

import io
import json
import logging
import math
import re
import secrets
import time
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

LAYOUT_DIMENSIONS: dict[PosterLayout, tuple[int, int]] = {
    "diagonal_clash": (1080, 1080),
    "stadium_hero": (1280, 720),
    "vertical_split": (1200, 750),
    "banner_crest": (1080, 1350),
    "gameweek_slate": (1080, 1350),
}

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

_PALETTE_NAMES: tuple[str, ...] = (
    "broadcast_dark",
    "brand_signature",
    "editorial_light",
)
_LEGACY_PALETTE_ALIASES: dict[str, str] = {
    "brand_crimson": "brand_signature",
    "royal_cobalt": "broadcast_dark",
    "pitch_emerald": "editorial_light",
    "midnight_gold": "broadcast_dark",
    "sports_amber": "brand_signature",
}

_RECENT_IDS_FILE = "_recent_ids.json"
_MAX_RECENT_IDS = 30
_MAX_CACHED_IMAGES = 150
_LAST_LAYOUT_USED: str | None = None
_LAST_PALETTE_USED: str | None = None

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

_B2C_VARIANTS_FR: dict[str, list[tuple[str, str, str]]] = {
    "live": [
        ("LE MATCH S'EMBALLE !", "Les cotes évoluent à chaque action. Validez votre pari en direct avant le moment décisif !", "PARIER EN DIRECT"),
        ("TOUT SE JOUE MAINTENANT !", "Profitez de la tension du live et saisissez les meilleures cotes instantanément.", "MISER EN LIVE"),
        ("ADRÉNALINE EN DIRECT !", "Le moment décisif approche. Placez votre pronostic live et vibrez à chaque seconde.", "JOUER EN DIRECT"),
    ],
    "football": [
        ("SOIRÉE DE GRAND FOOTBALL", "Votre pronostic peut faire la différence ce soir. Placez votre mise avant le coup d'envoi.", "PARIER MAINTENANT"),
        ("FAITES VIBRER LE STADE", "Cotes officielles et paiements rapides : entrez dans le match et visez la victoire.", "JOUER MAINTENANT"),
        ("L'HEURE DU GRAND CHOC", "Faites confiance à votre instinct et validez votre ticket avant le sifflet initial.", "TENTER MA CHANCE"),
        ("VIVEZ CHAQUE BUT", "Misez sur votre favori ce soir avec une expérience de pari rapide et sécurisée.", "ENTRER DANS LE JEU"),
    ],
    "american_football": [
        ("CHAQUE YARD COMPTE", "Les cotes {comp} sont ouvertes. Soutenez votre équipe favorite jusqu'au touchdown final.", "PARIER MAINTENANT"),
        ("PRÊT POUR LE TOUCHDOWN ?", "Choisissez votre vainqueur avant le coup d'envoi et vivez chaque action à fond.", "JOUER MAINTENANT"),
    ],
    "basketball": [
        ("LE PARQUET S'ENFLAMME", "Saisissez les cotes avant l'entre-deux et misez sur l'équipe qui fera la différence.", "PARIER MAINTENANT"),
        ("MONEY TIME CE SOIR", "Deux équipes, un seul vainqueur. Validez votre ticket et vivez chaque panier décisif.", "JOUER MAINTENANT"),
    ],
    "combat": [
        ("LE GONG VA RETENTIR", "Choisissez votre champion avant le round 1 et profitez des meilleures cotes du combat.", "PARIER MAINTENANT"),
        ("QUI RESTERA DEBOUT ?", "Un coup peut tout changer : placez votre pronostic avant l'entrée sur le ring.", "JOUER MAINTENANT"),
    ],
    "hockey": [
        ("CHOC SUR LA GLACE", "Les cotes {comp} sont prêtes. Misez avant le premier engagement et suivez l'action.", "PARIER MAINTENANT"),
    ],
    "rugby": [
        ("LE CHOC DES TITANS", "Placez votre pari avant le coup de sifflet et vibrez sur chaque essai décisif.", "PARIER MAINTENANT"),
    ],
    "handball": [
        ("DUEL À 100 À L'HEURE", "Misez sur votre vainqueur en {comp} avant le coup d'envoi et suivez le rythme.", "PARIER MAINTENANT"),
    ],
    "cricket": [
        ("CHAQUE RUN COMPTE", "Choisissez votre équipe sur {comp} et placez votre mise avant la première balle.", "PARIER MAINTENANT"),
    ],
    "tennis": [
        ("BALLE DE MATCH", "Misez avant le premier service et accompagnez votre joueur jusqu'à la victoire.", "PARIER MAINTENANT"),
    ],
    "casino": [
        ("TENTEZ LE COUP D'ÉCLAT", "Rejoignez les tables maintenant et vivez des sensations fortes à chaque tour.", "JOUER MAINTENANT"),
    ],
    "vip": [
        ("AFFICHE DES GRANDS JOUEURS", "Vivez {comp} au plus haut niveau avec des cotes exclusives et un jeu sans attente.", "ENTRER MAINTENANT"),
    ],
    "general": [
        ("À VOUS DE JOUER", "Faites votre pronostic sur {comp} avant le coup d'envoi avec des cotes officielles.", "PARIER MAINTENANT"),
    ],
}

_B2C_VARIANTS_EN: dict[str, list[tuple[str, str, str]]] = {
    "live": [
        ("EVERY SECOND COUNTS", "Odds shift with every play. Lock in your live bet before the next big moment.", "BET LIVE NOW"),
        ("ACTION IS HEATING UP", "Pick your side right now and grab sharp in-play odds before the next swing.", "PLAY LIVE"),
    ],
    "football": [
        ("BIG MATCHDAY ENERGY", "Your call can win tonight. Back your favorite before kickoff with official odds.", "BET NOW"),
        ("SHOWTIME ON THE PITCH", "Official {comp} odds are live and payouts are fast. Step in and pick your winner.", "PLAY NOW"),
        ("TRUST YOUR INSTINCT", "Choose your winning side ahead of kickoff and turn matchday passion into action.", "PICK WINNER"),
    ],
    "american_football": [
        ("GRIDIRON SHOWDOWN", "Every drive counts — back your side before kickoff and ride every touchdown.", "BET NOW"),
    ],
    "basketball": [
        ("GAME TIME ON COURT", "Back your team before tip-off and catch every clutch moment with sharp odds.", "BET NOW"),
    ],
    "combat": [
        ("FIGHT NIGHT IS HERE", "One punch changes everything. Pick your champion before round one begins.", "BET NOW"),
    ],
    "hockey": [
        ("FACE-OFF ON THE ICE", "Back your team before puck drop and lock in sharp official odds now.", "BET NOW"),
    ],
    "rugby": [
        ("POWER ON THE PITCH", "Pick your winner ahead of kickoff and feel every decisive try.", "BET NOW"),
    ],
    "handball": [
        ("FAST-PACED ACTION", "Back your side before throw-off and play the sharpest odds tonight.", "BET NOW"),
    ],
    "cricket": [
        ("EVERY WICKET MATTERS", "Make your match call on {comp} before the first ball is bowled.", "BET NOW"),
    ],
    "tennis": [
        ("MATCH POINT ENERGY", "Back your player ahead of the serve and ride every rally to victory.", "BET NOW"),
    ],
    "casino": [
        ("FEEL THE THRILL", "Step in now and turn every round into pure excitement with instant payouts.", "PLAY NOW"),
    ],
    "vip": [
        ("PLAY AT THE TOP", "Exclusive {comp} action awaits — lock in your pick with priority service.", "ENTER NOW"),
    ],
    "general": [
        ("BACK YOUR INSTINCT", "Official {comp} odds are live now. Place your pick in seconds.", "BET NOW"),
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
    """Typographie broadcast moderne (Segoe UI Black / Bahnschrift — fini Impact)."""
    font_map = {
        "display": [
            r"C:\Windows\Fonts\seguibl.ttf",
            r"C:\Windows\Fonts\bahnschrift.ttf",
            r"C:\Windows\Fonts\ariblk.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ],
        "bold": [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\seguisb.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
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
    """Détermine le thème sportif (photo Unsplash & filtrage) couvrant les 58 compétitions."""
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


def _resolve_palette(
    brand_rgb: tuple[int, int, int],
    theme_name: str,
    palette_override: str | None = None,
) -> tuple[str, dict[str, tuple[int, int, int]]]:
    """3 ambiances pro cohérentes ancrées sur la couleur de la PLATEFORME de paris."""
    global _LAST_PALETTE_USED

    gold_accent = (229, 184, 75)
    obsidian = (13, 17, 23)
    deep_ink = (15, 23, 42)
    crisp_white = (248, 250, 252)

    # Nuance plus sombre de la marque pour un dégradé studio riche et homogène.
    brand_dark = (
        max(12, int(brand_rgb[0] * 0.42)),
        max(14, int(brand_rgb[1] * 0.42)),
        max(20, int(brand_rgb[2] * 0.42)),
    )

    palettes: dict[str, dict[str, tuple[int, int, int]]] = {
        "broadcast_dark": {
            "primary": brand_rgb,
            "secondary": obsidian,
            "highlight": gold_accent,
            "cta_fill": brand_rgb,
            "cta_text": (255, 255, 255),
            "bg_start": obsidian,
            "bg_end": (24, 30, 44),
        },
        "brand_signature": {
            "primary": brand_rgb,
            "secondary": (17, 22, 34),
            "highlight": (255, 255, 255),
            "cta_fill": (255, 255, 255),
            "cta_text": brand_rgb,
            "bg_start": brand_dark,
            "bg_end": (17, 22, 34),
        },
        "editorial_light": {
            "primary": brand_rgb,
            "secondary": deep_ink,
            "highlight": brand_rgb,
            "cta_fill": brand_rgb,
            "cta_text": (255, 255, 255),
            "bg_start": crisp_white,
            "bg_end": (226, 232, 240),
        },
    }

    if palette_override:
        resolved = _LEGACY_PALETTE_ALIASES.get(palette_override, palette_override)
        if resolved in palettes:
            _LAST_PALETTE_USED = resolved
            return resolved, palettes[resolved]

    candidates = ["broadcast_dark", "brand_signature"] if theme_name in ("vip", "casino") else list(_PALETTE_NAMES)
    non_repeating = [name for name in candidates if name != _LAST_PALETTE_USED] or candidates
    chosen = secrets.choice(non_repeating)
    _LAST_PALETTE_USED = chosen
    return chosen, palettes[chosen]


def _choose_layout(
    theme_name: str,
    is_live: bool,
    multi_match_count: int = 1,
    layout_override: str | None = None,
) -> PosterLayout:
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
    brightened = ImageEnhance.Brightness(img).enhance(1.05)
    saturated = ImageEnhance.Color(brightened).enhance(1.16)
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
        (cache_dir / _RECENT_IDS_FILE).write_text(
            json.dumps(recent[-_MAX_RECENT_IDS:], ensure_ascii=False), encoding="utf-8"
        )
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
    target_size: tuple[int, int] = (POSTER_WIDTH, POSTER_HEIGHT),
) -> Image.Image | None:
    resolved_cache = cache_dir or DEFAULT_UNSPLASH_CACHE_DIR
    access_key = (settings.unsplash_access_key or "").strip()
    query_pool = list(_UNSPLASH_QUERY_POOLS.get(theme_name, [f"{competition} match".strip(), "sports stadium"]))

    tw, th = target_size
    orientation = "landscape" if tw > th else ("portrait" if th > tw else "squarish")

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
                fitted = ImageOps.fit(img.convert("RGB"), target_size, Image.Resampling.LANCZOS)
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
                    "orientation": orientation,
                    "per_page": 30,
                    "page": page,
                    "order_by": "relevant",
                    "content_filter": "high",
                }
                resp = _get_with_retry(client, "https://api.unsplash.com/search/photos", params=params)
                if resp is None or resp.status_code != 200:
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
                    fitted = ImageOps.fit(img.convert("RGB"), target_size, Image.Resampling.LANCZOS)
                    return _boost_photo_vibrancy(fitted)

            photo_url = str((item.get("urls") or {}).get("regular") or "").strip()
            if not photo_url:
                return _pick_local_cached()
            img_resp = _get_with_retry(client, photo_url)
            if img_resp is None or img_resp.status_code != 200 or not img_resp.content:
                return _pick_local_cached()
            with Image.open(io.BytesIO(img_resp.content)) as loaded:
                fitted = ImageOps.fit(loaded.convert("RGB"), target_size, Image.Resampling.LANCZOS)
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
    size: tuple[int, int] = (POSTER_WIDTH, POSTER_HEIGHT),
) -> Image.Image:
    w, h = size
    grad_row = Image.new("RGB", (w, 1))
    px = grad_row.load()
    for x in range(w):
        ratio = x / float(max(1, w - 1))
        px[x, 0] = (
            int(bg_start[0] + (bg_end[0] - bg_start[0]) * ratio),
            int(bg_start[1] + (bg_end[1] - bg_start[1]) * ratio),
            int(bg_start[2] + (bg_end[2] - bg_start[2]) * ratio),
        )
    base = grad_row.resize((w, h), Image.Resampling.BILINEAR).convert("RGBA")

    def _draw_light(gd: ImageDraw.ImageDraw) -> None:
        max_r = int(max(w, h) * 0.48)
        for radius in range(max_r, 40, -34):
            alpha = int(max(2, (1.0 - radius / float(max_r + 20)) * 18))
            gd.ellipse(
                [w // 2 - radius, int(h * 0.25) - radius, w // 2 + radius, int(h * 0.25) + radius],
                fill=(255, 255, 255, alpha),
            )
        gd.polygon(
            [(int(w * 0.62), 0), (int(w * 0.84), 0), (int(w * 0.44), h), (int(w * 0.22), h)],
            fill=(*accent_rgb, 28),
        )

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
        "NEWCASTLE UNITED": "NEWCASTLE UTD",
        "JACKSONVILLE STATE": "JACKSONVILLE ST.",
        "LOUISIANA RAGIN": "LA. RAGIN",
        "SOUTH CAROLINA": "S. CAROLINA",
        "EAST CAROLINA": "E. CAROLINA",
    }
    for full, short in replacements.items():
        if full in clean:
            clean = clean.replace(full, short)
    return clean if len(clean) <= max_len else clean[: max_len - 1].rstrip() + "."


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int, max_lines: int = 2) -> list[str]:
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


def _fit_display_font_size(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int = 64,
    min_size: int = 20,
) -> int:
    for size in range(start_size, min_size - 1, -2):
        font = _load_font(size, style="display")
        bbox = draw.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return size
    return min_size


def _fit_display_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int = 64,
    min_size: int = 20,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return _load_font(_fit_display_font_size(draw, text, max_width, start_size, min_size), style="display")


def _paired_display_font(
    draw: ImageDraw.ImageDraw,
    text_a: str,
    text_b: str,
    max_width: int,
    start_size: int = 44,
    min_size: int = 20,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Garantit EXACTEMENT la même taille de police pour les 2 équipes qui s'affrontent."""
    size_a = _fit_display_font_size(draw, text_a, max_width, start_size, min_size) if text_a else start_size
    size_b = _fit_display_font_size(draw, text_b, max_width, start_size, min_size) if text_b else start_size
    return _load_font(min(size_a, size_b), style="display")


def _draw_shadow_text(
    canvas: Image.Image,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
    shadow_offset: tuple[int, int] = (2, 4),
    anchor: str | None = None,
) -> Image.Image:
    shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sx, sy = pos[0] + shadow_offset[0], pos[1] + shadow_offset[1]
    kwargs: dict[str, Any] = {}
    if anchor:
        kwargs["anchor"] = anchor
    sd.text((sx, sy), text, font=font, fill=(0, 0, 0, 165), **kwargs)
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=4.0))
    out = Image.alpha_composite(canvas, shadow_layer)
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


def _draw_platform_brand_mark(
    canvas: Image.Image,
    brand_meta: dict[str, Any],
    platform_label: str,
    x: int,
    y: int,
    accent_rgb: tuple[int, int, int],
    variant: Literal["light", "dark"] = "light",
    max_w: int = 210,
    max_h: int = 44,
) -> Image.Image:
    """Affiche UNIQUEMENT la marque de la plateforme de paris (jamais le logo KORA)."""
    raw_logo = str(brand_meta.get("logo_path") or "").strip()
    if raw_logo:
        low_name = Path(raw_logo).name.lower()
        # Refuse tout logo Kora ou placeholder générique sur l'affiche client.
        if "kora" not in low_name and "placeholder" not in low_name:
            resolved_p = Path(raw_logo) if Path(raw_logo).is_absolute() else (PROJECT_ROOT / raw_logo)
            if resolved_p.exists() and resolved_p.is_file():
                try:
                    logo = _strip_white_background_to_alpha(Image.open(resolved_p))
                    logo.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
                    canvas.alpha_composite(logo, (x, y))
                    return canvas
                except Exception as exc:
                    logger.debug("Logo plateforme ignoré (%s) : %s", resolved_p, exc)

    # Wordmark typographique marque blanche pro (barre d'accent + nom officiel en capitales).
    label_txt = (platform_label or "SPORTS BETTING").strip().upper()[:24]
    font = _load_font(19, style="display")
    text_color = (255, 255, 255, 255) if variant == "light" else (15, 23, 42, 255)
    bar_color = (*accent_rgb, 255)
    bar_w, bar_h = 5, 26
    cy = y + 17

    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([x, cy - bar_h // 2, x + bar_w, cy + bar_h // 2], radius=3, fill=bar_color),
    )
    if variant == "light":
        return _draw_shadow_text(canvas, (x + 14, cy), label_txt, font, fill=text_color, shadow_offset=(1, 2), anchor="lm")
    ImageDraw.Draw(canvas).text((x + 14, cy), label_txt, font=font, fill=text_color, anchor="lm")
    return canvas


def _paste_image_centered(
    canvas: Image.Image,
    img: Image.Image | None,
    center_x: int,
    center_y: int,
    max_size: int = 156,
    shadow_alpha: int = 150,
) -> Image.Image:
    """Incruste un vrai blason PNG transparent normalisé dans une boîte optique carrée."""
    if img is None:
        return canvas
    try:
        scaled = ImageOps.contain(img.convert("RGBA"), (max_size, max_size), Image.Resampling.LANCZOS)
        px = center_x - scaled.width // 2
        py = center_y - scaled.height // 2
        alpha_mask = scaled.split()[-1]
        shadow = Image.new("RGBA", scaled.size, (0, 0, 0, 0))
        shadow.putalpha(alpha_mask)
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shadow_layer.paste((0, 0, 0, shadow_alpha), (px + 2, py + 5), shadow)
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=4.5))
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
    badge_size: int = 68,
    text_color: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> tuple[Image.Image, int]:
    """Affiche le vrai logo de compétition s'il existe, sinon uniquement le texte propre."""
    y_cur = top_y
    if league_badge is not None:
        canvas = _paste_image_centered(
            canvas, league_badge, center_x=center_x, center_y=y_cur + badge_size // 2, max_size=badge_size, shadow_alpha=110
        )
        y_cur += badge_size + 12
    comp_font = _load_font(19, style="bold")
    comp_txt = (competition or "SPORT").upper()[:32]
    canvas = _draw_shadow_text(canvas, (center_x, y_cur + 11), comp_txt, comp_font, fill=text_color, shadow_offset=(1, 2), anchor="mm")
    return canvas, y_cur + 28


def _draw_matchday_title(
    canvas: Image.Image,
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_en: bool,
    center_x: int,
    center_y: int,
    max_width: int = 920,
    start_size: int = 96,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> Image.Image:
    if is_live:
        score = ""
        if live_score and live_score.get("home") is not None and live_score.get("away") is not None:
            score = f" {live_score['home']}-{live_score['away']}"
        title_txt = f"LIVE NOW{score}" if is_en else f"EN DIRECT{score}"
    else:
        title_txt = "MATCH DAY" if is_en else "JOUR DE MATCH"
    font = _fit_display_font(ImageDraw.Draw(canvas), title_txt, max_width=max_width, start_size=start_size, min_size=44)
    return _draw_shadow_text(canvas, (center_x, center_y), title_txt, font, fill=fill, shadow_offset=(3, 6), anchor="mm")


def _draw_vs_emblem(
    canvas: Image.Image,
    center_x: int,
    center_y: int,
    style: Literal["pill", "circle", "text"],
    accent_rgb: tuple[int, int, int],
    radius: int = 30,
) -> Image.Image:
    if style == "circle":
        canvas = _composite_shapes(
            canvas,
            lambda d: (
                d.ellipse([center_x - radius, center_y - radius, center_x + radius, center_y + radius], fill=(*accent_rgb, 255), outline=(255, 255, 255, 220), width=2),
            ),
        )
        ImageDraw.Draw(canvas).text((center_x, center_y), "VS", font=_load_font(int(radius * 0.85), style="display"), fill=(255, 255, 255, 255), anchor="mm")
        return canvas
    if style == "pill":
        pw, ph = 58, 34
        canvas = _composite_shapes(
            canvas,
            lambda d: d.rounded_rectangle([center_x - pw // 2, center_y - ph // 2, center_x + pw // 2, center_y + ph // 2], radius=17, fill=(*accent_rgb, 245)),
        )
        ImageDraw.Draw(canvas).text((center_x, center_y), "VS", font=_load_font(18, style="display"), fill=(255, 255, 255, 255), anchor="mm")
        return canvas
    return _draw_shadow_text(canvas, (center_x, center_y), "VS", _load_font(38, style="display"), fill=(255, 255, 255, 235), shadow_offset=(2, 3), anchor="mm")


def _draw_odds_centered(
    canvas: Image.Image,
    odds_map: dict[str, Any],
    center_x: int,
    y: int,
    accent_rgb: tuple[int, int, int],
    is_en: bool,
    card_w: int = 128,
    card_h: int = 76,
    gap: int = 14,
    show_caption: bool = False,
    light_surface: bool = False,
) -> Image.Image:
    has_draw_odd = isinstance(odds_map.get("X"), (int, float))
    entries = (
        [("1", odds_map.get("1")), ("X", odds_map.get("X")), ("2", odds_map.get("2"))]
        if has_draw_odd
        else [("1", odds_map.get("1")), ("2", odds_map.get("2"))]
    )
    total_w = card_w * len(entries) + gap * (len(entries) - 1)
    start_x = center_x - total_w // 2

    if show_caption:
        cap_col = (71, 85, 105, 255) if light_surface else (226, 232, 240, 225)
        cap_txt = "OFFICIAL ODDS" if is_en else "COTES OFFICIELLES"
        if light_surface:
            ImageDraw.Draw(canvas).text((center_x, y - 16), cap_txt, font=_load_font(12, style="bold"), fill=cap_col, anchor="mm")
        else:
            canvas = _draw_shadow_text(canvas, (center_x, y - 16), cap_txt, _load_font(12, style="bold"), fill=cap_col, shadow_offset=(1, 1), anchor="mm")

    def _cards(d: ImageDraw.ImageDraw) -> None:
        for idx in range(len(entries)):
            x0 = start_x + idx * (card_w + gap)
            is_hi = idx == 0
            if not light_surface:
                d.rounded_rectangle([x0 + 1, y + 3, x0 + card_w + 1, y + card_h + 3], radius=12, fill=(0, 0, 0, 80))
            d.rounded_rectangle(
                [x0, y, x0 + card_w, y + card_h],
                radius=12,
                fill=(*accent_rgb, 255) if is_hi else ((255, 255, 255, 255) if light_surface else (255, 255, 255, 246)),
                outline=(*accent_rgb, 255) if is_hi else ((203, 213, 225, 255) if light_surface else (255, 255, 255, 45)),
                width=2 if light_surface else 1,
            )

    canvas = _composite_shapes(canvas, _cards)
    draw = ImageDraw.Draw(canvas)
    is_compact = card_h < 62
    lbl_font = _load_font(11 if is_compact else 13, style="bold")
    val_font = _load_font(20 if is_compact else 28, style="display")
    lbl_y = y + (13 if is_compact else 18)
    val_y = y + (34 if is_compact else 48)
    for idx, (label, val) in enumerate(entries):
        x0 = start_x + idx * (card_w + gap)
        is_hi = idx == 0
        txt_col = (255, 255, 255, 255) if is_hi else (15, 23, 42, 255)
        sub_col = (255, 238, 240, 230) if is_hi else (71, 85, 105, 235)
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
    shadow: bool = True,
) -> Image.Image:
    btn_font = _load_font(19, style="display")
    clean_lbl = (label or "PARIER MAINTENANT").strip().upper()
    measure = ImageDraw.Draw(canvas)
    tb = measure.textbbox((0, 0), clean_lbl, font=btn_font)
    btn_w = max(214, (tb[2] - tb[0]) + 76)
    btn_h = 52
    x0 = center_x - btn_w // 2
    y0 = center_y - btn_h // 2
    x1 = x0 + btn_w
    y1 = y0 + btn_h

    def _paint(d: ImageDraw.ImageDraw) -> None:
        if shadow:
            d.rounded_rectangle([x0 + 1, y0 + 4, x1 + 1, y1 + 4], radius=26, fill=(0, 0, 0, 105))
        d.rounded_rectangle([x0, y0, x1, y1], radius=26, fill=(*fill_rgb, 255))
        ax = x1 - 24
        d.line([(ax - 5, center_y - 6), (ax + 2, center_y), (ax - 5, center_y + 6)], fill=(*text_rgb, 255), width=3)

    canvas = _composite_shapes(canvas, _paint)
    ImageDraw.Draw(canvas).text((center_x - 8, center_y), clean_lbl, font=btn_font, fill=(*text_rgb, 255), anchor="mm")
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
    light_surface: bool = False,
) -> Image.Image:
    measure = ImageDraw.Draw(canvas)
    h_text = (headline or "").strip().upper()
    h_color = (15, 23, 42, 255) if light_surface else (255, 255, 255, 255)
    s_color = (51, 65, 85, 255) if light_surface else (241, 245, 249, 245)

    if h_text:
        h_font = _fit_display_font(measure, h_text, max_width=max_width, start_size=30 if max_width >= 600 else 25, min_size=18)
        if light_surface:
            ImageDraw.Draw(canvas).text((center_x, headline_y), h_text, font=h_font, fill=h_color, anchor="mm")
        else:
            canvas = _draw_shadow_text(canvas, (center_x, headline_y), h_text, h_font, fill=h_color, shadow_offset=(1, 2), anchor="mm")

    clean_sub = (subline or "").strip()
    if clean_sub:
        sub_font = _load_font(19 if max_width >= 600 else 17, style="regular")
        lines = _wrap_text(ImageDraw.Draw(canvas), clean_sub, sub_font, max_width=max_width, max_lines=2)
        if len(lines) == 2 and lines[-1].endswith("...") and max_width < 600:
            sub_font = _load_font(15, style="regular")
            lines = _wrap_text(ImageDraw.Draw(canvas), clean_sub, sub_font, max_width=max_width, max_lines=2)
        line_h = 25 if max_width >= 600 else 22
        avail_top = headline_y + 22
        avail_bot = cta_y - 32
        total_h = len(lines) * line_h
        extra = max(0, avail_bot - avail_top - total_h)
        block_top = avail_top + min(12, extra // 3)
        for i, line in enumerate(lines):
            ly = block_top + i * line_h + line_h // 2
            if light_surface:
                ImageDraw.Draw(canvas).text((center_x, ly), line, font=sub_font, fill=s_color, anchor="mm")
            else:
                canvas = _draw_shadow_text(canvas, (center_x, ly), line, sub_font, fill=s_color, shadow_offset=(1, 2), anchor="mm")

    return _draw_cta_centered(
        canvas,
        center_x=center_x,
        center_y=cta_y,
        label=cta,
        fill_rgb=cta_fill,
        text_rgb=cta_text,
        shadow=not light_surface,
    )


def _draw_minus_18_badge(canvas: Image.Image, center_x: int, center_y: int, radius: int = 18) -> Image.Image:
    canvas = _composite_shapes(
        canvas,
        lambda d: d.ellipse(
            [center_x - radius, center_y - radius, center_x + radius, center_y + radius],
            fill=(220, 38, 38, 255),
            outline=(255, 255, 255, 240),
            width=2,
        ),
    )
    ImageDraw.Draw(canvas).text((center_x, center_y), "-18", font=_load_font(14, style="bold"), fill=(255, 255, 255, 255), anchor="mm")
    return canvas


def _draw_footer_bar(
    canvas: Image.Image,
    payments: list[str],
    platform_label: str,
    is_en: bool,
    bar_h: int = 62,
    light_surface: bool = False,
) -> Image.Image:
    w, h = canvas.size
    y0 = h - bar_h
    cy = y0 + bar_h // 2
    bg = (241, 245, 249, 252) if light_surface else (10, 14, 22, 238)
    txt_pay = (71, 85, 105, 255) if light_surface else (226, 232, 240, 225)
    txt_brand = (15, 23, 42, 255) if light_surface else (255, 255, 255, 255)

    canvas = _composite_shapes(canvas, lambda d: d.rectangle([0, y0, w, h], fill=bg))
    if light_surface:
        canvas = _composite_shapes(canvas, lambda d: d.line([(0, y0), (w, y0)], fill=(203, 213, 225, 255), width=2))
    draw = ImageDraw.Draw(canvas)
    payments_str = " · ".join(str(p) for p in payments[:4]) if payments else ("Instant deposits" if is_en else "Dépôts instantanés")
    draw.text((34, cy), payments_str[:46], font=_load_font(14, style="bold"), fill=txt_pay, anchor="lm")
    draw.text((w // 2, cy), platform_label, font=_load_font(16, style="bold"), fill=txt_brand, anchor="mm")
    return _draw_minus_18_badge(canvas, center_x=w - 48, center_y=cy, radius=17)


def _draw_live_pill(
    canvas: Image.Image,
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    is_en: bool,
    x_right: int | None = None,
    top_y: int = 28,
) -> Image.Image:
    if is_live:
        score = f" {live_score['home']}-{live_score['away']}" if (live_score and live_score.get("home") is not None and live_score.get("away") is not None) else ""
        txt = f"LIVE{score}" if is_en else f"EN DIRECT{score}"
        fill = (220, 38, 38, 255)
    elif is_vip:
        txt = "VIP EXCLUSIVE" if is_en else "VIP"
        fill = (186, 126, 18, 255)
    else:
        return canvas
    font = _load_font(14, style="bold")
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), txt, font=font)
    pill_w = (tb[2] - tb[0]) + 42
    rx = x_right if x_right is not None else (canvas.width - 34)
    x0 = rx - pill_w
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rounded_rectangle([x0, top_y, rx, top_y + 34], radius=17, fill=fill, outline=(255, 255, 255, 200), width=1),
            d.ellipse([x0 + 13, top_y + 12, x0 + 23, top_y + 22], fill=(255, 255, 255, 255)),
        ),
    )
    ImageDraw.Draw(canvas).text((x0 + 30, top_y + 17), txt, font=font, fill=(255, 255, 255, 255), anchor="lm")
    return canvas


def _apply_soft_vignette(canvas: Image.Image, top_alpha: int = 120, mid_alpha: int = 40, bot_alpha: int = 195) -> Image.Image:
    w, h = canvas.size
    vert = Image.new("RGBA", (1, h))
    vp = vert.load()
    for y in range(h):
        r = y / float(max(1, h - 1))
        if r < 0.28:
            t = r / 0.28
            a = int(top_alpha * (1.0 - t) + mid_alpha * t)
        elif r > 0.56:
            t = (r - 0.56) / 0.44
            a = int(mid_alpha + t * (bot_alpha - mid_alpha))
        else:
            a = mid_alpha
        vp[0, y] = (10, 14, 22, a)
    return Image.alpha_composite(canvas, vert.resize((w, h), Image.Resampling.BILINEAR))


def _draw_symmetrical_matchup(
    canvas: Image.Image,
    badge_a: Image.Image | None,
    badge_b: Image.Image | None,
    team_a: str,
    team_b: str,
    center_x: int,
    center_y: int,
    crest_size: int,
    accent_rgb: tuple[int, int, int],
    vs_style: Literal["pill", "circle", "text"] = "circle",
    spacing: int = 230,
    max_text_w: int = 860,
    text_start_size: int = 50,
) -> tuple[Image.Image, bool]:
    """Symétrie stricte : soit LES 2 vrais blasons, soit 2 noms de MÊME taille de police."""
    has_both_badges = badge_a is not None and badge_b is not None
    if has_both_badges:
        canvas = _paste_image_centered(canvas, badge_a, center_x=center_x - spacing, center_y=center_y, max_size=crest_size)
        canvas = _paste_image_centered(canvas, badge_b, center_x=center_x + spacing, center_y=center_y, max_size=crest_size)
        canvas = _draw_vs_emblem(canvas, center_x, center_y, style=vs_style, accent_rgb=accent_rgb, radius=30)
        return canvas, True

    ta = _short_team_name(team_a, 22)
    tb = _short_team_name(team_b, 22) if team_b else ""
    shared_font = _paired_display_font(ImageDraw.Draw(canvas), ta, tb, max_width=max_text_w, start_size=text_start_size, min_size=24)
    if tb:
        canvas = _draw_shadow_text(canvas, (center_x, center_y - 54), ta, shared_font, anchor="mm", shadow_offset=(2, 4))
        canvas = _draw_vs_emblem(canvas, center_x, center_y + 2, style=vs_style, accent_rgb=accent_rgb, radius=24)
        canvas = _draw_shadow_text(canvas, (center_x, center_y + 58), tb, shared_font, anchor="mm", shadow_offset=(2, 4))
    else:
        canvas = _draw_shadow_text(canvas, (center_x, center_y), ta, shared_font, anchor="mm", shadow_offset=(2, 4))
    return canvas, False


def _render_diagonal_clash(ctx: dict[str, Any]) -> Image.Image:
    """Layout 1 — 1080×1080 Carré : grande diagonale marque blanche + pastilles symétriques."""
    w, h = ctx["size"]
    pal = ctx["palette"]
    primary, secondary, highlight = pal["primary"], pal["secondary"], pal["highlight"]

    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=120, mid_alpha=60, bot_alpha=185)
    canvas = _composite_shapes(
        canvas,
        lambda d: d.polygon([(165, 0), (w, 0), (w - 180, h), (0, h)], fill=(*primary, 212)),
    )
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon([(156, 0), (165, 0), (0, h), (-9, h)], fill=(*highlight, 220)),
            d.polygon([(w - 180, h), (w - 172, h), (w + 8, 0), (0 + w, 0)], fill=(255, 255, 255, 190)),
        ),
    )

    canvas = _draw_platform_brand_mark(canvas, ctx["brand_meta"], ctx["platform_label"], x=36, y=28, accent_rgb=highlight, variant="light")
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"])

    canvas, y_after = _draw_league_header(canvas, ctx["league_badge"], ctx["competition"], center_x=w // 2, top_y=84, badge_size=72)
    canvas = _draw_matchday_title(canvas, ctx["is_live"], ctx["live_score"], ctx["is_en"], center_x=w // 2, center_y=y_after + 60, start_size=94)

    if ctx["kickoff_label"]:
        kf = _load_font(21, style="bold")
        tb = ImageDraw.Draw(canvas).textbbox((0, 0), ctx["kickoff_label"], font=kf)
        kw = (tb[2] - tb[0]) + 42
        ky = y_after + 132
        canvas = _composite_shapes(
            canvas,
            lambda d: d.rounded_rectangle([w // 2 - kw // 2, ky - 20, w // 2 + kw // 2, ky + 20], radius=20, fill=(*secondary, 232), outline=(255, 255, 255, 90), width=1),
        )
        ImageDraw.Draw(canvas).text((w // 2, ky), ctx["kickoff_label"], font=kf, fill=(255, 255, 255, 255), anchor="mm")

    canvas, showed_both = _draw_symmetrical_matchup(
        canvas, ctx["badge_a"], ctx["badge_b"], ctx["team_a"], ctx["team_b"],
        center_x=w // 2, center_y=516, crest_size=164,
        accent_rgb=secondary, vs_style="circle", spacing=235, max_text_w=820, text_start_size=52,
    )

    if showed_both:
        pill_y0, pill_y1 = 618, 672
        ta = _short_team_name(ctx["team_a"], 18)
        tb = _short_team_name(ctx["team_b"], 18)
        shared_f = _paired_display_font(ImageDraw.Draw(canvas), ta, tb, max_width=380, start_size=28, min_size=18)
        canvas = _composite_shapes(
            canvas,
            lambda d: (
                d.rounded_rectangle([62, pill_y0, 502, pill_y1], radius=27, fill=(255, 255, 255, 250)),
                d.rounded_rectangle([578, pill_y0, w - 62, pill_y1], radius=27, fill=(*secondary, 244), outline=(255, 255, 255, 160), width=1),
            ),
        )
        ImageDraw.Draw(canvas).text((282, (pill_y0 + pill_y1) // 2), ta, font=shared_f, fill=(15, 23, 42, 255), anchor="mm")
        ImageDraw.Draw(canvas).text((798, (pill_y0 + pill_y1) // 2), tb, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")

    canvas = _draw_odds_centered(canvas, ctx["odds_map"], center_x=w // 2, y=700, accent_rgb=secondary, is_en=ctx["is_en"], card_w=132, card_h=76)
    canvas = _draw_marketing_cta_block(
        canvas, center_x=w // 2, headline_y=818, cta_y=930,
        headline=ctx["headline"], subline=ctx["subline"], cta=ctx["cta"],
        max_width=860, cta_fill=pal["cta_fill"], cta_text=pal["cta_text"],
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"], bar_h=66)


def _render_stadium_hero(ctx: dict[str, Any]) -> Image.Image:
    """Layout 2 — 1280×720 Paysage 16:9 : broadcast 2 colonnes + verre fumé élégant."""
    w, h = ctx["size"]
    pal = ctx["palette"]
    primary, highlight = pal["primary"], pal["highlight"]

    base = ctx["base_bg"].convert("RGBA")
    horiz = Image.new("RGBA", (w, 1))
    hp = horiz.load()
    for x in range(w):
        ratio = x / float(max(1, w - 1))
        a = int(172 - 78 * math.sin(ratio * math.pi * 0.5))
        hp[x, 0] = (10, 14, 22, max(62, a))
    canvas = Image.alpha_composite(base, horiz.resize((w, h), Image.Resampling.BILINEAR))
    canvas = _apply_soft_vignette(canvas, top_alpha=115, mid_alpha=24, bot_alpha=165)

    canvas = _draw_platform_brand_mark(canvas, ctx["brand_meta"], ctx["platform_label"], x=42, y=28, accent_rgb=primary, variant="light")
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"], top_y=28)

    left_cx = 360
    comp_txt = (ctx["competition"] or "SPORT").upper()[:30]
    comp_f = _load_font(16, style="bold")
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), comp_txt, font=comp_f)
    pw = (tb[2] - tb[0]) + 40
    canvas = _composite_shapes(
        canvas, lambda d: d.rounded_rectangle([left_cx - pw // 2, 114, left_cx + pw // 2, 148], radius=17, fill=(*primary, 245))
    )
    ImageDraw.Draw(canvas).text((left_cx, 131), comp_txt, font=comp_f, fill=(255, 255, 255, 255), anchor="mm")

    if ctx["league_badge"] is not None:
        canvas = _paste_image_centered(canvas, ctx["league_badge"], center_x=left_cx, center_y=200, max_size=68, shadow_alpha=110)

    match_cy = 368 if ctx["league_badge"] is not None else 334
    canvas, showed_both = _draw_symmetrical_matchup(
        canvas, ctx["badge_a"], ctx["badge_b"], ctx["team_a"], ctx["team_b"],
        center_x=left_cx, center_y=match_cy, crest_size=142,
        accent_rgb=primary, vs_style="circle", spacing=170, max_text_w=520, text_start_size=42,
    )
    if showed_both:
        na = _short_team_name(ctx["team_a"], 16)
        nb = _short_team_name(ctx["team_b"], 16)
        shared_f = _paired_display_font(ImageDraw.Draw(canvas), na, nb, max_width=240, start_size=26, min_size=18)
        canvas = _draw_shadow_text(canvas, (left_cx - 170, match_cy + 98), na, shared_f, anchor="mm")
        canvas = _draw_shadow_text(canvas, (left_cx + 170, match_cy + 98), nb, shared_f, anchor="mm")

    if ctx["kickoff_label"]:
        canvas = _draw_shadow_text(canvas, (left_cx, 560), ctx["kickoff_label"], _load_font(26, style="display"), fill=(*highlight, 255), shadow_offset=(1, 2), anchor="mm")

    # Carte droite verre fumé.
    card_x0, card_y0, card_x1, card_y1 = 720, 118, 1236, 616
    card_cx = (card_x0 + card_x1) // 2
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([card_x0, card_y0, card_x1, card_y1], radius=24, fill=(13, 17, 26, 218), outline=(255, 255, 255, 62), width=1),
    )
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([card_x0 + 44, card_y0, card_x1 - 44, card_y0 + 5], radius=3, fill=(*highlight, 255)),
    )

    kicker = ("LIVE NOW" if ctx["is_live"] else "MATCH DAY") if ctx["is_en"] else ("EN DIRECT" if ctx["is_live"] else "JOUR DE MATCH")
    ImageDraw.Draw(canvas).text((card_cx, card_y0 + 50), kicker, font=_load_font(21, style="display"), fill=(*highlight, 255), anchor="mm")

    canvas = _draw_odds_centered(
        canvas, ctx["odds_map"], center_x=card_cx, y=card_y0 + 110, accent_rgb=primary, is_en=ctx["is_en"], card_w=126, card_h=76, gap=14, show_caption=True
    )
    canvas = _draw_marketing_cta_block(
        canvas, center_x=card_cx, headline_y=card_y0 + 258, cta_y=card_y0 + 414,
        headline=ctx["headline"], subline=ctx["subline"], cta=ctx["cta"],
        max_width=(card_x1 - card_x0) - 68, cta_fill=pal["cta_fill"], cta_text=pal["cta_text"],
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"], bar_h=60)


def _render_vertical_split(ctx: dict[str, Any]) -> Image.Image:
    """Layout 3 — 1200×750 Éditorial 16:10 : panneau gauche BLANC LUMINEUX + photo propre."""
    w, h = ctx["size"]
    pal = ctx["palette"]
    primary = pal["primary"]
    split_x = 576

    canvas = ctx["base_bg"].convert("RGBA")
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rectangle([0, 0, split_x, h], fill=(248, 250, 252, 255)),
            d.rectangle([split_x, 0, split_x + 6, h], fill=(*primary, 255)),
        ),
    )

    canvas = _draw_platform_brand_mark(canvas, ctx["brand_meta"], ctx["platform_label"], x=40, y=28, accent_rgb=primary, variant="dark")
    if ctx["is_live"] or ctx["is_vip"]:
        canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"], x_right=w - 28, top_y=28)

    col_cx = split_x // 2
    y_top = 104
    if ctx["league_badge"] is not None:
        canvas = _paste_image_centered(canvas, ctx["league_badge"], center_x=col_cx, center_y=y_top + 26, max_size=54, shadow_alpha=40)
        y_top += 68
    comp_txt = (ctx["competition"] or "SPORT").upper()[:30]
    ImageDraw.Draw(canvas).text((col_cx, y_top), comp_txt, font=_load_font(15, style="bold"), fill=(*primary, 255), anchor="mm")

    match_y = y_top + 48
    ta = _short_team_name(ctx["team_a"], 20)
    tb = _short_team_name(ctx["team_b"], 20) if ctx["team_b"] else ""
    draw = ImageDraw.Draw(canvas)
    shared_f = _paired_display_font(draw, ta, tb, max_width=split_x - 84, start_size=40, min_size=22)
    draw.text((col_cx, match_y), ta, font=shared_f, fill=(15, 23, 42, 255), anchor="mm")
    if tb:
        draw.text((col_cx, match_y + 38), "VS", font=_load_font(16, style="bold"), fill=(*primary, 255), anchor="mm")
        draw.text((col_cx, match_y + 74), tb, font=shared_f, fill=(15, 23, 42, 255), anchor="mm")
        next_y = match_y + 114
    else:
        next_y = match_y + 46

    canvas = _composite_shapes(canvas, lambda d: d.rounded_rectangle([col_cx - 42, next_y, col_cx + 42, next_y + 4], radius=2, fill=(*primary, 255)))
    if ctx["kickoff_label"]:
        ImageDraw.Draw(canvas).text((col_cx, next_y + 26), ctx["kickoff_label"], font=_load_font(16, style="bold"), fill=(71, 85, 105, 255), anchor="mm")

    odds_y = min(454, next_y + 82)
    canvas = _draw_odds_centered(
        canvas, ctx["odds_map"], center_x=col_cx, y=odds_y, accent_rgb=primary, is_en=ctx["is_en"], card_w=122, card_h=70, gap=14, show_caption=True, light_surface=True
    )
    canvas = _draw_marketing_cta_block(
        canvas, center_x=col_cx, headline_y=odds_y + 110, cta_y=646,
        headline=ctx["headline"], subline=ctx["subline"], cta=ctx["cta"],
        max_width=split_x - 76, cta_fill=primary, cta_text=(255, 255, 255), light_surface=True,
    )

    if ctx["badge_a"] is not None and ctx["badge_b"] is not None:
        photo_cx = split_x + (w - split_x) // 2
        badge_strip_y = h - 146
        canvas = _paste_image_centered(canvas, ctx["badge_a"], center_x=photo_cx - 108, center_y=badge_strip_y, max_size=110)
        canvas = _paste_image_centered(canvas, ctx["badge_b"], center_x=photo_cx + 108, center_y=badge_strip_y, max_size=110)

    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"], bar_h=56, light_surface=True)


def _render_banner_crest(ctx: dict[str, Any]) -> Image.Image:
    """Layout 4 — 1080×1350 Portrait 4:5 : fanion de ligue + grand tableau de score."""
    w, h = ctx["size"]
    pal = ctx["palette"]
    primary, secondary, highlight = pal["primary"], pal["secondary"], pal["highlight"]

    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=100, mid_alpha=36, bot_alpha=215)

    pennant = [(264, 0), (w - 264, 0), (w - 264, 388), (w // 2, 496), (264, 388)]
    pennant_inner = [(278, 0), (w - 278, 0), (w - 278, 376), (w // 2, 476), (278, 376)]
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon([(x, y + 8) for x, y in pennant], fill=(0, 0, 0, 120)),
            d.polygon(pennant, fill=(*secondary, 248)),
            d.polygon(pennant_inner, outline=(*highlight, 185), width=2),
        ),
    )

    canvas = _draw_platform_brand_mark(canvas, ctx["brand_meta"], ctx["platform_label"], x=36, y=28, accent_rgb=primary, variant="light")
    canvas = _draw_live_pill(canvas, ctx["is_live"], ctx["live_score"], ctx["is_vip"], ctx["is_en"])

    canvas, y_lg = _draw_league_header(canvas, ctx["league_badge"], ctx["competition"], center_x=w // 2, top_y=84, badge_size=84)
    canvas = _draw_matchday_title(canvas, ctx["is_live"], ctx["live_score"], ctx["is_en"], center_x=w // 2, center_y=y_lg + 60, max_width=490, start_size=72)
    if ctx["kickoff_label"]:
        canvas = _draw_shadow_text(canvas, (w // 2, 378), ctx["kickoff_label"], _load_font(28, style="display"), fill=(*highlight, 255), anchor="mm")

    canvas, showed_both = _draw_symmetrical_matchup(
        canvas, ctx["badge_a"], ctx["badge_b"], ctx["team_a"], ctx["team_b"],
        center_x=w // 2, center_y=648, crest_size=182,
        accent_rgb=primary, vs_style="text", spacing=255, max_text_w=880, text_start_size=56,
    )

    board_y0, board_y1 = 796, 1020
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([72, board_y0, w - 72, board_y1], radius=24, fill=(*secondary, 226), outline=(255, 255, 255, 72), width=1),
    )
    if showed_both:
        ta = _short_team_name(ctx["team_a"], 17)
        tb = _short_team_name(ctx["team_b"], 17)
        draw = ImageDraw.Draw(canvas)
        shared_f = _paired_display_font(draw, ta, tb, max_width=340, start_size=32, min_size=19)
        draw.text((280, board_y0 + 52), ta, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")
        draw.text((w // 2, board_y0 + 52), "—", font=_load_font(26, style="display"), fill=(*highlight, 255), anchor="mm")
        draw.text((w - 280, board_y0 + 52), tb, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")
        odds_y = board_y0 + 114
    else:
        odds_y = board_y0 + 84

    canvas = _draw_odds_centered(
        canvas, ctx["odds_map"], center_x=w // 2, y=odds_y, accent_rgb=primary, is_en=ctx["is_en"], card_w=146, card_h=80, gap=18, show_caption=not showed_both
    )
    canvas = _draw_marketing_cta_block(
        canvas, center_x=w // 2, headline_y=1086, cta_y=1212,
        headline=ctx["headline"], subline=ctx["subline"], cta=ctx["cta"],
        max_width=880, cta_fill=pal["cta_fill"], cta_text=pal["cta_text"],
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"], bar_h=70)


def _render_gameweek_slate(ctx: dict[str, Any]) -> Image.Image:
    """Layout 5 — 1080×1350 Portrait 4:5 : 3 cartes magazine symétriques verre fumé."""
    w, h = ctx["size"]
    pal = ctx["palette"]
    primary, secondary, highlight = pal["primary"], pal["secondary"], pal["highlight"]

    canvas = _apply_soft_vignette(ctx["base_bg"].convert("RGBA"), top_alpha=145, mid_alpha=110, bot_alpha=215)
    canvas = _draw_platform_brand_mark(canvas, ctx["brand_meta"], ctx["platform_label"], x=36, y=28, accent_rgb=primary, variant="light")

    title_txt = "TOP FIXTURES" if ctx["is_en"] else "AFFICHE DE LA JOURNÉE"
    canvas = _draw_shadow_text(canvas, (w // 2, 118), title_txt, _fit_display_font(ImageDraw.Draw(canvas), title_txt, 880, 56, 32), fill=(255, 255, 255, 255), shadow_offset=(2, 4), anchor="mm")
    comp_sub = (ctx["competition"] or "MULTI-MATCH").upper()[:38]
    canvas = _composite_shapes(
        canvas, lambda d: d.rounded_rectangle([w // 2 - 220, 162, w // 2 + 220, 200], radius=19, fill=(*primary, 240))
    )
    ImageDraw.Draw(canvas).text((w // 2, 181), comp_sub, font=_load_font(17, style="bold"), fill=(255, 255, 255, 255), anchor="mm")

    if ctx["league_badge"] is not None:
        canvas = _paste_image_centered(canvas, ctx["league_badge"], center_x=w // 2, center_y=256, max_size=70)
        first_y = 320
    else:
        first_y = 258

    slate_matches = ctx["slate_matches"][:3]
    card_h = 200
    card_gap = 28
    for idx, entry in enumerate(slate_matches):
        cy0 = first_y + idx * (card_h + card_gap)
        cy1 = cy0 + card_h
        ta = _short_team_name(entry["team_a"], 17)
        tb = _short_team_name(entry["team_b"], 17)
        ba = entry.get("badge_a")
        bb = entry.get("badge_b")
        odds = entry.get("odds") or {}
        row_both_badges = ba is not None and bb is not None

        canvas = _composite_shapes(
            canvas,
            lambda d, y0=cy0, y1=cy1: (
                d.rounded_rectangle([62, y0 + 4, w - 62, y1 + 4], radius=22, fill=(0, 0, 0, 88)),
                d.rounded_rectangle([60, y0, w - 60, y1], radius=22, fill=(*secondary, 226), outline=(255, 255, 255, 62), width=1),
                d.rounded_rectangle([60, y0 + 26, 70, y1 - 26], radius=5, fill=(*highlight, 255)),
            ),
        )

        match_row_y = cy0 + 68
        draw = ImageDraw.Draw(canvas)
        if row_both_badges:
            shared_f = _paired_display_font(draw, ta, tb, max_width=270, start_size=28, min_size=18)
            canvas = _paste_image_centered(canvas, ba, center_x=144, center_y=match_row_y, max_size=70)
            draw = ImageDraw.Draw(canvas)
            draw.text((342, match_row_y), ta, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")
            canvas = _draw_vs_emblem(canvas, w // 2, match_row_y, style="circle", accent_rgb=primary, radius=24)
            canvas = _paste_image_centered(canvas, bb, center_x=w - 144, center_y=match_row_y, max_size=70)
            ImageDraw.Draw(canvas).text((w - 342, match_row_y), tb, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")
        else:
            # Symétrie stricte : aucun blason orphelin, même taille de police des 2 côtés.
            shared_f = _paired_display_font(draw, ta, tb, max_width=380, start_size=30, min_size=19)
            draw.text((294, match_row_y), ta, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")
            canvas = _draw_vs_emblem(canvas, w // 2, match_row_y, style="circle", accent_rgb=primary, radius=24)
            ImageDraw.Draw(canvas).text((w - 294, match_row_y), tb, font=shared_f, fill=(255, 255, 255, 255), anchor="mm")

        canvas = _draw_odds_centered(canvas, odds, center_x=w // 2, y=cy0 + 122, accent_rgb=primary, is_en=ctx["is_en"], card_w=122, card_h=56, gap=14)

    canvas = _draw_marketing_cta_block(
        canvas, center_x=w // 2, headline_y=1066, cta_y=1208,
        headline=ctx["headline"], subline=ctx["subline"], cta=ctx["cta"],
        max_width=880, cta_fill=pal["cta_fill"], cta_text=pal["cta_text"],
    )
    return _draw_footer_bar(canvas, ctx["payments"], ctx["platform_label"], ctx["is_en"], bar_h=70)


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
    palette_override: str | None = None,
) -> Path:
    """Crée une affiche publicitaire B2C marque blanche pro (plateforme de paris mise en avant)."""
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

    theme_name, _bs, _be, _ac = _detect_visual_theme(
        competition=competition, target_segment=brief.target_segment, brand_rgb=brand_rgb
    )
    layout = _choose_layout(
        theme_name=theme_name, is_live=is_live, multi_match_count=len(raw_list), layout_override=layout_override
    )
    _, palette = _resolve_palette(brand_rgb=brand_rgb, theme_name=theme_name, palette_override=palette_override)
    size = LAYOUT_DIMENSIONS[layout]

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
            target_size=size,
        )
        league_badge = fetch_league_badge(competition, settings=cfg, cache_dir=league_cache_dir)
        if team_a:
            badge_a = fetch_team_badge(team_a, theme_name=theme_name, settings=cfg, cache_dir=badge_cache_dir)
        if team_b:
            badge_b = fetch_team_badge(team_b, theme_name=theme_name, settings=cfg, cache_dir=badge_cache_dir)

    if layout in ("gameweek_slate", "agency_gameweek_slate") or (
        layout_override and "gameweek" in str(layout_override).lower()
    ):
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

    base_bg = photo_bg if photo_bg is not None else _draw_vibrant_studio_backdrop(
        palette["bg_start"], palette["bg_end"], palette["highlight"], size=size
    )
    headline, subline, cta = _resolve_b2c_poster_copy(
        brief=brief,
        theme_name=theme_name,
        competition=competition,
        fixture_title=fixture_title,
        promo_note=promo_note,
        is_live=is_live,
        is_en=is_en,
    )
    clean_promo = (promo_note or "").strip()
    if clean_promo and not _contains_forbidden_crm_jargon(clean_promo):
        headline = "SPECIAL MATCHDAY OFFER" if is_en else "OFFRE SPÉCIALE DU JOUR"
        subline = clean_promo
        cta = "CLAIM OFFER" if is_en else "PROFITER DE L'OFFRE"

    raw_payments = brand_meta.get("payment_methods")
    payments = [str(p) for p in raw_payments] if isinstance(raw_payments, list) and raw_payments else list(brief.local_payment_integration[:4])
    platform_label = _resolve_platform_display_label(brand_meta, brand_name)

    # Moteur principal V3 niveau agence (HTML/CSS + Playwright/Chromium + Gemini Image).
    try:
        from app.ai.agency_poster import export_agency_poster

        return export_agency_poster(
            brief=brief,
            output_path=output_path,
            brand_meta=brand_meta,
            competition=competition,
            team_a=team_a,
            team_b=team_b,
            badge_a=badge_a,
            badge_b=badge_b,
            league_badge=league_badge,
            slate_matches=slate_matches,
            odds_map=odds_map,
            kickoff_raw=kickoff_raw,
            headline=headline,
            subline=subline,
            cta=cta,
            payments=payments,
            platform_label=platform_label,
            theme_name=theme_name,
            is_live=is_live,
            live_score=live_score,
            is_en=is_en,
            enable_ai_backdrop=enable_ai_backdrop,
            settings=cfg,
            layout_override=str(layout_override) if layout_override else None,
            fallback_photo=photo_bg,
        )
    except Exception as agency_exc:
        logger.warning("Rendu agence HTML/CSS indisponible (%s) — repli Pillow sécurisé.", agency_exc)

    ctx: dict[str, Any] = {
        "size": size,
        "palette": palette,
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
