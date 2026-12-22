"""Générateur d'affiches marketing B2C (PNG 1200x675) avec photos Unsplash en cache.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/strategy_service.py` lors de la création
  d'une campagne (`POST /api/v1/workspace/{slug}/campaigns/generate`).
- Ce qu'il produit : une affiche visuelle destinée au parieur (`.png`, 1200x675)
  sans aucun jargon CRM interne :
  - vrai fond photo sportif haute définition via Unsplash API (mis en cache dans
    `data/cache/unsplash/` pour rapidité et tolérance hors ligne), avec repli
    automatique vers un fond studio géométrique assorti au sport ;
  - badge `EN DIRECT · score` / `LIVE · score` uniquement pour les matchs live
    ou `EXCLUSIVITÉ VIP` pour les VIP (aucun badge générique inutile) ;
  - cartes de cotes intelligentes (`1 / 2` sans case vide sur NCAAF/NBA/Tennis/UFC,
    `1 / X / 2` lorsque le nul existe) ;
  - bandeau B2C avec accroche choc, sous-titre positif (ou promo saisie) et
    bouton Call-to-Action fort ;
  - pied de page épuré : paiements locaux, domaine propre et pictogramme rond `-18`.
- Où va le fichier ? `data/exports/{slug}/*_affiche.png`, affiché sur `/campaigns`,
  téléchargeable via `/campaigns/{id}/poster` et joint automatiquement aux e-mails
  (`app/services/email_service.py`).
"""

from __future__ import annotations

import io
import logging
import math
import re
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.ai.schemas import MarketingBriefV2
from app.core.config import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger(__name__)

POSTER_WIDTH = 1200
POSTER_HEIGHT = 675
DEFAULT_UNSPLASH_CACHE_DIR = PROJECT_ROOT / "data" / "cache" / "unsplash"

_UNSPLASH_QUERIES: dict[str, str] = {
    "american_football": "american football stadium night lights",
    "football": "soccer stadium floodlights night pitch",
    "basketball": "basketball arena court lights dark",
    "tennis": "tennis stadium night court lights",
    "combat": "boxing arena ring dark dramatic lights",
    "hockey": "ice hockey arena rink lights",
    "rugby": "rugby stadium match night",
    "cricket": "cricket stadium night floodlights",
    "baseball": "baseball stadium night lights field",
    "casino": "luxury neon casino gaming dark",
    "vip": "vip sports stadium night lounge",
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
    1: "JANV.",
    2: "FÉV.",
    3: "MARS",
    4: "AVR.",
    5: "MAI",
    6: "JUIN",
    7: "JUIL.",
    8: "AOÛT",
    9: "SEPT.",
    10: "OCT.",
    11: "NOV.",
    12: "DÉC.",
}

_EN_MONTHS = {
    1: "JAN",
    2: "FEB",
    3: "MAR",
    4: "APR",
    5: "MAY",
    6: "JUN",
    7: "JUL",
    8: "AUG",
    9: "SEP",
    10: "OCT",
    11: "NOV",
    12: "DEC",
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


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Charge une police TrueType propre disponible sous Windows ou Linux."""
    candidates = (
        [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\calibrib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for font_path in candidates:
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
    """Détermine le thème visuel et les couleurs selon le sport, le profil et la marque."""
    comp_low = (competition or "").lower()
    seg_low = (target_segment or "").lower()

    if "casino" in seg_low or "crash" in seg_low or "aviator" in seg_low:
        return "casino", (16, 10, 26), (48, 16, 46), (245, 179, 66)
    if "vip" in seg_low or "high-roller" in seg_low:
        return "vip", (12, 13, 18), (36, 28, 20), (219, 176, 86)
    if any(k in comp_low for k in ("ncaaf", "nfl", "american football", "football americain", "cfl", "xfl", "bowl")):
        return "american_football", (10, 18, 28), (18, 42, 34), brand_rgb
    if any(k in comp_low for k in ("nba", "ncaab", "euroleague", "basket")):
        return "basketball", (14, 16, 26), (50, 26, 16), (245, 128, 37)
    if any(k in comp_low for k in ("tennis", "atp", "wta")):
        return "tennis", (10, 26, 24), (16, 56, 48), (154, 214, 72)
    if any(k in comp_low for k in ("mma", "ufc", "box")):
        return "combat", (16, 12, 16), (58, 14, 24), brand_rgb
    if any(k in comp_low for k in ("nhl", "hockey")):
        return "hockey", (10, 18, 30), (18, 40, 62), (56, 189, 248)
    if any(k in comp_low for k in ("rugby", "nrl", "six nations")):
        return "rugby", (10, 22, 20), (20, 52, 36), brand_rgb
    if any(k in comp_low for k in ("cricket", "ipl", "t20")):
        return "cricket", (10, 22, 28), (18, 48, 44), (52, 211, 153)
    if any(k in comp_low for k in ("mlb", "baseball")):
        return "baseball", (12, 18, 28), (30, 38, 56), brand_rgb
    return "football", (10, 18, 30), (14, 44, 38), brand_rgb


def _composite_shapes(canvas: Image.Image, draw_fn) -> Image.Image:
    """Dessine des formes semi-transparentes sur un calque RGBA dédié pour une vraie fusion."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    draw_fn(layer_draw)
    return Image.alpha_composite(canvas, layer)


def _fetch_unsplash_backdrop(
    theme_name: str,
    competition: str,
    fixture_title: str,
    settings: Settings,
    cache_dir: Path | None = None,
) -> Image.Image | None:
    """Récupère une photo d'ambiance sportive via Unsplash API avec cache local par thème."""
    resolved_cache = cache_dir or DEFAULT_UNSPLASH_CACHE_DIR
    access_key = (settings.unsplash_access_key or "").strip()
    query = _UNSPLASH_QUERIES.get(theme_name, f"{competition} stadium night".strip())
    seed = zlib.crc32((fixture_title or competition or theme_name).encode("utf-8"))

    def _pick_local_cached() -> Image.Image | None:
        if not resolved_cache.exists():
            return None
        cached_files = sorted(resolved_cache.glob(f"{theme_name}_*.jpg"))
        if not cached_files:
            return None
        chosen = cached_files[seed % len(cached_files)]
        try:
            with Image.open(chosen) as img:
                return ImageOps.fit(img.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)
        except OSError:
            return None

    if not access_key:
        return _pick_local_cached()

    try:
        resolved_cache.mkdir(parents=True, exist_ok=True)
        headers = {
            "Authorization": f"Client-ID {access_key}",
            "Accept-Version": "v1",
        }
        params = {
            "query": query,
            "orientation": "landscape",
            "per_page": 10,
            "content_filter": "high",
        }
        with httpx.Client(timeout=6.0) as client:
            resp = client.get("https://api.unsplash.com/search/photos", headers=headers, params=params)
            if resp.status_code != 200:
                logger.warning(
                    "Unsplash API a répondu %s pour la requête '%s' — repli sur le cache local.",
                    resp.status_code,
                    query,
                )
                return _pick_local_cached()
            results = (resp.json() or {}).get("results") or []
            if not results:
                return _pick_local_cached()

            item = results[seed % len(results)]
            raw_id = str(item.get("id") or "photo")
            photo_id = re.sub(r"[^a-zA-Z0-9_-]", "", raw_id)[:32] or "photo"
            cached_path = resolved_cache / f"{theme_name}_{photo_id}.jpg"
            if cached_path.exists() and cached_path.stat().st_size > 1000:
                with Image.open(cached_path) as img:
                    return ImageOps.fit(img.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)

            photo_url = str((item.get("urls") or {}).get("regular") or "").strip()
            if not photo_url:
                return _pick_local_cached()

            img_resp = client.get(photo_url)
            if img_resp.status_code != 200 or not img_resp.content:
                return _pick_local_cached()

            with Image.open(io.BytesIO(img_resp.content)) as loaded:
                fitted = ImageOps.fit(loaded.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)
            fitted.save(cached_path, "JPEG", quality=88, optimize=True)
            return fitted
    except Exception as exc:
        logger.debug("Unsplash indisponible (%s) : repli cache/studio.", exc)
        return _pick_local_cached()


def _apply_photo_overlay(
    photo: Image.Image,
    bg_start: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
) -> Image.Image:
    """Applique un voile cinématique directionnel pour laisser voir le stade tout en gardant un texte ultra lisible."""
    canvas = photo.convert("RGBA")

    # Voile horizontal : très sombre à gauche (pour le titre), plus respirant en haut à droite (pour la photo).
    horiz = Image.new("RGBA", (POSTER_WIDTH, 1))
    hp = horiz.load()
    for x in range(POSTER_WIDTH):
        ratio = x / float(POSTER_WIDTH - 1)
        alpha = int(222 - ratio * 104)
        hp[x, 0] = (bg_start[0], bg_start[1], bg_start[2], alpha)
    canvas = Image.alpha_composite(canvas, horiz.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR))

    # Voile vertical : ancre le bas de l'affiche pour le bandeau B2C et le pied de page.
    vert = Image.new("RGBA", (1, POSTER_HEIGHT))
    vp = vert.load()
    for y in range(POSTER_HEIGHT):
        ratio = y / float(POSTER_HEIGHT - 1)
        alpha = int(38 + (ratio ** 1.7) * 185)
        vp[0, y] = (8, 10, 16, alpha)
    canvas = Image.alpha_composite(canvas, vert.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR))

    # Légère touche lumineuse couleur marque dans l'angle haut droit + barre verticale signature.
    def _draw_accent(ad: ImageDraw.ImageDraw) -> None:
        for radius in range(360, 40, -24):
            alpha = int(max(1, (1.0 - radius / 380.0) * 14))
            ad.ellipse(
                [POSTER_WIDTH - 180 - radius, 120 - radius, POSTER_WIDTH - 180 + radius, 120 + radius],
                fill=(*accent_rgb, alpha),
            )
        ad.rectangle([0, 0, 10, POSTER_HEIGHT], fill=(*accent_rgb, 255))

    return _composite_shapes(canvas, _draw_accent)


def _draw_studio_backdrop(
    theme_name: str,
    bg_start: tuple[int, int, int],
    bg_end: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
) -> Image.Image:
    """Crée un fond studio lisse de secours si aucune photo Unsplash ni cache n'est disponible."""
    grad_row = Image.new("RGB", (POSTER_WIDTH, 1))
    row_pixels = grad_row.load()
    for x in range(POSTER_WIDTH):
        ratio = x / float(POSTER_WIDTH - 1)
        row_pixels[x, 0] = (
            int(bg_start[0] + (bg_end[0] - bg_start[0]) * ratio),
            int(bg_start[1] + (bg_end[1] - bg_start[1]) * ratio),
            int(bg_start[2] + (bg_end[2] - bg_start[2]) * ratio),
        )
    base = grad_row.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.BILINEAR).convert("RGBA")

    def _draw_glows(gd: ImageDraw.ImageDraw) -> None:
        for radius in range(440, 30, -16):
            alpha = int(max(1, (1.0 - radius / 460.0) * 14))
            gd.ellipse(
                [POSTER_WIDTH - 230 - radius, 150 - radius, POSTER_WIDTH - 230 + radius, 150 + radius],
                fill=(*accent_rgb, alpha),
            )
        for radius in range(300, 30, -18):
            alpha = int(max(1, (1.0 - radius / 320.0) * 7))
            gd.ellipse(
                [160 - radius, POSTER_HEIGHT - 120 - radius, 160 + radius, POSTER_HEIGHT - 120 + radius],
                fill=(255, 255, 255, alpha),
            )

    base = _composite_shapes(base, _draw_glows)

    def _draw_motifs(md: ImageDraw.ImageDraw) -> None:
        line_accent = (*accent_rgb, 48)
        line_subtle = (255, 255, 255, 22)
        if theme_name in ("football", "rugby"):
            cx, cy = 990, 290
            md.ellipse([cx - 185, cy - 185, cx + 185, cy + 185], outline=line_accent, width=3)
            md.ellipse([cx - 65, cy - 65, cx + 65, cy + 65], outline=line_subtle, width=2)
            md.line([(cx, 0), (cx, POSTER_HEIGHT)], fill=line_subtle, width=2)
        elif theme_name == "american_football":
            for offset in range(-2, 6):
                y = 90 + offset * 78
                md.line([(760, y), (POSTER_WIDTH, y)], fill=line_accent if offset % 2 == 0 else line_subtle, width=2)
            md.line([(980, 0), (980, POSTER_HEIGHT)], fill=line_accent, width=3)
        elif theme_name == "basketball":
            cx, cy = 990, 290
            md.ellipse([cx - 170, cy - 170, cx + 170, cy + 170], outline=line_accent, width=4)
            md.arc([cx - 170, cy - 85, cx + 170, cy + 85], 0, 180, fill=line_subtle, width=3)
            md.line([(cx - 170, cy), (cx + 170, cy)], fill=line_subtle, width=3)
        elif theme_name == "tennis":
            for offset in range(-2, 5):
                x = 880 + offset * 68
                md.line([(x, 0), (x - 160, POSTER_HEIGHT)], fill=line_accent if offset == 1 else line_subtle, width=2)
        elif theme_name == "casino":
            for idx in range(7):
                rx = 960 + int(math.cos(idx * 0.9) * 140)
                ry = 140 + idx * 70
                size = 22 + (idx % 3) * 14
                diamond = [(rx, ry - size), (rx + size, ry), (rx, ry + size), (rx - size, ry)]
                md.polygon(diamond, outline=line_accent, width=3)
        elif theme_name == "vip":
            for offset in range(6):
                x = 780 + offset * 85
                md.line([(x, 0), (x + 200, POSTER_HEIGHT)], fill=line_accent if offset % 2 == 0 else line_subtle, width=2)
        else:
            for radius in (110, 180, 250):
                md.ellipse([990 - radius, 290 - radius, 990 + radius, 290 + radius], outline=line_accent, width=3)
        md.rectangle([0, 0, 10, POSTER_HEIGHT], fill=(*accent_rgb, 255))

    return _composite_shapes(base, _draw_motifs)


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
    """Retourne (accroche, sous-titre, cta) 100% orienté parieur, sans aucun jargon interne."""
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
            return raw_h, raw_s, raw_c

    comp_clean = competition.strip() or ("Sport" if not is_en else "Sports")
    seed = zlib.crc32(f"{fixture_title}|{theme_name}".encode("utf-8"))

    if is_en:
        if is_live:
            headline = "Every second changes the odds!"
            subline = clean_promo or f"Follow {comp_clean} live and lock in your winning pick right now."
            cta = "CLAIM OFFER" if clean_promo else "BET LIVE NOW"
        elif theme_name == "casino":
            headline = "Feel the thrill tonight!"
            subline = clean_promo or "Step into the spotlight and make every spin or round count."
            cta = "CLAIM OFFER" if clean_promo else "PLAY NOW"
        elif theme_name == "vip":
            headline = "Play at the highest level!"
            subline = clean_promo or f"Exclusive {comp_clean} spotlight — step in and pick your winner."
            cta = "CLAIM OFFER" if clean_promo else "ENTER NOW"
        else:
            variants = [
                ("Back your instinct tonight!", f"Big clash in {comp_clean} — check the official odds and make your move."),
                ("The stage is set. Are you in?", f"Every big moment starts before kickoff in {comp_clean}."),
                ("Turn your prediction into victory!", f"Don't miss the action on {comp_clean}. Pick your side now."),
            ]
            headline, default_sub = variants[seed % len(variants)]
            subline = clean_promo or default_sub
            cta = "CLAIM OFFER" if clean_promo else "BET NOW"
        return headline, subline, cta

    if is_live:
        headline = "Le match s'emballe en direct !"
        subline = clean_promo or f"Suivez {comp_clean} en temps réel et saisissez les cotes avant le prochain tournant."
        cta = "PROFITER DE L'OFFRE" if clean_promo else "PARIER EN DIRECT"
    elif theme_name == "casino":
        headline = "Faites monter l'adrénaline ce soir !"
        subline = clean_promo or "Prenez place dès maintenant et visez le prochain grand coup."
        cta = "PROFITER DE L'OFFRE" if clean_promo else "JOUER MAINTENANT"
    elif theme_name == "vip":
        headline = "L'affiche réservée aux grands joueurs !"
        subline = clean_promo or f"Vivez {comp_clean} au plus haut niveau et choisissez votre camp."
        cta = "PROFITER DE L'OFFRE" if clean_promo else "JOUER MAINTENANT"
    else:
        variants = [
            ("À vous de faire la différence !", f"Placez votre pronostic sur {comp_clean} avec les cotes officielles avant le coup d'envoi."),
            ("Faites confiance à votre instinct !", f"Un duel intense en {comp_clean} : choisissez votre vainqueur dès maintenant."),
            ("Le grand rendez-vous commence ici !", f"Vivez toute l'émotion de {comp_clean} et misez sur votre favori."),
        ]
        headline, default_sub = variants[seed % len(variants)]
        subline = clean_promo or default_sub
        cta = "PROFITER DE L'OFFRE" if clean_promo else "PARIER MAINTENANT"
    return headline, subline, cta


def _format_kickoff_label(kickoff_raw: str, is_en: bool) -> str:
    """Formate une date ISO UTC en horaire court et humain (ex: `22 DÉC. · 18:30 UTC`)."""
    raw = (kickoff_raw or "").strip()
    if not raw or raw.upper() == "TBD":
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        months = _EN_MONTHS if is_en else _FR_MONTHS
        month_txt = months.get(dt.month, f"{dt.month:02d}")
        return f"{dt.day:02d} {month_txt}  ·  {dt.strftime('%H:%M')} UTC"
    except ValueError:
        return raw.replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC")[:18]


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


def _fit_headline_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int = 56,
    min_size: int = 34,
):
    """Réduit progressivement la taille de police pour garder un titre lisible sur 1 ou 2 lignes."""
    for size in range(start_size, min_size - 1, -3):
        font = _load_font(size, bold=True)
        bbox = draw.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return font
    return _load_font(min_size, bold=True)


def _paste_logo(canvas: Image.Image, logo_path_str: str | None) -> Image.Image:
    """Colle le logo de la plateforme dans un badge blanc arrondi en haut à gauche."""
    candidate_paths: list[Path] = []
    if logo_path_str:
        raw_path = Path(logo_path_str)
        candidate_paths.append(raw_path if raw_path.is_absolute() else PROJECT_ROOT / raw_path)
    candidate_paths.append(PROJECT_ROOT / "frontend" / "public" / "brands" / "kora.png")
    candidate_paths.append(PROJECT_ROOT / "assets" / "brands" / "kora_pdf.png")

    logo_file = next((p for p in candidate_paths if p.exists() and p.is_file()), None)
    if logo_file is None:
        return canvas
    try:
        logo = Image.open(logo_file).convert("RGBA")
        logo.thumbnail((156, 44), Image.Resampling.LANCZOS)
        badge_w = logo.width + 28
        badge_h = 58
        canvas = _composite_shapes(
            canvas,
            lambda d: d.rounded_rectangle(
                [54, 34, 54 + badge_w, 34 + badge_h],
                radius=14,
                fill=(255, 255, 255, 250),
            ),
        )
        paste_x = 54 + (badge_w - logo.width) // 2
        paste_y = 34 + (badge_h - logo.height) // 2
        canvas.alpha_composite(logo, (paste_x, paste_y))
    except Exception as exc:
        logger.debug("Logo ignoré sur l'affiche (%s) : %s", logo_file, exc)
    return canvas


def _tint_light(rgb: tuple[int, int, int], mix: float = 0.50) -> tuple[int, int, int, int]:
    """Éclaircit une couleur de marque pour un texte lisible sur fond sombre."""
    return (
        int(rgb[0] + (255 - rgb[0]) * mix),
        int(rgb[1] + (255 - rgb[1]) * mix),
        int(rgb[2] + (255 - rgb[2]) * mix),
        255,
    )


def _draw_minus_18_badge(canvas: Image.Image, center_x: int, center_y: int, radius: int = 19) -> Image.Image:
    """Dessine un pictogramme rond rouge `-18` net et vectoriel."""
    canvas = _composite_shapes(
        canvas,
        lambda d: d.ellipse(
            [center_x - radius, center_y - radius, center_x + radius, center_y + radius],
            fill=(220, 38, 38, 255),
            outline=(255, 255, 255, 235),
            width=2,
        ),
    )
    draw = ImageDraw.Draw(canvas)
    badge_font = _load_font(17, bold=True)
    draw.text((center_x, center_y), "-18", font=badge_font, fill=(255, 255, 255, 255), anchor="mm")
    return canvas


def _draw_cta_button(
    canvas: Image.Image,
    right_x: int,
    center_y: int,
    label: str,
    accent_rgb: tuple[int, int, int],
) -> Image.Image:
    """Dessine un bouton Call-to-Action en pilule avec flèche vectorielle."""
    btn_font = _load_font(18, bold=True)
    measure = ImageDraw.Draw(canvas)
    clean_label = (label or "PARIER MAINTENANT").strip().upper()
    while len(clean_label) > 6:
        bbox = measure.textbbox((0, 0), clean_label, font=btn_font)
        if (bbox[2] - bbox[0]) <= 265:
            break
        clean_label = clean_label[:-4].rstrip() + "…"

    bbox = measure.textbbox((0, 0), clean_label, font=btn_font)
    text_w = bbox[2] - bbox[0]
    btn_w = max(210, text_w + 78)
    btn_h = 58
    x0 = right_x - btn_w
    y0 = center_y - btn_h // 2
    x1 = right_x
    y1 = center_y + btn_h // 2

    def _draw_pill(pd: ImageDraw.ImageDraw) -> None:
        pd.rounded_rectangle([x0, y0 + 3, x1, y1 + 3], radius=29, fill=(0, 0, 0, 95))
        pd.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=29,
            fill=(*accent_rgb, 255),
            outline=(255, 255, 255, 110),
            width=2,
        )
        # Chevron vectoriel blanc à droite (zéro risque de glyphe manquant).
        ax = x1 - 30
        ay = center_y
        pd.line([(ax - 5, ay - 6), (ax + 2, ay), (ax - 5, ay + 6)], fill=(255, 255, 255, 255), width=3, joint="curve")

    canvas = _composite_shapes(canvas, _draw_pill)
    ImageDraw.Draw(canvas).text((x0 + 28, center_y), clean_label, font=btn_font, fill=(255, 255, 255, 255), anchor="lm")
    return canvas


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
) -> Path:
    """Crée une affiche publicitaire B2C PNG 1200x675 unique et adaptée à la campagne."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    meta = kpi_meta or {}
    is_en = str(meta.get("language", "fr")).lower() == "en"
    brand_name = str(brand_meta.get("name") or brief.brand_name or "Kora")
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

    is_live = str(raw_match.get("match_status") or "").lower() == "live"
    live_score = raw_match.get("live_score") if isinstance(raw_match.get("live_score"), dict) else None
    odds_map = raw_match.get("odds") if isinstance(raw_match.get("odds"), dict) else {}
    kickoff_raw = str(raw_match.get("kickoff_at_utc") or (lead_rec.kickoff_time_utc if lead_rec else ""))

    theme_name, bg_start, bg_end, accent_rgb = _detect_visual_theme(
        competition=competition,
        target_segment=brief.target_segment,
        brand_rgb=brand_rgb,
    )
    accent_text_color = _tint_light(accent_rgb, mix=0.45)

    # Fond photographique Unsplash (avec cache local) ou fond studio géométrique de secours.
    photo_bg = None
    if enable_ai_backdrop:
        cfg = settings or get_settings()
        photo_bg = _fetch_unsplash_backdrop(
            theme_name=theme_name,
            competition=competition,
            fixture_title=fixture_title,
            settings=cfg,
            cache_dir=unsplash_cache_dir,
        )

    if photo_bg is not None:
        canvas = _apply_photo_overlay(photo_bg, bg_start=bg_start, accent_rgb=accent_rgb)
    else:
        canvas = _draw_studio_backdrop(theme_name, bg_start, bg_end, accent_rgb)

    # 1. En-tête : logo marque + badge UNIQUEMENT si Live ou VIP (zéro badge générique "MATCH PHARE").
    canvas = _paste_logo(canvas, brand_meta.get("logo_path"))
    seg_low = brief.target_segment.lower()
    badge_info: tuple[str, tuple[int, int, int, int], tuple[int, int, int, int]] | None = None
    if is_live:
        score_txt = ""
        if live_score and live_score.get("home") is not None and live_score.get("away") is not None:
            score_txt = f"  ·  {live_score['home']} - {live_score['away']}"
        badge_info = (
            f"LIVE{score_txt}" if is_en else f"EN DIRECT{score_txt}",
            (220, 38, 38, 255),
            (255, 255, 255, 255),
        )
    elif "vip" in seg_low:
        badge_info = (
            "VIP EXCLUSIVE" if is_en else "EXCLUSIVITÉ VIP",
            (180, 124, 24, 255),
            (255, 240, 180, 255),
        )

    if badge_info is not None:
        badge_text, badge_fill, dot_color = badge_info
        badge_font = _load_font(17, bold=True)
        measure_draw = ImageDraw.Draw(canvas)
        badge_bbox = measure_draw.textbbox((0, 0), badge_text, font=badge_font)
        badge_text_w = badge_bbox[2] - badge_bbox[0]
        badge_w = badge_text_w + 58
        bx0 = POSTER_WIDTH - 56 - badge_w
        canvas = _composite_shapes(
            canvas,
            lambda d: (
                d.rounded_rectangle([bx0, 40, POSTER_WIDTH - 56, 86], radius=23, fill=badge_fill),
                d.ellipse([bx0 + 20, 58, bx0 + 30, 68], fill=dot_color),
            ),
        )
        ImageDraw.Draw(canvas).text((bx0 + 40, 63), badge_text, font=badge_font, fill=(255, 255, 255, 255), anchor="lm")

    # 2. Pastille compétition + horaire humain (aucun jargon interne CRM).
    kickoff_label = _format_kickoff_label(kickoff_raw, is_en)
    comp_parts = [competition.upper()]
    if kickoff_label:
        comp_parts.append(kickoff_label)
    comp_label = "   ·   ".join(comp_parts)[:64]

    comp_font = _load_font(16, bold=True)
    measure_draw = ImageDraw.Draw(canvas)
    comp_bbox = measure_draw.textbbox((0, 0), comp_label, font=comp_font)
    comp_w = min(740, (comp_bbox[2] - comp_bbox[0]) + 34)
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle(
            [54, 134, 54 + comp_w, 172],
            radius=10,
            fill=(10, 14, 22, 165),
            outline=(255, 255, 255, 72),
            width=1,
        ),
    )
    ImageDraw.Draw(canvas).text((71, 153), comp_label, font=comp_font, fill=accent_text_color, anchor="lm")

    # 3. Grand titre du match avec légère ombre portée pour détacher sur la photo.
    draw = ImageDraw.Draw(canvas)
    headline_font = _fit_headline_font(draw, fixture_title, max_width=720, start_size=56, min_size=34)
    headline_lines = _wrap_text(draw, fixture_title, headline_font, max_width=720, max_lines=2)
    cursor_y = 200
    for line in headline_lines:
        draw.text((56, cursor_y + 3), line, font=headline_font, fill=(0, 0, 0, 155))
        draw.text((54, cursor_y), line, font=headline_font, fill=(255, 255, 255, 255))
        line_bbox = draw.textbbox((0, 0), line, font=headline_font)
        cursor_y += (line_bbox[3] - line_bbox[1]) + 18

    # 4. Cartes de cotes intelligentes : `1 / 2` si pas de match nul, sinon `1 / X / 2`.
    has_draw_odd = isinstance(odds_map.get("X"), (int, float))
    if has_draw_odd:
        odd_entries: list[tuple[str, Any]] = [
            ("1", odds_map.get("1")),
            ("X", odds_map.get("X")),
            ("2", odds_map.get("2")),
        ]
        odd_card_w = 104
    else:
        odd_entries = [("1", odds_map.get("1")), ("2", odds_map.get("2"))]
        odd_card_w = 128

    odds_y = 206
    odd_card_h = 102
    odd_gap = 14
    total_odds_w = odd_card_w * len(odd_entries) + odd_gap * (len(odd_entries) - 1)
    odds_start_x = POSTER_WIDTH - 56 - total_odds_w
    odd_label_font = _load_font(15, bold=True)
    odd_value_font = _load_font(30, bold=True)
    odds_caption_font = _load_font(13, bold=True)

    def _draw_odd_cards(od: ImageDraw.ImageDraw) -> None:
        for idx in range(len(odd_entries)):
            x0 = odds_start_x + idx * (odd_card_w + odd_gap)
            is_highlight = idx == 0
            card_fill = (*accent_rgb, 240) if is_highlight else (10, 14, 22, 215)
            card_outline = (*accent_rgb, 255) if is_highlight else (255, 255, 255, 105)
            od.rounded_rectangle(
                [x0, odds_y, x0 + odd_card_w, odds_y + odd_card_h],
                radius=16,
                fill=card_fill,
                outline=card_outline,
                width=2,
            )

    canvas = _composite_shapes(canvas, _draw_odd_cards)
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (odds_start_x, odds_y - 26),
        "MATCH ODDS" if is_en else "COTES DU MATCH",
        font=odds_caption_font,
        fill=(241, 245, 249, 235),
    )
    for idx, (label, val) in enumerate(odd_entries):
        x0 = odds_start_x + idx * (odd_card_w + odd_gap)
        draw.text((x0 + odd_card_w // 2, odds_y + 24), label, font=odd_label_font, fill=(255, 255, 255, 225), anchor="mm")
        formatted_val = f"{float(val):.2f}" if isinstance(val, (int, float)) else "—"
        draw.text((x0 + odd_card_w // 2, odds_y + 64), formatted_val, font=odd_value_font, fill=(255, 255, 255, 255), anchor="mm")

    # 5. Bandeau publicitaire B2C (remplace "OFFRE DE LA CAMPAGNE") : accroche choc + sous-titre + CTA.
    b2c_headline, b2c_subline, b2c_cta = _resolve_b2c_poster_copy(
        brief=brief,
        theme_name=theme_name,
        competition=competition,
        fixture_title=fixture_title,
        promo_note=promo_note,
        is_live=is_live,
        is_en=is_en,
    )

    card_top = max(cursor_y + 58, 396)
    card_bottom = 556
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rounded_rectangle(
                [54, card_top, POSTER_WIDTH - 56, card_bottom],
                radius=20,
                fill=(8, 12, 18, 192),
                outline=(255, 255, 255, 72),
                width=2,
            ),
            d.rounded_rectangle([54, card_top + 14, 62, card_bottom - 14], radius=4, fill=(*accent_rgb, 255)),
        ),
    )

    # Bouton Call-to-Action aligné à droite dans le bandeau.
    card_mid_y = (card_top + card_bottom) // 2
    canvas = _draw_cta_button(
        canvas=canvas,
        right_x=POSTER_WIDTH - 88,
        center_y=card_mid_y,
        label=b2c_cta,
        accent_rgb=accent_rgb,
    )

    draw = ImageDraw.Draw(canvas)
    cta_reserve_width = 330
    copy_max_w = POSTER_WIDTH - 190 - cta_reserve_width
    copy_headline_font = _load_font(31, bold=True)
    copy_sub_font = _load_font(19, bold=False)

    h_lines = _wrap_text(draw, b2c_headline, copy_headline_font, max_width=copy_max_w, max_lines=1)
    s_lines = _wrap_text(draw, b2c_subline, copy_sub_font, max_width=copy_max_w, max_lines=2)

    text_y = card_top + (34 if len(s_lines) <= 1 else 26)
    if h_lines:
        draw.text((88, text_y), h_lines[0], font=copy_headline_font, fill=(255, 255, 255, 255))
        text_y += 46
    for line in s_lines:
        if text_y + 22 > card_bottom - 12:
            break
        draw.text((88, text_y), line, font=copy_sub_font, fill=(226, 232, 240, 245))
        text_y += 28

    # 6. Pied de page : paiements locaux + domaine propre + pictogramme rond rouge `-18`.
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rectangle([0, 588, POSTER_WIDTH, POSTER_HEIGHT], fill=(8, 10, 14, 244)),
            d.line([(0, 588), (POSTER_WIDTH, 588)], fill=(*accent_rgb, 200), width=2),
        ),
    )
    draw = ImageDraw.Draw(canvas)
    footer_font = _load_font(17, bold=True)

    raw_payments = brand_meta.get("payment_methods")
    if isinstance(raw_payments, list) and raw_payments:
        payments_str = "  ·  ".join(str(p) for p in raw_payments[:4])
    else:
        payments_str = "  ·  ".join(brief.local_payment_integration[:3]) or (
            "Instant deposits" if is_en else "Dépôts instantanés"
        )
    draw.text((54, 631), payments_str[:58], font=footer_font, fill=(255, 255, 255, 240), anchor="lm")

    raw_domain = str(brand_meta.get("domain") or "").strip()
    site_label = raw_domain if (raw_domain and not raw_domain.endswith(".local")) else brand_name
    draw.text((POSTER_WIDTH // 2, 631), site_label, font=footer_font, fill=accent_text_color, anchor="mm")

    canvas = _draw_minus_18_badge(canvas, center_x=POSTER_WIDTH - 74, center_y=631, radius=19)

    canvas.convert("RGB").save(output_path, "PNG", optimize=True)
    return output_path
