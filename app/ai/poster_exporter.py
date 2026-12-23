"""Générateur d'affiches publicitaires B2C lumineuses (PNG 1200x675) — 3 mises en page dynamiques.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/strategy_service.py` lors de la création
  d'une campagne (`POST /api/v1/workspace/{slug}/campaigns/generate`).
- Ce qu'il produit : un vrai flyer sportif lumineux et dynamique (`.png`, 1200x675)
  inspiré des codes des grandes campagnes betting :
  - photos Unsplash lumineuses et vivantes (supporters, pelouse verte, arène éclairée),
    rehaussées (saturation/luminosité) et mises en cache sous `v2_{theme}_{id}.jpg` ;
  - zéro bordure rouge verticale statique, zéro boîte grise encadrée, zéro rectangle
    blanc autour du logo (intégration PNG transparente directe avec ombre subtile) ;
  - 3 mises en page qui alternent automatiquement (`matchday_stadium`, `diagonal_split`,
    `live_electric`) avec typographie XXL condensée et rubans inclinés ;
  - 24+ accroches publicitaires variées FR/EN + filtrage anti-jargon CRM ;
  - affichage du nom commercial de la **plateforme de paris** (jamais `play.kora.ai`)
    et pictogramme rond rouge `-18`.
"""

from __future__ import annotations

import io
import json
import logging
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
from app.ai.team_badges import fetch_team_badge
from app.core.config import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger(__name__)

POSTER_WIDTH = 1200
POSTER_HEIGHT = 675
DEFAULT_UNSPLASH_CACHE_DIR = PROJECT_ROOT / "data" / "cache" / "unsplash"
PosterLayout = Literal[
    "matchday_stadium",
    "diagonal_split",
    "diagonal_split_reverse",
    "center_hero",
    "live_electric",
]
_ALL_LAYOUTS: tuple[PosterLayout, ...] = (
    "matchday_stadium",
    "diagonal_split",
    "diagonal_split_reverse",
    "center_hero",
    "live_electric",
)
_RECENT_IDS_FILE = "_recent_ids.json"
_MAX_RECENT_IDS = 30
_MAX_CACHED_IMAGES = 150
_LAST_LAYOUT_USED: str | None = None

# Requêtes courtes et sans ambiguïté (2-3 mots, ZÉRO mot "college" pour éviter les remises de diplômes).
_UNSPLASH_QUERY_POOLS: dict[str, list[str]] = {
    "combat": [
        "boxing match",
        "boxing ring",
        "mma fighting",
        "boxer ring",
        "kickboxing ring",
    ],
    "american_football": [
        "american football",
        "nfl stadium",
        "american football player",
        "american football field",
    ],
    "football": [
        "soccer match",
        "football stadium",
        "soccer stadium",
        "soccer players",
        "football fans stadium",
    ],
    "basketball": [
        "basketball game",
        "basketball court",
        "basketball arena",
        "basketball player",
    ],
    "hockey": [
        "ice hockey",
        "ice hockey game",
        "hockey rink",
        "ice hockey player",
    ],
    "rugby": [
        "rugby match",
        "rugby stadium",
        "rugby players",
        "rugby field",
    ],
    "handball": [
        "handball match",
        "handball court",
        "handball player",
        "indoor sports arena",
    ],
    "cricket": [
        "cricket match",
        "cricket stadium",
        "cricket pitch",
        "cricket player",
    ],
    "tennis": [
        "tennis match",
        "tennis court",
        "tennis stadium",
        "tennis player",
    ],
    "baseball": [
        "baseball game",
        "baseball stadium",
        "baseball field",
        "baseball player",
    ],
    "casino": [
        "casino roulette",
        "poker chips",
        "casino neon",
        "casino table",
    ],
    "vip": [
        "sports stadium lights",
        "championship stadium",
        "packed sports stadium",
    ],
}

_BANNED_PHOTO_TERMS = (
    "graduation",
    "commencement",
    "folding chair",
    "chair",
    "chairs",
    "wedding",
    "ceremony",
    "concert",
    "music",
    "dog",
    "cat",
    "food",
    "coffee",
    "laptop",
    "office",
    "kitchen",
    "flower",
    "cartoon",
    "illustration",
    "drawing",
    "toy",
    "empty seats",
    "parking",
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
    "dormant",
    "à risque",
    "a risque",
    "at risk",
    "at-risk",
    "churn",
    "relancer",
    "réactiver",
    "reactiver",
    "reactivate",
    "segment",
    "tous les profils",
    "all profiles",
    "critique",
    "modéré",
    "modere",
    "jeu responsable",
    "responsible gaming",
    "offre de la campagne",
    "campaign offer",
    "match phare",
    "featured match",
    "cahier des charges",
)

_FR_MONTHS = {
    1: "JANV.", 2: "FÉV.", 3: "MARS", 4: "AVR.", 5: "MAI", 6: "JUIN",
    7: "JUIL.", 8: "AOÛT", 9: "SEPT.", 10: "OCT.", 11: "NOV.", 12: "DÉC.",
}

_EN_MONTHS = {
    1: "JAN", 2: "FEB", 3: "MAR", 4: "APR", 5: "MAY", 6: "JUN",
    7: "JUL", 8: "AUG", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC",
}

# Bibliothèque riche et variée d'accroches B2C (FR / EN) — zéro jargon CRM.
_B2C_VARIANTS_FR: dict[str, list[tuple[str, str, str]]] = {
    "live": [
        ("LE MATCH S'EMBALLE !", "Suivez {comp} en direct et saisissez les meilleures cotes.", "PARIER EN DIRECT"),
        ("TOUT SE JOUE MAINTENANT !", "Chaque action peut faire basculer {comp} en un instant.", "MISER EN LIVE"),
        ("L'ADRÉNALINE EST À SON COMBLE !", "Les cotes évoluent en direct — choisissez votre camp.", "JOUER EN DIRECT"),
        ("CAPTEZ LE MOMENT DÉCISIF !", "Faites votre pari en direct avant le prochain tournant.", "PARIER MAINTENANT"),
    ],
    "football": [
        ("SOIRÉE DE GRAND FOOTBALL !", "Toute la ferveur de {comp} est au rendez-vous.", "PARIER MAINTENANT"),
        ("FAITES VIBRER LE STADE !", "Pronostiquez sur ce choc {comp} avant le coup d'envoi.", "JOUER MAINTENANT"),
        ("L'HEURE DU GRAND CHOC !", "Faites confiance à votre instinct sur les cotes officielles.", "TENTER MA CHANCE"),
        ("PRENEZ PLACE SUR LE TERRAIN !", "Un duel palpitant en {comp} vous attend.", "ENTRER DANS LE JEU"),
    ],
    "american_football": [
        ("UN DUEL SOUS HAUTE TENSION !", "Choisissez votre équipe favorite pour ce choc {comp}.", "PARIER MAINTENANT"),
        ("CHAQUE YARD COMPTE CE SOIR !", "Les cotes {comp} sont ouvertes avant le coup d'envoi.", "JOUER MAINTENANT"),
        ("PRÊT POUR LE TOUCHDOWN ?", "Vivez toute l'intensité {comp} et placez votre pari.", "TENTER MA CHANCE"),
        ("PLACE AU SPECTACLE {comp} !", "Un affrontement explosif — misez sur votre vainqueur.", "CHOISIR MON CAMP"),
    ],
    "basketball": [
        ("LE PARQUET VA S'ENFLAMMER !", "Saisissez les cotes {comp} pour ce choc au sommet.", "PARIER MAINTENANT"),
        ("MONEY TIME EN PERSPECTIVE !", "Deux équipes déterminées, un seul vainqueur ce soir.", "JOUER MAINTENANT"),
        ("UN SHOOT POUR LA VICTOIRE !", "Faites votre pronostic {comp} avant l'entre-deux.", "TENTER MA CHANCE"),
    ],
    "tennis": [
        ("BALLE DE MATCH À JOUER !", "Vivez la tension du court sur {comp} avec les cotes officielles.", "PARIER MAINTENANT"),
        ("QUI VA PRENDRE L'AVANTAGE ?", "Misez sur votre favori avant le premier service.", "JOUER MAINTENANT"),
    ],
    "combat": [
        ("LE GONG VA RETENTIR !", "Un combat explosif en {comp} — choisissez votre champion.", "PARIER MAINTENANT"),
        ("QUI VA RESTER DEBOUT ?", "Saisissez les meilleures cotes avant le premier round.", "JOUER MAINTENANT"),
    ],
    "hockey": [
        ("CHOC BRÛLANT SUR LA GLACE !", "Vivez toute l'intensité de {comp} et misez sur votre favori.", "PARIER MAINTENANT"),
        ("COUP D'ENVOI SUR LA PATINOIRE !", "Les cotes {comp} sont ouvertes avant le premier tiers-temps.", "JOUER MAINTENANT"),
    ],
    "rugby": [
        ("LE CHOC DES TITANS !", "Toute la puissance de {comp} s'exprime sur le terrain.", "PARIER MAINTENANT"),
        ("ESSAI DÉCISIF EN VUE !", "Placez votre pronostic sur {comp} avant le coup de sifflet.", "JOUER MAINTENANT"),
    ],
    "handball": [
        ("DUEL À 100 À L'HEURE !", "Vivez chaque tir décisif en {comp} avec les cotes officielles.", "PARIER MAINTENANT"),
        ("QUI DOMINERA LE PARQUET ?", "Misez sur votre vainqueur en {comp} dès maintenant.", "JOUER MAINTENANT"),
    ],
    "cricket": [
        ("PLACE AU GRAND MATCH !", "Suivez la tension de {comp} et choisissez votre équipe.", "PARIER MAINTENANT"),
        ("CHAQUE RUN COMPTE !", "Les cotes officielles de {comp} sont prêtes.", "JOUER MAINTENANT"),
    ],
    "casino": [
        ("FAITES MONTER L'ADRÉNALINE !", "Prenez place dès maintenant et visez le prochain grand coup.", "JOUER MAINTENANT"),
        ("LA SOIRÉE DES GRANDS GAINS !", "Entrez dans l'action et laissez tourner la chance.", "ENTRER DANS LE JEU"),
        ("TENTEZ LE COUP D'ÉCLAT !", "Des sensations fortes à chaque tour vous attendent.", "TENTER MA CHANCE"),
    ],
    "vip": [
        ("L'AFFICHE DES GRANDS JOUEURS !", "Vivez {comp} au plus haut niveau et choisissez votre camp.", "JOUER MAINTENANT"),
        ("EXCLUSIVITÉ GRAND RENDEZ-VOUS !", "Un moment d'exception sur {comp} réservé aux passionnés.", "ENTRER MAINTENANT"),
    ],
    "general": [
        ("À VOUS DE FAIRE LA DIFFÉRENCE !", "Placez votre pronostic {comp} avec les cotes officielles.", "PARIER MAINTENANT"),
        ("FAITES CONFIANCE À VOTRE INSTINCT !", "Un rendez-vous majeur en {comp} à ne pas manquer.", "JOUER MAINTENANT"),
        ("LE GRAND RENDEZ-VOUS EST LÀ !", "Choisissez votre camp dès maintenant et vibrez au match.", "TENTER MA CHANCE"),
        ("TOUT COMMENCE AVANT LE COUP D'ENVOI !", "Retrouvez les cotes du jour pour {comp}.", "ENTRER DANS LE JEU"),
    ],
}

_B2C_VARIANTS_EN: dict[str, list[tuple[str, str, str]]] = {
    "live": [
        ("EVERY SECOND CHANGES THE GAME!", "Follow {comp} live and grab the best odds right now.", "BET LIVE NOW"),
        ("THE ACTION IS HEATING UP!", "One big play can swing {comp} — pick your side live.", "PLAY LIVE"),
        ("MOMENTUM SHIFTS IN REAL TIME!", "Lock in your winning pick before the next turning point.", "BET NOW"),
    ],
    "football": [
        ("BIG MATCHDAY ENERGY!", "Feel the roar of {comp} and back your winner today.", "BET NOW"),
        ("IT'S SHOWTIME ON THE PITCH!", "Official odds are ready for this {comp} showdown.", "PLAY NOW"),
        ("TRUST YOUR FOOTBALL INSTINCT!", "Pick the team that rises to the occasion in {comp}.", "PICK WINNER"),
        ("A CLASH NOT TO BE MISSED!", "Step into the spotlight before kickoff in {comp}.", "JOIN ACTION"),
    ],
    "american_football": [
        ("GRIDIRON SHOWDOWN TONIGHT!", "Every drive counts in {comp} — back your side now.", "BET NOW"),
        ("READY FOR KICKOFF?", "Big rivalry, sharp odds — make your {comp} call today.", "PLAY NOW"),
        ("OWN THE FOURTH QUARTER!", "Pick your winner before the clock starts rolling.", "PICK WINNER"),
    ],
    "basketball": [
        ("GAME TIME ON THE COURT!", "Fast breaks and big plays await in {comp}.", "BET NOW"),
        ("BUILT FOR CLUTCH MOMENTS!", "Back your favorite team before tip-off.", "PLAY NOW"),
        ("WHO CONTROLS THE PAINT?", "Official {comp} odds are live right now.", "PICK WINNER"),
    ],
    "tennis": [
        ("MATCH POINT ENERGY!", "Back your player ahead of the opening serve in {comp}.", "BET NOW"),
        ("WHO OWNS THE COURT TODAY?", "Sharp odds ready for every set in {comp}.", "PLAY NOW"),
    ],
    "combat": [
        ("READY FOR THE MAIN EVENT?", "Two fighters enter — pick your champion before round one.", "BET NOW"),
        ("KNOCKOUT NIGHT AWAITS!", "Feel the ring tension and make your decisive call.", "PLAY NOW"),
    ],
    "hockey": [
        ("FACE-OFF ON THE ICE!", "Fast action and sharp odds await in {comp}.", "BET NOW"),
        ("WHO OWNS THE RINK TONIGHT?", "Back your team before the puck drops in {comp}.", "PLAY NOW"),
    ],
    "rugby": [
        ("POWER AND PASSION ON THE PITCH!", "Big clashes ready in {comp} — pick your winner now.", "BET NOW"),
        ("EVERY TRY CHANGES THE SCORE!", "Check the official {comp} odds before kickoff.", "PLAY NOW"),
    ],
    "handball": [
        ("FAST-PACED COURT ACTION!", "Pick your winning side before throw-off in {comp}.", "BET NOW"),
        ("GOALS AT FULL SPEED!", "Official {comp} odds are live right now.", "PLAY NOW"),
    ],
    "cricket": [
        ("TIME FOR A BIG INNINGS!", "Official {comp} odds are ready — back your side today.", "BET NOW"),
        ("EVERY WICKET MATTERS!", "Make your match call ahead of the opening ball.", "PLAY NOW"),
    ],
    "casino": [
        ("FEEL THE THRILL TONIGHT!", "Step into the spotlight and make every round count.", "PLAY NOW"),
        ("CHASE YOUR BIG MOMENT!", "Bright action and non-stop excitement await you.", "JOIN ACTION"),
    ],
    "vip": [
        ("PLAY AT THE HIGHEST LEVEL!", "An exclusive {comp} spotlight made for bold players.", "ENTER NOW"),
        ("PREMIUM MATCHDAY EXPERIENCE!", "Step in and back your winning call on {comp}.", "PLAY NOW"),
    ],
    "general": [
        ("BACK YOUR INSTINCT TONIGHT!", "Big clash in {comp} — check the official odds now.", "BET NOW"),
        ("THE STAGE IS SET. ARE YOU IN?", "Every big moment starts before kickoff in {comp}.", "PLAY NOW"),
        ("TURN PREDICTION INTO VICTORY!", "Pick your winning side in {comp} today.", "PICK WINNER"),
    ],
}


def _hex_to_rgb(hex_color: str | None, fallback: tuple[int, int, int] = (177, 0, 54)) -> tuple[int, int, int]:
    """Convertit une couleur `#RRGGBB` en triplet RGB."""
    raw = str(hex_color or "").strip().lstrip("#")
    if len(raw) == 6:
        try:
            return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def _load_font(size: int, style: Literal["regular", "bold", "display"] = "regular") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Charge une police TrueType nette (Impact / Segoe UI Black pour les titres flyers XXL)."""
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
    layout_override: PosterLayout | None = None,
) -> PosterLayout:
    """Alterne dynamiquement entre 5 mises en page distinctes sans répéter la précédente."""
    global _LAST_LAYOUT_USED
    if layout_override in _ALL_LAYOUTS:
        _LAST_LAYOUT_USED = layout_override
        return layout_override

    if is_live:
        candidates: list[PosterLayout] = ["live_electric", "center_hero", "matchday_stadium"]
    elif theme_name in ("casino", "vip"):
        candidates = ["live_electric", "center_hero", "diagonal_split_reverse"]
    else:
        candidates = [
            "matchday_stadium",
            "diagonal_split",
            "diagonal_split_reverse",
            "center_hero",
        ]

    non_repeating = [c for c in candidates if c != _LAST_LAYOUT_USED] or candidates
    chosen = secrets.choice(non_repeating)
    _LAST_LAYOUT_USED = chosen
    return chosen


def _composite_shapes(canvas: Image.Image, draw_fn) -> Image.Image:
    """Dessine des formes semi-transparentes sur un calque RGBA dédié pour une fusion propre."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    draw_fn(layer_draw)
    return Image.alpha_composite(canvas, layer)


def _boost_photo_vibrancy(img: Image.Image) -> Image.Image:
    """Rend les photos lumineuses et éclatantes (fini l'effet sombre/pâle)."""
    brightened = ImageEnhance.Brightness(img).enhance(1.07)
    saturated = ImageEnhance.Color(brightened).enhance(1.24)
    return ImageEnhance.Contrast(saturated).enhance(1.08)


def _load_recent_photo_ids(cache_dir: Path) -> list[str]:
    """Lit les derniers identifiants photo utilisés pour éviter les répétitions."""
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
    """Ajoute `photo_id` dans l'historique circulaire des 30 dernières affiches."""
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        recent = [x for x in _load_recent_photo_ids(cache_dir) if x != photo_id]
        recent.append(photo_id)
        (cache_dir / _RECENT_IDS_FILE).write_text(
            json.dumps(recent[-_MAX_RECENT_IDS:], ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def _prune_unsplash_cache(cache_dir: Path, max_files: int = _MAX_CACHED_IMAGES) -> None:
    """Conserve les `max_files` photos les plus récentes pour ne pas saturer le disque."""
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
    """Filtre sémantique Unsplash : rejette les photos hors sujet (ex: chaises de remise de diplômes)."""
    combined = " ".join(
        [
            str(item.get("alt_description") or ""),
            str(item.get("description") or ""),
            str(item.get("slug") or ""),
        ]
    ).lower()
    if any(bad in combined for bad in _BANNED_PHOTO_TERMS):
        return False
    # Si aucune description n'est fournie, ne pas bloquer aveuglément.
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
    query_pool = list(
        _UNSPLASH_QUERY_POOLS.get(
            theme_name,
            [f"{competition} match".strip(), "sports stadium"],
        )
    )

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
    headers = {
        "Authorization": f"Client-ID {access_key}",
        "Accept-Version": "v1",
    }

    # Sélectionne jusqu'à 2 requêtes distinctes du pool pour maximiser les chances de pertinence.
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
                    "orientation": "landscape",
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

                relevant = [
                    it for it in results
                    if _is_photo_relevant_for_theme(it, theme_name)
                ]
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
    """Fond lumineux et saturé de secours (fini le fond noir fade) si aucune photo n'est disponible."""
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

    def _draw_sunburst(gd: ImageDraw.ImageDraw) -> None:
        for radius in range(520, 40, -28):
            alpha = int(max(2, (1.0 - radius / 540.0) * 26))
            gd.ellipse(
                [POSTER_WIDTH - 240 - radius, 120 - radius, POSTER_WIDTH - 240 + radius, 120 + radius],
                fill=(255, 255, 255, alpha),
            )
        gd.polygon([(700, 0), (880, 0), (540, POSTER_HEIGHT), (360, POSTER_HEIGHT)], fill=(*accent_rgb, 48))

    return _composite_shapes(base, _draw_sunburst)


def _contains_forbidden_crm_jargon(text: str) -> bool:
    """Détecte tout jargon CRM interne qui ne doit jamais apparaître sur une affiche client."""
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
    """Retourne (accroche, sous-titre, cta) variés et 100% orientés parieur."""
    clean_promo = (promo_note or "").strip()
    if _contains_forbidden_crm_jargon(clean_promo):
        clean_promo = ""

    pc = getattr(brief, "poster_copy", None)
    if pc is not None:
        raw_h = (pc.headline or "").strip()
        raw_s = (pc.subline or "").strip()
        raw_c = (pc.cta_label or "").strip().upper()
        if (
            raw_h
            and raw_s
            and raw_c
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
    variants = pool[bucket_key]
    headline, sub_tpl, cta = secrets.choice(variants)
    headline = headline.format(comp=comp_clean)
    subline = clean_promo or sub_tpl.format(comp=comp_clean)
    if clean_promo:
        cta = "CLAIM OFFER" if is_en else "PROFITER DE L'OFFRE"
    return headline, subline, cta


def _resolve_platform_display_label(brand_meta: dict[str, Any], fallback_name: str) -> str:
    """Retourne le nom commercial / domaine de la PLATEFORME de paris (jamais `play.kora.ai`)."""
    brand_name = str(brand_meta.get("name") or fallback_name or "").strip()
    raw_domain = str(brand_meta.get("domain") or "").strip()
    domain_low = raw_domain.lower()
    if (
        raw_domain
        and not domain_low.endswith(".local")
        and "kora.ai" not in domain_low
    ):
        return raw_domain
    return brand_name or "Sports Betting"


def _format_kickoff_label(kickoff_raw: str, is_en: bool) -> str:
    """Formate une date ISO UTC en horaire court et clair (ex: `22 DÉC. · 18:30 UTC`)."""
    raw = (kickoff_raw or "").strip()
    if not raw or raw.upper() == "TBD":
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        months = _EN_MONTHS if is_en else _FR_MONTHS
        month_txt = months.get(dt.month, f"{dt.month:02d}")
        return f"{dt.day:02d} {month_txt} · {dt.strftime('%H:%M')} UTC"
    except ValueError:
        return raw.replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC")[:18]


def _split_teams(fixture_title: str) -> tuple[str, str]:
    """Découpe `Équipe A vs Équipe B` proprement pour la mise en page géante."""
    for sep in (" vs ", " VS ", " v "):
        if sep in fixture_title:
            parts = fixture_title.split(sep, 1)
            return parts[0].strip(), parts[1].strip()
    return fixture_title.strip(), ""


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 2,
) -> list[str]:
    """Découpe proprement un texte long sur `max_lines` lignes sans déborder."""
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
    start_size: int = 68,
    min_size: int = 34,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Ajuste une police XXL condensée pour tenir proprement dans `max_width`."""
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
    shadow_offset: tuple[int, int] = (3, 4),
    anchor: str | None = None,
) -> Image.Image:
    """Dessine un texte impactant avec ombre douce floutée (parfait sur photo lumineuse)."""
    shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sx, sy = pos[0] + shadow_offset[0], pos[1] + shadow_offset[1]
    kwargs = {"anchor": anchor} if anchor else {}
    sd.text((sx, sy), text, font=font, fill=(0, 0, 0, 210), **kwargs)
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=3.2))
    out = Image.alpha_composite(canvas, shadow_layer)
    ImageDraw.Draw(out).text(pos, text, font=font, fill=fill, **kwargs)
    return out


def _strip_white_background_to_alpha(logo: Image.Image) -> Image.Image:
    """Rend transparent un fond blanc/très clair pour incruster un logo sans boîte blanche."""
    rgba = logo.convert("RGBA")
    data = list(rgba.getdata())
    new_data = []
    for r, g, b, a in data:
        if a > 10 and r > 235 and g > 235 and b > 235:
            new_data.append((r, g, b, 0))
        else:
            new_data.append((r, g, b, a))
    rgba.putdata(new_data)
    bbox = rgba.getbbox()
    return rgba.crop(bbox) if bbox else rgba


def _paste_logo_transparent(
    canvas: Image.Image,
    logo_path_str: str | None,
    x: int = 48,
    y: int = 34,
    max_w: int = 165,
    max_h: int = 48,
) -> Image.Image:
    """Incruste le logo en PNG transparent directement sur le flyer (ZÉRO boîte blanche opaque)."""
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
        # Si ce n'est pas déjà `kora_light.png`, enlève un éventuel fond blanc opaque.
        if candidate != kora_light:
            logo = _strip_white_background_to_alpha(logo)
        logo.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)

        # Ombre portée ultra subtile pour assurer la lisibilité sur ciel clair comme sur stade.
        alpha_mask = logo.split()[-1]
        shadow = Image.new("RGBA", logo.size, (0, 0, 0, 0))
        shadow.putalpha(alpha_mask)
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shadow_layer.paste((0, 0, 0, 150), (x + 2, y + 3), shadow)
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=3))
        canvas = Image.alpha_composite(canvas, shadow_layer)
        canvas.alpha_composite(logo, (x, y))
    except Exception as exc:
        logger.debug("Logo transparent ignoré (%s) : %s", candidate, exc)
    return canvas


def _draw_live_or_vip_badge(
    canvas: Image.Image,
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    is_en: bool,
    right_x: int = POSTER_WIDTH - 48,
    top_y: int = 34,
) -> Image.Image:
    """Affiche le badge UNIQUEMENT pour un match EN DIRECT ou EXCLUSIVITÉ VIP."""
    if is_live:
        score_txt = ""
        if live_score and live_score.get("home") is not None and live_score.get("away") is not None:
            score_txt = f"  {live_score['home']} - {live_score['away']}"
        badge_text = f"LIVE{score_txt}" if is_en else f"EN DIRECT{score_txt}"
        badge_fill = (220, 38, 38, 255)
        dot_color = (255, 255, 255, 255)
    elif is_vip:
        badge_text = "VIP EXCLUSIVE" if is_en else "EXCLUSIVITÉ VIP"
        badge_fill = (186, 126, 18, 255)
        dot_color = (255, 245, 200, 255)
    else:
        return canvas

    badge_font = _load_font(16, style="bold")
    measure = ImageDraw.Draw(canvas)
    tb = measure.textbbox((0, 0), badge_text, font=badge_font)
    badge_w = (tb[2] - tb[0]) + 52
    bx0 = right_x - badge_w
    by1 = top_y + 40
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rounded_rectangle([bx0, top_y, right_x, by1], radius=20, fill=badge_fill, outline=(255, 255, 255, 175), width=2),
            d.ellipse([bx0 + 16, top_y + 15, bx0 + 26, top_y + 25], fill=dot_color),
        ),
    )
    ImageDraw.Draw(canvas).text((bx0 + 36, (top_y + by1) // 2), badge_text, font=badge_font, fill=(255, 255, 255, 255), anchor="lm")
    return canvas


def _draw_odds_row(
    canvas: Image.Image,
    odds_map: dict[str, Any],
    anchor_x: int,
    y: int,
    accent_rgb: tuple[int, int, int],
    is_en: bool,
    align_right: bool = True,
    light_cards: bool = False,
) -> Image.Image:
    """Dessine des cartes de cotes nettes et contrastées (`1 / 2` ou `1 / X / 2`)."""
    has_draw_odd = isinstance(odds_map.get("X"), (int, float))
    if has_draw_odd:
        entries = [("1", odds_map.get("1")), ("X", odds_map.get("X")), ("2", odds_map.get("2"))]
        card_w = 96
    else:
        entries = [("1", odds_map.get("1")), ("2", odds_map.get("2"))]
        card_w = 114
    card_h = 84
    gap = 12
    total_w = card_w * len(entries) + gap * (len(entries) - 1)
    start_x = (anchor_x - total_w) if align_right else anchor_x

    caption_font = _load_font(13, style="bold")
    lbl_font = _load_font(14, style="bold")
    val_font = _load_font(28, style="display")

    canvas = _draw_shadow_text(
        canvas,
        (start_x, y - 24),
        "MATCH ODDS" if is_en else "COTES DU MATCH",
        caption_font,
        fill=(255, 255, 255, 245),
        shadow_offset=(1, 2),
    )

    def _draw_cards(d: ImageDraw.ImageDraw) -> None:
        for idx in range(len(entries)):
            x0 = start_x + idx * (card_w + gap)
            is_hi = idx == 0
            # Ombre légère pour détacher proprement sur photo lumineuse.
            d.rounded_rectangle([x0 + 2, y + 4, x0 + card_w + 2, y + card_h + 4], radius=12, fill=(0, 0, 0, 95))
            if is_hi:
                c_fill = (255, 255, 255, 252) if light_cards else (*accent_rgb, 255)
                c_out = (255, 255, 255, 255)
            else:
                c_fill = (16, 22, 34, 225) if light_cards else (255, 255, 255, 245)
                c_out = (255, 255, 255, 220)
            d.rounded_rectangle([x0, y, x0 + card_w, y + card_h], radius=12, fill=c_fill, outline=c_out, width=2)

    canvas = _composite_shapes(canvas, _draw_cards)
    draw = ImageDraw.Draw(canvas)
    for idx, (label, val) in enumerate(entries):
        x0 = start_x + idx * (card_w + gap)
        is_hi = idx == 0
        if is_hi:
            txt_color = accent_rgb if light_cards else (255, 255, 255)
        else:
            txt_color = (255, 255, 255) if light_cards else (16, 22, 34)
        muted_txt = (*txt_color, 200)
        solid_txt = (*txt_color, 255)
        draw.text((x0 + card_w // 2, y + 20), label, font=lbl_font, fill=muted_txt, anchor="mm")
        val_txt = f"{float(val):.2f}" if isinstance(val, (int, float)) else "—"
        draw.text((x0 + card_w // 2, y + 53), val_txt, font=val_font, fill=solid_txt, anchor="mm")
    return canvas


def _draw_cta_pill(
    canvas: Image.Image,
    right_x: int,
    center_y: int,
    label: str,
    fill_rgb: tuple[int, int, int],
    text_rgb: tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    """Dessine un bouton Call-to-Action dynamique avec flèche vectorielle nette."""
    btn_font = _load_font(19, style="display")
    measure = ImageDraw.Draw(canvas)
    clean_lbl = (label or "PARIER MAINTENANT").strip().upper()
    while len(clean_lbl) > 6:
        tb = measure.textbbox((0, 0), clean_lbl, font=btn_font)
        if (tb[2] - tb[0]) <= 240:
            break
        clean_lbl = clean_lbl[:-4].rstrip() + "…"
    tb = measure.textbbox((0, 0), clean_lbl, font=btn_font)
    btn_w = max(195, (tb[2] - tb[0]) + 66)
    btn_h = 54
    x0 = right_x - btn_w
    y0 = center_y - btn_h // 2
    x1 = right_x
    y1 = center_y + btn_h // 2

    def _paint(d: ImageDraw.ImageDraw) -> None:
        d.rounded_rectangle([x0 + 2, y0 + 4, x1 + 2, y1 + 4], radius=27, fill=(0, 0, 0, 110))
        d.rounded_rectangle([x0, y0, x1, y1], radius=27, fill=(*fill_rgb, 255))
        ax = x1 - 24
        d.line([(ax - 5, center_y - 6), (ax + 2, center_y), (ax - 5, center_y + 6)], fill=(*text_rgb, 255), width=3)

    canvas = _composite_shapes(canvas, _paint)
    ImageDraw.Draw(canvas).text((x0 + 24, center_y), clean_lbl, font=btn_font, fill=(*text_rgb, 255), anchor="lm")
    return canvas


def _draw_minus_18_badge(canvas: Image.Image, center_x: int, center_y: int, radius: int = 18) -> Image.Image:
    """Dessine le pictogramme rond rouge `-18` net et vectoriel."""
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


def _draw_footer_strip(
    canvas: Image.Image,
    payments: list[str],
    platform_label: str,
    is_en: bool,
) -> Image.Image:
    """Barre de pied de page fine et légère : paiements locaux, nom plateforme, icône `-18`."""
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rectangle([0, 616, POSTER_WIDTH, POSTER_HEIGHT], fill=(10, 14, 22, 215)),
    )
    draw = ImageDraw.Draw(canvas)
    f_font = _load_font(16, style="bold")
    payments_str = "  ·  ".join(str(p) for p in payments[:4]) if payments else ("Instant deposits" if is_en else "Dépôts instantanés")
    draw.text((48, 645), payments_str[:56], font=f_font, fill=(255, 255, 255, 235), anchor="lm")
    draw.text((POSTER_WIDTH // 2, 645), platform_label, font=f_font, fill=(255, 255, 255, 255), anchor="mm")
    return _draw_minus_18_badge(canvas, center_x=POSTER_WIDTH - 66, center_y=645, radius=18)


def _paste_team_badge(
    canvas: Image.Image,
    badge: Image.Image | None,
    center_x: int,
    center_y: int,
    max_size: int = 58,
) -> Image.Image:
    """Incruste proprement un blason d'équipe PNG transparent avec ombre douce."""
    if badge is None:
        return canvas
    try:
        scaled = badge.convert("RGBA").copy()
        scaled.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        paste_x = center_x - scaled.width // 2
        paste_y = center_y - scaled.height // 2

        alpha_mask = scaled.split()[-1]
        shadow = Image.new("RGBA", scaled.size, (0, 0, 0, 0))
        shadow.putalpha(alpha_mask)
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shadow_layer.paste((0, 0, 0, 155), (paste_x + 2, paste_y + 3), shadow)
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=3.0))
        out = Image.alpha_composite(canvas, shadow_layer)
        out.alpha_composite(scaled, (paste_x, paste_y))
        return out
    except Exception as exc:
        logger.debug("Blason équipe ignoré sur l'affiche : %s", exc)
        return canvas


def _render_matchday_stadium(
    base_bg: Image.Image,
    brand_meta: dict[str, Any],
    competition: str,
    kickoff_label: str,
    team_a: str,
    team_b: str,
    odds_map: dict[str, Any],
    b2c_headline: str,
    b2c_subline: str,
    b2c_cta: str,
    accent_rgb: tuple[int, int, int],
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    payments: list[str],
    platform_label: str,
    is_en: bool,
    badge_a: Image.Image | None = None,
    badge_b: Image.Image | None = None,
) -> Image.Image:
    """Layout 1 : Photo lumineuse plein cadre + typo géante Matchday + ruban incliné vif."""
    canvas = base_bg.convert("RGBA")

    # Voile continu très léger en haut et en bas (zéro cassure horizontale).
    vert = Image.new("RGBA", (1, POSTER_HEIGHT))
    vp = vert.load()
    for y in range(POSTER_HEIGHT):
        r = y / float(POSTER_HEIGHT - 1)
        if r < 0.28:
            t = r / 0.28
            alpha = int(118 * (1.0 - t) + 28 * t)
        elif r > 0.54:
            t = (r - 0.54) / 0.46
            alpha = int(28 + t * 170)
        else:
            alpha = 28
        vp[0, y] = (10, 16, 26, alpha)
    canvas = Image.alpha_composite(canvas, vert.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR))

    # Logo transparent discret en haut à gauche + badge Live/VIP éventuel à droite.
    canvas = _paste_logo_transparent(canvas, brand_meta.get("logo_path"), x=48, y=30, max_w=160, max_h=46)
    canvas = _draw_live_or_vip_badge(canvas, is_live, live_score, is_vip, is_en)

    # Pastille compétition + date (vive, sans jargon interne).
    comp_parts = [competition.upper()]
    if kickoff_label:
        comp_parts.append(kickoff_label)
    comp_txt = "  ·  ".join(comp_parts)[:52]
    comp_font = _load_font(15, style="bold")
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), comp_txt, font=comp_font)
    comp_w = (tb[2] - tb[0]) + 30
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([48, 108, 48 + comp_w, 142], radius=6, fill=(*accent_rgb, 245)),
    )
    ImageDraw.Draw(canvas).text((63, 125), comp_txt, font=comp_font, fill=(255, 255, 255, 255), anchor="lm")

    # Titre géant façon flyer Matchday : [Blason] ÉQUIPE A / VS / [Blason] ÉQUIPE B.
    measure = ImageDraw.Draw(canvas)
    y_cursor = 160
    text_a_x = 118 if badge_a is not None else 48
    max_a_w = 650 if badge_a is not None else 720
    font_a = _fit_display_font(measure, team_a.upper(), max_width=max_a_w, start_size=68, min_size=36)
    bb_a = measure.textbbox((0, 0), team_a.upper(), font=font_a)
    if badge_a is not None:
        canvas = _paste_team_badge(canvas, badge_a, center_x=78, center_y=y_cursor + bb_a[3] // 2 + 2, max_size=58)
    canvas = _draw_shadow_text(canvas, (text_a_x, y_cursor), team_a.upper(), font_a)
    y_cursor += bb_a[3] + 18

    if team_b:
        vs_font = _load_font(25, style="display")
        canvas = _composite_shapes(
            canvas,
            lambda d: d.rounded_rectangle([48, y_cursor, 102, y_cursor + 34], radius=6, fill=(255, 255, 255, 248)),
        )
        ImageDraw.Draw(canvas).text((75, y_cursor + 17), "VS", font=vs_font, fill=(*accent_rgb, 255), anchor="mm")
        y_cursor += 46
        text_b_x = 118 if badge_b is not None else 48
        max_b_w = 650 if badge_b is not None else 720
        font_b = _fit_display_font(measure, team_b.upper(), max_width=max_b_w, start_size=68, min_size=36)
        bb_b = measure.textbbox((0, 0), team_b.upper(), font=font_b)
        if badge_b is not None:
            canvas = _paste_team_badge(canvas, badge_b, center_x=78, center_y=y_cursor + bb_b[3] // 2 + 2, max_size=58)
        canvas = _draw_shadow_text(canvas, (text_b_x, y_cursor), team_b.upper(), font_b)

    # Cotes contrastées à droite.
    canvas = _draw_odds_row(canvas, odds_map, anchor_x=POSTER_WIDTH - 48, y=218, accent_rgb=accent_rgb, is_en=is_en, align_right=True)

    # Ruban oblique dynamique vif (ZÉRO boîte grise encadrée !).
    ribbon_top = 456
    ribbon_bot = 590
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon(
                [(0, ribbon_top + 18), (POSTER_WIDTH, ribbon_top - 10), (POSTER_WIDTH, ribbon_bot - 10), (0, ribbon_bot + 16)],
                fill=(*accent_rgb, 244),
            ),
            # Bande lumineuse blanche fine en biais en haut du ruban.
            d.polygon(
                [(0, ribbon_top + 12), (POSTER_WIDTH, ribbon_top - 16), (POSTER_WIDTH, ribbon_top - 10), (0, ribbon_top + 18)],
                fill=(255, 255, 255, 235),
            ),
        ),
    )

    draw = ImageDraw.Draw(canvas)
    h_font = _load_font(34, style="display")
    s_font = _load_font(19, style="bold")
    max_copy_w = 810
    h_line = _wrap_text(draw, b2c_headline, h_font, max_width=max_copy_w, max_lines=1)
    s_lines = _wrap_text(draw, b2c_subline, s_font, max_width=max_copy_w, max_lines=2)
    ty = ribbon_top + (26 if len(s_lines) == 1 else 18)
    if h_line:
        draw.text((48, ty), h_line[0], font=h_font, fill=(255, 255, 255, 255))
        ty += 46
    for ln in s_lines:
        draw.text((48, ty), ln, font=s_font, fill=(255, 244, 246, 250))
        ty += 26

    # CTA blanc ultra contrasté posé directement sur le ruban coloré.
    canvas = _draw_cta_pill(canvas, right_x=POSTER_WIDTH - 48, center_y=518, label=b2c_cta, fill_rgb=(255, 255, 255), text_rgb=accent_rgb)

    return _draw_footer_strip(canvas, payments, platform_label, is_en)


def _render_diagonal_split(
    base_bg: Image.Image,
    brand_meta: dict[str, Any],
    competition: str,
    kickoff_label: str,
    team_a: str,
    team_b: str,
    odds_map: dict[str, Any],
    b2c_headline: str,
    b2c_subline: str,
    b2c_cta: str,
    accent_rgb: tuple[int, int, int],
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    payments: list[str],
    platform_label: str,
    is_en: bool,
    badge_a: Image.Image | None = None,
    badge_b: Image.Image | None = None,
) -> Image.Image:
    """Layout 2 : Coupe diagonale dynamique (photo sportive lumineuse à gauche + pan couleur vive à droite)."""
    canvas = base_bg.convert("RGBA")

    # Voile léger en haut à gauche seulement pour garder le logo et la photo ultra lumineux.
    top_shade = Image.new("RGBA", (1, 180))
    tp = top_shade.load()
    for y in range(180):
        tp[0, y] = (10, 14, 22, int(110 * (1.0 - y / 180.0)))
    canvas.alpha_composite(top_shade.resize((POSTER_WIDTH, 180), Image.Resampling.BILINEAR), (0, 0))

    # Pan droit coloré coupé en diagonale franche (calques séparés pour éviter de trouer l'alpha !).
    cut_top_x = 610
    cut_bot_x = 470
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon(
                [(cut_top_x, 0), (POSTER_WIDTH, 0), (POSTER_WIDTH, POSTER_HEIGHT), (cut_bot_x, POSTER_HEIGHT)],
                fill=(*accent_rgb, 250),
            ),
            # Trait blanc diagonal signature.
            d.polygon(
                [(cut_top_x - 10, 0), (cut_top_x + 4, 0), (cut_bot_x + 4, POSTER_HEIGHT), (cut_bot_x - 10, POSTER_HEIGHT)],
                fill=(255, 255, 255, 255),
            ),
        ),
    )
    # Reflet géométrique blanc ultra discret composité SUR le pan coloré.
    canvas = _composite_shapes(
        canvas,
        lambda d: d.polygon(
            [(850, 0), (1055, 0), (775, POSTER_HEIGHT), (570, POSTER_HEIGHT)],
            fill=(255, 255, 255, 18),
        ),
    )

    # Logo transparent discret posé directement sur la photo lumineuse à gauche.
    canvas = _paste_logo_transparent(canvas, brand_meta.get("logo_path"), x=44, y=30, max_w=155, max_h=44)
    canvas = _draw_live_or_vip_badge(canvas, is_live, live_score, is_vip, is_en, right_x=POSTER_WIDTH - 48, top_y=32)

    # Pastille horaire/compétition à droite.
    comp_parts = [competition.upper()]
    if kickoff_label:
        comp_parts.append(kickoff_label)
    comp_txt = " · ".join(comp_parts)[:42]
    comp_font = _load_font(15, style="bold")
    rx = 640
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), comp_txt, font=comp_font)
    comp_w = (tb[2] - tb[0]) + 28
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([rx, 86, rx + comp_w, 118], radius=6, fill=(255, 255, 255, 240)),
    )
    ImageDraw.Draw(canvas).text((rx + 14, 102), comp_txt, font=comp_font, fill=(*accent_rgb, 255), anchor="lm")

    # Matchup XXL empilé sur le pan droit (avec blasons optionnels alignés à gauche).
    measure = ImageDraw.Draw(canvas)
    y_cur = 136
    tx_a = rx + 62 if badge_a is not None else rx
    mw_a = 445 if badge_a is not None else 510
    font_a = _fit_display_font(measure, team_a.upper(), max_width=mw_a, start_size=56, min_size=32)
    bb_a = measure.textbbox((0, 0), team_a.upper(), font=font_a)
    if badge_a is not None:
        canvas = _paste_team_badge(canvas, badge_a, center_x=rx + 25, center_y=y_cur + bb_a[3] // 2 + 2, max_size=50)
    canvas = _draw_shadow_text(canvas, (tx_a, y_cur), team_a.upper(), font_a, shadow_offset=(2, 3))
    y_cur += (bb_a[3] - bb_a[1]) + 10

    if team_b:
        draw = ImageDraw.Draw(canvas)
        draw.text((rx, y_cur), "VS", font=_load_font(22, style="display"), fill=(255, 232, 235, 240))
        y_cur += 28
        tx_b = rx + 62 if badge_b is not None else rx
        mw_b = 445 if badge_b is not None else 510
        font_b = _fit_display_font(measure, team_b.upper(), max_width=mw_b, start_size=56, min_size=32)
        bb_b = measure.textbbox((0, 0), team_b.upper(), font=font_b)
        if badge_b is not None:
            canvas = _paste_team_badge(canvas, badge_b, center_x=rx + 25, center_y=y_cur + bb_b[3] // 2 + 2, max_size=50)
        canvas = _draw_shadow_text(canvas, (tx_b, y_cur), team_b.upper(), font_b, shadow_offset=(2, 3))
        y_cur += (bb_b[3] - bb_b[1]) + 28
    else:
        y_cur += 26

    # Cotes contrastées blanches/noires sur le pan droit.
    odds_y = max(y_cur + 24, 304)
    canvas = _draw_odds_row(canvas, odds_map, anchor_x=rx, y=odds_y, accent_rgb=accent_rgb, is_en=is_en, align_right=False, light_cards=True)

    # Accroche B2C & bouton CTA blanc directement intégrés au pan coloré (zéro boîte grise !).
    draw = ImageDraw.Draw(canvas)
    copy_y = odds_y + 104
    h_font = _load_font(28, style="display")
    s_font = _load_font(17, style="bold")
    h_lines = _wrap_text(draw, b2c_headline, h_font, max_width=500, max_lines=1)
    if h_lines:
        draw.text((rx, copy_y), h_lines[0], font=h_font, fill=(255, 255, 255, 255))
        copy_y += 38
    for ln in _wrap_text(draw, b2c_subline, s_font, max_width=500, max_lines=2):
        draw.text((rx, copy_y), ln, font=s_font, fill=(255, 242, 244, 245))
        copy_y += 24

    canvas = _draw_cta_pill(canvas, right_x=POSTER_WIDTH - 48, center_y=568, label=b2c_cta, fill_rgb=(255, 255, 255), text_rgb=accent_rgb)

    # Bandeau bas léger : paiements côté photo + nom plateforme + -18 côté pan droit.
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rectangle([0, 616, POSTER_WIDTH, POSTER_HEIGHT], fill=(10, 14, 22, 215)),
    )
    draw = ImageDraw.Draw(canvas)
    f_font = _load_font(16, style="bold")
    payments_str = "  ·  ".join(str(p) for p in payments[:4]) if payments else ("Instant deposits" if is_en else "Dépôts instantanés")
    draw.text((44, 645), payments_str[:52], font=f_font, fill=(255, 255, 255, 240), anchor="lm")
    draw.text((POSTER_WIDTH // 2, 645), platform_label, font=f_font, fill=(255, 255, 255, 255), anchor="mm")
    return _draw_minus_18_badge(canvas, center_x=POSTER_WIDTH - 66, center_y=645, radius=18)


def _render_live_electric(
    base_bg: Image.Image,
    brand_meta: dict[str, Any],
    competition: str,
    kickoff_label: str,
    team_a: str,
    team_b: str,
    odds_map: dict[str, Any],
    b2c_headline: str,
    b2c_subline: str,
    b2c_cta: str,
    accent_rgb: tuple[int, int, int],
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    payments: list[str],
    platform_label: str,
    is_en: bool,
    badge_a: Image.Image | None = None,
    badge_b: Image.Image | None = None,
) -> Image.Image:
    """Layout 3 : Ambiance électrique (Live / Casino / VIP) avec bandeau bicolore incliné."""
    canvas = base_bg.convert("RGBA")

    # Voile diagonal lumineux teinté marque (laisse bien voir la foule et la pelouse/arène).
    sweep = Image.new("RGBA", (POSTER_WIDTH, 1))
    sp = sweep.load()
    for x in range(POSTER_WIDTH):
        ratio = x / float(POSTER_WIDTH - 1)
        alpha = int(112 * (1.0 - ratio) + 28)
        sp[x, 0] = (int(accent_rgb[0] * 0.25), int(accent_rgb[1] * 0.2), int(accent_rgb[2] * 0.25 + 16), alpha)
    canvas = Image.alpha_composite(canvas, sweep.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR))

    canvas = _paste_logo_transparent(canvas, brand_meta.get("logo_path"), x=48, y=30, max_w=160, max_h=46)
    canvas = _draw_live_or_vip_badge(canvas, is_live, live_score, is_vip, is_en)

    # Compétition / horaire.
    comp_parts = [competition.upper()]
    if kickoff_label:
        comp_parts.append(kickoff_label)
    comp_txt = "  ·  ".join(comp_parts)[:54]
    comp_font = _load_font(16, style="bold")
    canvas = _draw_shadow_text(canvas, (48, 124), comp_txt, comp_font, fill=(255, 255, 255, 245), shadow_offset=(1, 2))

    # Titre du match ultra impactant avec blasons optionnels au-dessus/à côté.
    has_live_badges = badge_a is not None or badge_b is not None
    if has_live_badges:
        bx = 78
        if badge_a is not None:
            canvas = _paste_team_badge(canvas, badge_a, center_x=bx, center_y=184, max_size=54)
            bx += 64
        if badge_a is not None and badge_b is not None:
            ImageDraw.Draw(canvas).text((bx - 6, 184), "VS", font=_load_font(18, style="display"), fill=(255, 255, 255, 235), anchor="mm")
            bx += 42
        if badge_b is not None:
            canvas = _paste_team_badge(canvas, badge_b, center_x=bx, center_y=184, max_size=54)
        title_base_y = 228
    else:
        title_base_y = 166

    measure = ImageDraw.Draw(canvas)
    full_match = f"{team_a} vs {team_b}".upper() if team_b else team_a.upper()
    if len(full_match) <= 24:
        m_font = _fit_display_font(measure, full_match, max_width=760, start_size=72 if has_live_badges else 76, min_size=42)
        canvas = _draw_shadow_text(canvas, (48, title_base_y), full_match, m_font)
    else:
        y_c = title_base_y - 6
        fa = _fit_display_font(measure, team_a.upper(), max_width=710, start_size=58 if has_live_badges else 64, min_size=34)
        canvas = _draw_shadow_text(canvas, (48, y_c), team_a.upper(), fa)
        bb = measure.textbbox((0, 0), team_a.upper(), font=fa)
        y_c += (bb[3] - bb[1]) + 10
        if team_b:
            fb = _fit_display_font(measure, team_b.upper(), max_width=710, start_size=58 if has_live_badges else 64, min_size=34)
            canvas = _draw_shadow_text(canvas, (48, y_c), f"VS {team_b.upper()}", fb)

    # Cotes contrastées à droite.
    canvas = _draw_odds_row(canvas, odds_map, anchor_x=POSTER_WIDTH - 48, y=206, accent_rgb=accent_rgb, is_en=is_en, align_right=True)

    # Bandeau bicolore incliné façon flyer #1 (bloc blanc pur + bloc rouge/accent dynamique).
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            # Fond blanc légèrement incliné à gauche.
            d.polygon([(48, 444), (826, 428), (806, 566), (32, 578)], fill=(255, 255, 255, 250)),
            # Bloc couleur vive accolé à droite pour le bouton CTA.
            d.polygon([(822, 428), (1158, 420), (1142, 558), (802, 566)], fill=(*accent_rgb, 255)),
        ),
    )

    draw = ImageDraw.Draw(canvas)
    h_font = _load_font(33, style="display")
    s_font = _load_font(19, style="bold")
    hl = _wrap_text(draw, b2c_headline, h_font, max_width=720, max_lines=1)
    sl = _wrap_text(draw, b2c_subline, s_font, max_width=710, max_lines=2)
    ty = 466 if len(sl) == 1 else 458
    if hl:
        draw.text((66, ty), hl[0], font=h_font, fill=(14, 18, 28, 255))
        ty += 46
    for ln in sl:
        draw.text((66, ty), ln, font=s_font, fill=(55, 65, 81, 255))
        ty += 26

    # CTA blanc net centré dans la moitié droite colorée.
    canvas = _draw_cta_pill(canvas, right_x=1122, center_y=493, label=b2c_cta, fill_rgb=(255, 255, 255), text_rgb=accent_rgb)

    return _draw_footer_strip(canvas, payments, platform_label, is_en)


def _render_diagonal_split_reverse(
    base_bg: Image.Image,
    brand_meta: dict[str, Any],
    competition: str,
    kickoff_label: str,
    team_a: str,
    team_b: str,
    odds_map: dict[str, Any],
    b2c_headline: str,
    b2c_subline: str,
    b2c_cta: str,
    accent_rgb: tuple[int, int, int],
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    payments: list[str],
    platform_label: str,
    is_en: bool,
    badge_a: Image.Image | None = None,
    badge_b: Image.Image | None = None,
) -> Image.Image:
    """Layout 4 : Coupe diagonale inversée (pan couleur vive à gauche + photo sportive lumineuse à droite)."""
    canvas = base_bg.convert("RGBA")

    # Voile léger en haut à droite pour détacher un éventuel badge Live/VIP.
    top_shade = Image.new("RGBA", (1, 160))
    tp = top_shade.load()
    for y in range(160):
        tp[0, y] = (10, 14, 22, int(95 * (1.0 - y / 160.0)))
    canvas.alpha_composite(top_shade.resize((POSTER_WIDTH, 160), Image.Resampling.BILINEAR), (0, 0))

    cut_top_x = 595
    cut_bot_x = 735
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.polygon(
                [(0, 0), (cut_top_x, 0), (cut_bot_x, POSTER_HEIGHT), (0, POSTER_HEIGHT)],
                fill=(*accent_rgb, 250),
            ),
            d.polygon(
                [(cut_top_x - 4, 0), (cut_top_x + 10, 0), (cut_bot_x + 10, POSTER_HEIGHT), (cut_bot_x - 4, POSTER_HEIGHT)],
                fill=(255, 255, 255, 255),
            ),
        ),
    )
    canvas = _composite_shapes(
        canvas,
        lambda d: d.polygon(
            [(140, 0), (320, 0), (500, POSTER_HEIGHT), (320, POSTER_HEIGHT)],
            fill=(255, 255, 255, 18),
        ),
    )

    # Logo transparent sur la photo à droite pour que le R rouge reste parfaitement visible.
    canvas = _paste_logo_transparent(canvas, brand_meta.get("logo_path"), x=POSTER_WIDTH - 208, y=30, max_w=160, max_h=44)
    canvas = _draw_live_or_vip_badge(canvas, is_live, live_score, is_vip, is_en, right_x=560, top_y=32)

    lx = 48
    comp_parts = [competition.upper()]
    if kickoff_label:
        comp_parts.append(kickoff_label)
    comp_txt = " · ".join(comp_parts)[:42]
    comp_font = _load_font(15, style="bold")
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), comp_txt, font=comp_font)
    comp_w = (tb[2] - tb[0]) + 28
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([lx, 96, lx + comp_w, 128], radius=6, fill=(255, 255, 255, 244)),
    )
    ImageDraw.Draw(canvas).text((lx + 14, 112), comp_txt, font=comp_font, fill=(*accent_rgb, 255), anchor="lm")

    measure = ImageDraw.Draw(canvas)
    y_cur = 148
    tx_a = lx + 62 if badge_a is not None else lx
    mw_a = 445 if badge_a is not None else 510
    font_a = _fit_display_font(measure, team_a.upper(), max_width=mw_a, start_size=56, min_size=32)
    bb_a = measure.textbbox((0, 0), team_a.upper(), font=font_a)
    if badge_a is not None:
        canvas = _paste_team_badge(canvas, badge_a, center_x=lx + 25, center_y=y_cur + bb_a[3] // 2 + 2, max_size=50)
    canvas = _draw_shadow_text(canvas, (tx_a, y_cur), team_a.upper(), font_a, shadow_offset=(2, 3))
    y_cur += bb_a[3] + 10
    if team_b:
        ImageDraw.Draw(canvas).text((lx, y_cur), "VS", font=_load_font(22, style="display"), fill=(255, 232, 235, 245))
        y_cur += 28
        tx_b = lx + 62 if badge_b is not None else lx
        mw_b = 445 if badge_b is not None else 510
        font_b = _fit_display_font(measure, team_b.upper(), max_width=mw_b, start_size=56, min_size=32)
        bb_b = measure.textbbox((0, 0), team_b.upper(), font=font_b)
        if badge_b is not None:
            canvas = _paste_team_badge(canvas, badge_b, center_x=lx + 25, center_y=y_cur + bb_b[3] // 2 + 2, max_size=50)
        canvas = _draw_shadow_text(canvas, (tx_b, y_cur), team_b.upper(), font_b, shadow_offset=(2, 3))
        y_cur += bb_b[3] + 24

    odds_y = max(y_cur + 18, 308)
    canvas = _draw_odds_row(canvas, odds_map, anchor_x=lx, y=odds_y, accent_rgb=accent_rgb, is_en=is_en, align_right=False, light_cards=True)

    draw = ImageDraw.Draw(canvas)
    copy_y = odds_y + 102
    h_font = _load_font(28, style="display")
    s_font = _load_font(17, style="bold")
    hl = _wrap_text(draw, b2c_headline, h_font, max_width=520, max_lines=1)
    if hl:
        draw.text((lx, copy_y), hl[0], font=h_font, fill=(255, 255, 255, 255))
        copy_y += 38
    for ln in _wrap_text(draw, b2c_subline, s_font, max_width=510, max_lines=2):
        draw.text((lx, copy_y), ln, font=s_font, fill=(255, 242, 244, 245))
        copy_y += 24

    canvas = _draw_cta_pill(canvas, right_x=310, center_y=568, label=b2c_cta, fill_rgb=(255, 255, 255), text_rgb=accent_rgb)
    return _draw_footer_strip(canvas, payments, platform_label, is_en)


def _render_center_hero(
    base_bg: Image.Image,
    brand_meta: dict[str, Any],
    competition: str,
    kickoff_label: str,
    team_a: str,
    team_b: str,
    odds_map: dict[str, Any],
    b2c_headline: str,
    b2c_subline: str,
    b2c_cta: str,
    accent_rgb: tuple[int, int, int],
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_vip: bool,
    payments: list[str],
    platform_label: str,
    is_en: bool,
    badge_a: Image.Image | None = None,
    badge_b: Image.Image | None = None,
) -> Image.Image:
    """Layout 5 : Affiche centrée style finale TV (photo plein cadre, grand VS central, cotes & CTA centrés)."""
    canvas = base_bg.convert("RGBA")

    # Vignette douce continue (zéro ligne horizontale visible).
    vert = Image.new("RGBA", (1, POSTER_HEIGHT))
    vp = vert.load()
    for y in range(POSTER_HEIGHT):
        r = y / float(POSTER_HEIGHT - 1)
        if r < 0.28:
            t = r / 0.28
            alpha = int(125 * (1.0 - t) + 60 * t)
        elif r > 0.55:
            t = (r - 0.55) / 0.45
            alpha = int(60 + t * 145)
        else:
            alpha = 60
        vp[0, y] = (10, 14, 24, alpha)
    canvas = Image.alpha_composite(canvas, vert.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR))

    canvas = _paste_logo_transparent(canvas, brand_meta.get("logo_path"), x=48, y=30, max_w=155, max_h=44)
    canvas = _draw_live_or_vip_badge(canvas, is_live, live_score, is_vip, is_en)

    # Pastille compétition centrée en haut.
    comp_parts = [competition.upper()]
    if kickoff_label:
        comp_parts.append(kickoff_label)
    comp_txt = "   ·   ".join(comp_parts)[:56]
    comp_font = _load_font(16, style="bold")
    tb = ImageDraw.Draw(canvas).textbbox((0, 0), comp_txt, font=comp_font)
    cw = (tb[2] - tb[0]) + 38
    cx0 = (POSTER_WIDTH - cw) // 2
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle([cx0, 96, cx0 + cw, 132], radius=18, fill=(*accent_rgb, 248), outline=(255, 255, 255, 175), width=2),
    )
    ImageDraw.Draw(canvas).text((POSTER_WIDTH // 2, 114), comp_txt, font=comp_font, fill=(255, 255, 255, 255), anchor="mm")

    # Duel de blasons centré [Badge A]  VS  [Badge B] au-dessus du titre si disponibles.
    has_hero_badges = badge_a is not None or badge_b is not None
    if has_hero_badges:
        mid_x = POSTER_WIDTH // 2
        badge_y = 186
        if badge_a is not None and badge_b is not None:
            canvas = _paste_team_badge(canvas, badge_a, center_x=mid_x - 86, center_y=badge_y, max_size=74)
            canvas = _composite_shapes(
                canvas,
                lambda d: d.ellipse([mid_x - 24, badge_y - 24, mid_x + 24, badge_y + 24], fill=(255, 255, 255, 248)),
            )
            ImageDraw.Draw(canvas).text((mid_x, badge_y), "VS", font=_load_font(20, style="display"), fill=(*accent_rgb, 255), anchor="mm")
            canvas = _paste_team_badge(canvas, badge_b, center_x=mid_x + 86, center_y=badge_y, max_size=74)
        else:
            only = badge_a if badge_a is not None else badge_b
            canvas = _paste_team_badge(canvas, only, center_x=mid_x, center_y=badge_y, max_size=74)

    # Matchup centré géant : TEAM A   [VS]   TEAM B.
    measure = ImageDraw.Draw(canvas)
    title_center_y = 264 if has_hero_badges else 198
    odds_top_y = 352 if has_hero_badges else 346
    if team_b:
        full_vs = f"{team_a.upper()}   VS   {team_b.upper()}"
        if len(full_vs) <= 28:
            mf = _fit_display_font(measure, full_vs, max_width=1080, start_size=62 if has_hero_badges else 72, min_size=38)
            canvas = _draw_shadow_text(canvas, (POSTER_WIDTH // 2, title_center_y), full_vs, mf, anchor="mm")
        else:
            top_line_y = 248 if has_hero_badges else 176
            vs_mid_y = 286 if has_hero_badges else 232
            bot_line_y = 318 if has_hero_badges else 286
            fa = _fit_display_font(measure, team_a.upper(), max_width=1040, start_size=44 if has_hero_badges else 56, min_size=30)
            fb = _fit_display_font(measure, team_b.upper(), max_width=1040, start_size=44 if has_hero_badges else 56, min_size=30)
            canvas = _draw_shadow_text(canvas, (POSTER_WIDTH // 2, top_line_y), team_a.upper(), fa, anchor="mm")
            if not has_hero_badges:
                canvas = _composite_shapes(
                    canvas,
                    lambda d: d.ellipse([POSTER_WIDTH // 2 - 26, vs_mid_y - 26, POSTER_WIDTH // 2 + 26, vs_mid_y + 26], fill=(255, 255, 255, 248)),
                )
                ImageDraw.Draw(canvas).text((POSTER_WIDTH // 2, vs_mid_y), "VS", font=_load_font(22, style="display"), fill=(*accent_rgb, 255), anchor="mm")
            canvas = _draw_shadow_text(canvas, (POSTER_WIDTH // 2, bot_line_y), team_b.upper(), fb, anchor="mm")
            if has_hero_badges:
                odds_top_y = 368
    else:
        mf = _fit_display_font(measure, team_a.upper(), max_width=1040, start_size=60 if has_hero_badges else 68, min_size=34)
        canvas = _draw_shadow_text(canvas, (POSTER_WIDTH // 2, title_center_y), team_a.upper(), mf, anchor="mm")

    # Rangée de cotes centrée.
    has_draw_odd = isinstance(odds_map.get("X"), (int, float))
    odds_total_w = (96 * 3 + 12 * 2) if has_draw_odd else (114 * 2 + 12)
    odds_x = (POSTER_WIDTH - odds_total_w) // 2
    canvas = _draw_odds_row(canvas, odds_map, anchor_x=odds_x, y=odds_top_y, accent_rgb=accent_rgb, is_en=is_en, align_right=False)

    # Accroche B2C centrée + bouton CTA centré.
    h_font = _load_font(34, style="display")
    s_font = _load_font(19, style="bold")
    hl = _wrap_text(ImageDraw.Draw(canvas), b2c_headline, h_font, max_width=940, max_lines=1)
    if hl:
        canvas = _draw_shadow_text(canvas, (POSTER_WIDTH // 2, 468), hl[0], h_font, anchor="mm")
    sl = _wrap_text(ImageDraw.Draw(canvas), b2c_subline, s_font, max_width=920, max_lines=1)
    if sl:
        canvas = _draw_shadow_text(canvas, (POSTER_WIDTH // 2, 508), sl[0], s_font, fill=(241, 245, 249, 250), shadow_offset=(1, 2), anchor="mm")

    # Bouton CTA centré.
    btn_font = _load_font(20, style="display")
    tb_btn = ImageDraw.Draw(canvas).textbbox((0, 0), b2c_cta, font=btn_font)
    btn_w = max(215, (tb_btn[2] - tb_btn[0]) + 72)
    canvas = _draw_cta_pill(canvas, right_x=(POSTER_WIDTH + btn_w) // 2, center_y=564, label=b2c_cta, fill_rgb=accent_rgb, text_rgb=(255, 255, 255))

    return _draw_footer_strip(canvas, payments, platform_label, is_en)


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
    layout_override: PosterLayout | None = None,
    badge_cache_dir: Path | None = None,
) -> Path:
    """Crée un flyer publicitaire B2C lumineux (PNG 1200x675) inspiré des campagnes sportives."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    meta = kpi_meta or {}
    is_en = str(meta.get("language", "fr")).lower() == "en"
    brand_name = str(brand_meta.get("name") or brief.brand_name or "Sports Betting")
    brand_rgb = _hex_to_rgb(brand_meta.get("primary_color"), (177, 0, 54))

    lead_rec = brief.featured_matches[0] if brief.featured_matches else None
    raw_match = featured_match_raw or {}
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

    theme_name, bg_start, bg_end, accent_rgb = _detect_visual_theme(
        competition=competition,
        target_segment=brief.target_segment,
        brand_rgb=brand_rgb,
    )
    layout = _choose_layout(fixture_title, theme_name, is_live, layout_override=layout_override)

    # Photo Unsplash lumineuse (cache v3_) + blasons d'équipes (TheSportsDB avec cache disque).
    photo_bg = None
    badge_a = None
    badge_b = None
    if enable_ai_backdrop:
        cfg = settings or get_settings()
        photo_bg = _fetch_unsplash_backdrop(
            theme_name=theme_name,
            competition=competition,
            fixture_title=fixture_title,
            settings=cfg,
            cache_dir=unsplash_cache_dir,
        )
        if team_a:
            badge_a = fetch_team_badge(team_a, theme_name=theme_name, settings=cfg, cache_dir=badge_cache_dir)
        if team_b:
            badge_b = fetch_team_badge(team_b, theme_name=theme_name, settings=cfg, cache_dir=badge_cache_dir)
    base_bg = photo_bg if photo_bg is not None else _draw_vibrant_studio_backdrop(bg_start, bg_end, accent_rgb)

    b2c_headline, b2c_subline, b2c_cta = _resolve_b2c_poster_copy(
        brief=brief,
        theme_name=theme_name,
        competition=competition,
        fixture_title=fixture_title,
        promo_note=promo_note,
        is_live=is_live,
        is_en=is_en,
    )

    raw_payments = brand_meta.get("payment_methods")
    payments = [str(p) for p in raw_payments] if isinstance(raw_payments, list) and raw_payments else list(brief.local_payment_integration[:4])
    platform_label = _resolve_platform_display_label(brand_meta, brand_name)

    renderer = {
        "matchday_stadium": _render_matchday_stadium,
        "diagonal_split": _render_diagonal_split,
        "diagonal_split_reverse": _render_diagonal_split_reverse,
        "center_hero": _render_center_hero,
        "live_electric": _render_live_electric,
    }[layout]

    final_canvas = renderer(
        base_bg=base_bg,
        brand_meta=brand_meta,
        competition=competition,
        kickoff_label=kickoff_label,
        team_a=team_a,
        team_b=team_b,
        odds_map=odds_map,
        b2c_headline=b2c_headline,
        b2c_subline=b2c_subline,
        b2c_cta=b2c_cta,
        accent_rgb=accent_rgb,
        is_live=is_live,
        live_score=live_score,
        is_vip=is_vip,
        payments=payments,
        platform_label=platform_label,
        is_en=is_en,
        badge_a=badge_a,
        badge_b=badge_b,
    )

    final_canvas.convert("RGB").save(output_path, "PNG", optimize=True)
    return output_path
