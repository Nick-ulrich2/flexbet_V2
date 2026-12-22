"""Générateur d'affiches marketing (PNG 1200x675) adaptées automatiquement à chaque campagne.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/strategy_service.py` lors de la création
  d'une campagne (`POST /api/v1/workspace/{slug}/campaigns/generate`).
- Ce qu'il produit : une affiche visuelle sur mesure (`.png`) adaptée au :
  - sport / compétition du match phare (Football, Basketball, Tennis, MMA, Casino...),
  - statut en direct (badge LIVE + score réel si disponible),
  - profil ciblé (VIP, Casino/Crash, Parieurs sportifs) et urgence (Critique / Modéré),
  - couleurs et moyens de paiement locaux de la marque,
  - langue choisie pour la campagne (FR ou EN).
- Fond visuel hybride : tente un fond atmosphérique sans texte via Google Imagen
  (si `enable_ai_backdrop=True` et clé API disponible), puis bascule sans erreur
  vers un fond studio géométrique dynamique assorti au sport et à la marque.
- Où va le fichier ? Enregistré dans `data/exports/{slug}/*_affiche.png`, affiché
  sur `/campaigns`, téléchargeable via `/campaigns/{id}/poster` et joint
  automatiquement aux e-mails marketing (`app/services/email_service.py`).
"""

from __future__ import annotations

import io
import logging
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.ai.schemas import MarketingBriefV2
from app.core.config import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger(__name__)

POSTER_WIDTH = 1200
POSTER_HEIGHT = 675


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
    """Détermine le thème graphique et les couleurs selon le sport, le profil et la marque."""
    comp_low = (competition or "").lower()
    seg_low = (target_segment or "").lower()

    if "casino" in seg_low or "crash" in seg_low or "aviator" in seg_low:
        return "casino", (18, 10, 28), (52, 16, 48), (245, 179, 66)
    if "vip" in seg_low or "high-roller" in seg_low:
        return "vip", (12, 13, 18), (36, 28, 22), (219, 176, 86)
    if any(k in comp_low for k in ("nba", "euroleague", "basket")):
        return "basketball", (14, 16, 26), (48, 24, 16), (245, 128, 37)
    if any(k in comp_low for k in ("tennis", "atp", "wta")):
        return "tennis", (10, 26, 24), (16, 56, 48), (154, 214, 72)
    if any(k in comp_low for k in ("mma", "ufc", "box")):
        return "combat", (16, 12, 16), (56, 14, 24), brand_rgb
    return "football", (11, 20, 32), (16, 46, 42), brand_rgb


def _composite_shapes(canvas: Image.Image, draw_fn) -> Image.Image:
    """Dessine des formes semi-transparentes sur un calque RGBA dédié pour une vraie fusion."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    draw_fn(layer_draw)
    return Image.alpha_composite(canvas, layer)


def _try_generate_ai_backdrop(
    theme_name: str,
    competition: str,
    is_live: bool,
    settings: Settings,
) -> Image.Image | None:
    """Tente de générer un fond d'ambiance sans texte via Google Imagen (repli silencieux si KO)."""
    if not settings.gemini_api_key:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=15_000),
        )
        scene_map = {
            "casino": "sleek dark luxury neon gaming studio atmosphere with subtle golden light streaks",
            "vip": "premium obsidian and brushed gold executive sports lounge dramatic lighting",
            "basketball": "dramatic dark indoor basketball arena with warm spotlight beams and court haze",
            "tennis": "cinematic night stadium tennis court floodlights dramatic bokeh",
            "combat": "dramatic dark boxing octagon arena lighting with crimson haze",
            "football": "cinematic night football stadium floodlights over misty dark green pitch",
        }
        live_hint = "electric live matchnight atmosphere," if is_live else "epic pre-match night atmosphere,"
        prompt = (
            f"{live_hint} {scene_map.get(theme_name, scene_map['football'])}, "
            f"inspired by {competition}, ultra clean editorial photography, "
            "dark moody left and center space for overlay, NO text, NO letters, NO numbers, NO logos."
        )
        result = client.models.generate_images(
            model="imagen-3.0-generate-002",
            prompt=prompt,
            config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio="16:9"),
        )
        images = getattr(result, "generated_images", None) or []
        if not images:
            return None
        raw_bytes = images[0].image.image_bytes
        if not raw_bytes:
            return None
        backdrop = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        return backdrop.resize((POSTER_WIDTH, POSTER_HEIGHT), Image.Resampling.LANCZOS)
    except Exception as exc:
        logger.debug("Fond Imagen indisponible (%s) : utilisation du fond studio adaptatif.", exc)
        return None


def _draw_studio_backdrop(
    theme_name: str,
    bg_start: tuple[int, int, int],
    bg_end: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
) -> Image.Image:
    """Crée un fond studio lisse (dégradé continu, halos lumineux et motifs géométriques discrets)."""
    # Dégradé pixel-exact ligne par ligne (zéro bande verticale).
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

    # Halos lumineux de stade / studio.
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

    # Motifs graphiques discrets propres à chaque univers.
    def _draw_motifs(md: ImageDraw.ImageDraw) -> None:
        line_accent = (*accent_rgb, 48)
        line_subtle = (255, 255, 255, 22)
        if theme_name == "football":
            cx, cy = 990, 290
            md.ellipse([cx - 185, cy - 185, cx + 185, cy + 185], outline=line_accent, width=3)
            md.ellipse([cx - 65, cy - 65, cx + 65, cy + 65], outline=line_subtle, width=2)
            md.line([(cx, 0), (cx, POSTER_HEIGHT)], fill=line_subtle, width=2)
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

        # Bande verticale signature sur le bord gauche.
        md.rectangle([0, 0, 10, POSTER_HEIGHT], fill=(*accent_rgb, 255))

    return _composite_shapes(base, _draw_motifs)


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
    start_size: int = 58,
    min_size: int = 34,
):
    """Réduit progressivement la taille de police pour garder l'affiche lisible sur 1 ou 2 lignes."""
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


def _tint_light(rgb: tuple[int, int, int], mix: float = 0.55) -> tuple[int, int, int, int]:
    """Éclaircit une couleur de marque pour un texte net sur fond sombre."""
    return (
        int(rgb[0] + (255 - rgb[0]) * mix),
        int(rgb[1] + (255 - rgb[1]) * mix),
        int(rgb[2] + (255 - rgb[2]) * mix),
        255,
    )


def export_campaign_poster(
    brief: MarketingBriefV2,
    output_path: Path,
    brand_meta: dict[str, Any],
    featured_match_raw: dict[str, Any] | None = None,
    kpi_meta: dict[str, Any] | None = None,
    promo_note: str = "",
    enable_ai_backdrop: bool = False,
    settings: Settings | None = None,
) -> Path:
    """Crée une affiche PNG 1200x675 unique et adaptée à la campagne demandée."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    meta = kpi_meta or {}
    is_en = str(meta.get("language", "fr")).lower() == "en"
    brand_name = str(brand_meta.get("name") or brief.brand_name or "Kora")
    brand_rgb = _hex_to_rgb(brand_meta.get("primary_color"), (177, 0, 54))
    risk_scope = str(meta.get("risk_scope") or "")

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

    # Fond : essai Imagen optionnel + repli automatique vers le fond studio adaptatif.
    ai_bg = None
    if enable_ai_backdrop:
        cfg = settings or get_settings()
        ai_bg = _try_generate_ai_backdrop(theme_name, competition, is_live, cfg)

    if ai_bg is not None:
        canvas = ai_bg.convert("RGBA")
        overlay = Image.new("RGBA", (POSTER_WIDTH, POSTER_HEIGHT), (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(overlay)
        for x in range(POSTER_WIDTH):
            alpha = int(232 - (x / float(POSTER_WIDTH)) * 90)
            ov_draw.line([(x, 0), (x, POSTER_HEIGHT)], fill=(*bg_start, alpha))
        canvas = Image.alpha_composite(canvas, overlay)
        canvas = _composite_shapes(canvas, lambda d: d.rectangle([0, 0, 10, POSTER_HEIGHT], fill=(*accent_rgb, 255)))
    else:
        canvas = _draw_studio_backdrop(theme_name, bg_start, bg_end, accent_rgb)

    # 1. En-tête : logo marque + badge dynamique vectoriel (sans glyphes manquants).
    canvas = _paste_logo(canvas, brand_meta.get("logo_path"))
    seg_low = brief.target_segment.lower()
    if is_live:
        score_txt = ""
        if live_score and live_score.get("home") is not None and live_score.get("away") is not None:
            score_txt = f"  ·  {live_score['home']} - {live_score['away']}"
        badge_text = f"LIVE NOW{score_txt}" if is_en else f"EN DIRECT{score_txt}"
        badge_fill = (220, 38, 38, 255)
        dot_color = (255, 255, 255, 255)
    elif "vip" in seg_low:
        badge_text = "VIP EXCLUSIVE" if is_en else "EXCLUSIVITÉ VIP"
        badge_fill = (176, 126, 28, 255)
        dot_color = (255, 240, 180, 255)
    elif risk_scope == "Critique":
        badge_text = "PRIORITY OFFER" if is_en else "OFFRE PRIORITAIRE"
        badge_fill = (*accent_rgb, 255)
        dot_color = (255, 230, 235, 255)
    else:
        badge_text = "FEATURED MATCH" if is_en else "MATCH PHARE"
        badge_fill = (*accent_rgb, 255)
        dot_color = (255, 255, 255, 255)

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
    ImageDraw.Draw(canvas).text((bx0 + 40, 51), badge_text, font=badge_font, fill=(255, 255, 255, 255))

    # 2. Pastille compétition & nom de plateforme (vraie transparence verre fumé).
    comp_font = _load_font(16, bold=True)
    comp_label = f"{brand_name.upper()}  ·  {competition.upper()}"[:62]
    comp_bbox = measure_draw.textbbox((0, 0), comp_label, font=comp_font)
    comp_w = min(740, (comp_bbox[2] - comp_bbox[0]) + 34)
    canvas = _composite_shapes(
        canvas,
        lambda d: d.rounded_rectangle(
            [54, 128, 54 + comp_w, 166],
            radius=10,
            fill=(255, 255, 255, 24),
            outline=(255, 255, 255, 60),
            width=1,
        ),
    )
    ImageDraw.Draw(canvas).text((71, 137), comp_label, font=comp_font, fill=accent_text_color)

    # 3. Grand titre du match (auto-ajusté pour ne jamais couper ni coller la sous-ligne).
    draw = ImageDraw.Draw(canvas)
    headline_font = _fit_headline_font(draw, fixture_title, max_width=700, start_size=56, min_size=34)
    headline_lines = _wrap_text(draw, fixture_title, headline_font, max_width=700, max_lines=2)
    cursor_y = 190
    for line in headline_lines:
        draw.text((54, cursor_y), line, font=headline_font, fill=(255, 255, 255, 255))
        line_bbox = draw.textbbox((0, 0), line, font=headline_font)
        cursor_y += (line_bbox[3] - line_bbox[1]) + 18

    meta_font = _load_font(20, bold=False)
    kickoff_clean = (
        kickoff_raw.replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC")[:20]
        if kickoff_raw
        else ("TBD" if is_en else "À confirmer")
    )
    subline = f"{kickoff_clean}   ·   {brief.target_segment}"
    draw.text((54, cursor_y + 10), subline[:76], font=meta_font, fill=(209, 213, 219, 255))

    # 4. Cartes cotes 1 / X / 2 (vraie transparence verre fumé).
    odds_y = 200
    odd_card_w = 104
    odd_card_h = 98
    odd_gap = 12
    odds_start_x = POSTER_WIDTH - 56 - (odd_card_w * 3 + odd_gap * 2)
    odd_label_font = _load_font(15, bold=True)
    odd_value_font = _load_font(28, bold=True)
    odds_caption_font = _load_font(13, bold=True)

    odd_entries = [("1", odds_map.get("1")), ("X", odds_map.get("X")), ("2", odds_map.get("2"))]

    def _draw_odd_cards(od: ImageDraw.ImageDraw) -> None:
        for idx in range(3):
            x0 = odds_start_x + idx * (odd_card_w + odd_gap)
            is_highlight = idx == 0
            card_fill = (*accent_rgb, 240) if is_highlight else (255, 255, 255, 22)
            card_outline = (*accent_rgb, 255) if is_highlight else (255, 255, 255, 78)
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
        "OFFICIAL ODDS (1 / X / 2)" if is_en else "COTES OFFICIELLES (1 / X / 2)",
        font=odds_caption_font,
        fill=(226, 232, 240, 230),
    )
    for idx, (label, val) in enumerate(odd_entries):
        x0 = odds_start_x + idx * (odd_card_w + odd_gap)
        lbl_bbox = draw.textbbox((0, 0), label, font=odd_label_font)
        lbl_w = lbl_bbox[2] - lbl_bbox[0]
        draw.text((x0 + (odd_card_w - lbl_w) // 2, odds_y + 16), label, font=odd_label_font, fill=(255, 255, 255, 225))
        formatted_val = f"{float(val):.2f}" if isinstance(val, (int, float)) else "—"
        val_bbox = draw.textbbox((0, 0), formatted_val, font=odd_value_font)
        val_w = val_bbox[2] - val_bbox[0]
        draw.text((x0 + (odd_card_w - val_w) // 2, odds_y + 46), formatted_val, font=odd_value_font, fill=(255, 255, 255, 255))

    # 5. Encadré Offre / Levier marketing (vraie carte verre fumé sombre très lisible).
    card_top = max(cursor_y + 62, 368)
    card_bottom = 550
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rounded_rectangle(
                [54, card_top, POSTER_WIDTH - 56, card_bottom],
                radius=20,
                fill=(10, 12, 18, 168),
                outline=(255, 255, 255, 62),
                width=2,
            ),
            d.rounded_rectangle([54, card_top + 12, 62, card_bottom - 12], radius=4, fill=(*accent_rgb, 255)),
        ),
    )

    draw = ImageDraw.Draw(canvas)
    offer_kicker_font = _load_font(14, bold=True)
    offer_title_font = _load_font(29, bold=True)
    offer_sub_font = _load_font(20, bold=False)

    kicker_txt = "CAMPAIGN OFFER" if is_en else "OFFRE DE LA CAMPAGNE"
    draw.text((88, card_top + 24), kicker_txt, font=offer_kicker_font, fill=accent_text_color)

    lever_lines = _wrap_text(draw, brief.recommended_lever, offer_title_font, max_width=POSTER_WIDTH - 190, max_lines=1)
    if lever_lines:
        draw.text((88, card_top + 52), lever_lines[0], font=offer_title_font, fill=(255, 255, 255, 255))

    clean_promo = (promo_note or "").strip()
    hook_text = clean_promo or (lead_rec.campaign_hook if lead_rec else brief.campaign_objective)
    hook_lines = _wrap_text(draw, hook_text, offer_sub_font, max_width=POSTER_WIDTH - 190, max_lines=2)
    hy = card_top + 100
    for line in hook_lines:
        if hy + 24 > card_bottom - 10:
            break
        draw.text((88, hy), line, font=offer_sub_font, fill=(229, 231, 235, 255))
        hy += 28

    # 6. Pied de page : paiements locaux + URL propre + mention Jeu Responsable 18+.
    canvas = _composite_shapes(
        canvas,
        lambda d: (
            d.rectangle([0, 588, POSTER_WIDTH, POSTER_HEIGHT], fill=(8, 10, 14, 240)),
            d.line([(0, 588), (POSTER_WIDTH, 588)], fill=(*accent_rgb, 190), width=2),
        ),
    )
    draw = ImageDraw.Draw(canvas)
    footer_font = _load_font(17, bold=True)
    footer_muted = _load_font(16, bold=False)

    raw_payments = brand_meta.get("payment_methods")
    if isinstance(raw_payments, list) and raw_payments:
        payments_str = "  ·  ".join(str(p) for p in raw_payments[:4])
    else:
        payments_str = "  ·  ".join(brief.local_payment_integration[:3]) or (
            "Instant deposits" if is_en else "Dépôts instantanés"
        )
    draw.text((54, 620), payments_str[:58], font=footer_font, fill=(255, 255, 255, 240))

    raw_domain = str(brand_meta.get("domain") or "").strip()
    site_label = raw_domain if (raw_domain and not raw_domain.endswith(".local")) else brand_name
    site_bbox = draw.textbbox((0, 0), site_label, font=footer_font)
    site_w = site_bbox[2] - site_bbox[0]
    draw.text(((POSTER_WIDTH - site_w) // 2, 620), site_label, font=footer_font, fill=accent_text_color)

    rg_label = "18+ · Responsible Gaming" if is_en else "18+ · Jeu Responsable"
    rg_bbox = draw.textbbox((0, 0), rg_label, font=footer_muted)
    rg_w = rg_bbox[2] - rg_bbox[0]
    draw.text((POSTER_WIDTH - 54 - rg_w, 621), rg_label, font=footer_muted, fill=(209, 213, 219, 225))

    canvas.convert("RGB").save(output_path, "PNG", optimize=True)
    return output_path
