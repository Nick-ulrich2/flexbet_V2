"""Moteur d'affiches publicitaires niveau agence (HTML/CSS + Playwright + Anton Sports Display).

Conçu d'après les retours précis utilisateur :
1. **Zéro fond flou / pâle** : photo sportive nette, contrastée et vibrante (`brightness(0.86) contrast(1.15) saturate(1.24)`),
   avec uniquement des dégradés ciblés aux zones de texte (le stade respire vraiment).
2. **Typographie sportive expressive** : police condensée athlétique **`Anton`** embarquée en base64
   depuis `assets/fonts/Anton-Regular.ttf` (repli `Impact`, `Bahnschrift Condensed`, `Agency FB`).
3. **Marque blanche propre sans pilule noire** : wordmark typographique flottant avec barre d'accent
   inclinée aux couleurs de la plateforme partenaire (ou son vrai logo PNG s'il est configuré).
4. **Logo de compétition plein format + horaire broadcast ultra-lisible** (fini le petit rond
   blanc dans une pilule rouge et fini la date rose pâle illisible).
5. **CTA ouvert intégré directement au flyer** (sans boîte noire de modale qui casse l'affiche),
   très visible et mentionnant explicitement le nom de la plateforme partenaire.
6. **Fonds IA Gemini Image optionnels** avec cooldown 1h automatique sur erreur 429 Free Tier.
"""

from __future__ import annotations

import base64
import html
import io
import json
import logging
import re
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from google import genai
from google.genai import types
from PIL import Image
from playwright.sync_api import sync_playwright

from app.ai.schemas import MarketingBriefV2
from app.core.config import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger(__name__)

AgencyLayout = Literal[
    "agency_gameweek_slate",
    "agency_banner_crest",
    "agency_broadcast_wide",
    "agency_clash_square",
]

AGENCY_LAYOUT_DIMENSIONS: dict[AgencyLayout, tuple[int, int]] = {
    "agency_gameweek_slate": (1080, 1350),
    "agency_banner_crest": (1080, 1350),
    "agency_broadcast_wide": (1280, 720),
    "agency_clash_square": (1080, 1080),
}

_LEGACY_TO_AGENCY_LAYOUT: dict[str, AgencyLayout] = {
    "gameweek_slate": "agency_gameweek_slate",
    "agency_gameweek_slate": "agency_gameweek_slate",
    "banner_crest": "agency_banner_crest",
    "center_hero": "agency_banner_crest",
    "agency_banner_crest": "agency_banner_crest",
    "stadium_hero": "agency_broadcast_wide",
    "matchday_stadium": "agency_broadcast_wide",
    "agency_broadcast_wide": "agency_broadcast_wide",
    "diagonal_clash": "agency_clash_square",
    "diagonal_split": "agency_clash_square",
    "vertical_split": "agency_clash_square",
    "diagonal_split_reverse": "agency_clash_square",
    "live_electric": "agency_clash_square",
    "agency_clash_square": "agency_clash_square",
}

_SYSTEM_BROWSER_CANDIDATES: tuple[str, ...] = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

_IMAGE_MODELS: tuple[str, ...] = (
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-lite-image",
    "gemini-2.5-flash-image",
)

DEFAULT_AI_BACKDROP_CACHE_DIR = PROJECT_ROOT / "data" / "cache" / "ai_backdrops"
_FONTS_DIR = PROJECT_ROOT / "assets" / "fonts"
_RECENT_AI_FILE = "_recent_ai_ids.json"
_QUOTA_COOLDOWN_FILE = "_quota_cooldown.json"
_QUOTA_COOLDOWN_SECONDS = 3600.0
_MAX_CACHED_AI_BACKDROPS = 60

_SPORT_SCENE_DESCRIPTIONS: dict[str, str] = {
    "football": "dramatic European football stadium at night seen from wide elevated angle, vibrant emerald pitch, sweeping floodlights",
    "american_football": "epic American football stadium under night floodlights, dramatic light beams cutting through subtle mist",
    "basketball": "modern indoor basketball arena at night, glossy hardwood reflections, dramatic overhead spotlights",
    "combat": "dramatic championship boxing arena, crisp overhead spotlight beams cutting through light haze",
    "hockey": "sleek ice hockey arena under bright overhead spot beams, glistening ice reflections",
    "rugby": "grand rugby stadium under night lights, vibrant glowing turf and atmospheric stadium mist",
    "handball": "modern indoor championship handball arena, sleek court reflections and dramatic lighting",
    "cricket": "grand floodlit cricket stadium at twilight, lush manicured circular outfield seen from a wide high angle",
    "tennis": "premium championship tennis court under dramatic night floodlights",
    "baseball": "iconic floodlit baseball stadium at dusk, wide atmospheric field lights",
    "casino": "ultra-luxury dark editorial studio with vivid golden bokeh lights and crisp reflections",
    "vip": "prestigious championship arena bathed in warm gold and dramatic spotlight beams",
}

_FR_MONTHS = {
    1: "JANV.", 2: "FÉV.", 3: "MARS", 4: "AVR.", 5: "MAI", 6: "JUIN",
    7: "JUIL.", 8: "AOÛT", 9: "SEPT.", 10: "OCT.", 11: "NOV.", 12: "DÉC.",
}
_EN_MONTHS = {
    1: "JAN", 2: "FEB", 3: "MAR", 4: "APR", 5: "MAY", 6: "JUN",
    7: "JUL", 8: "AUG", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC",
}

_LAST_AGENCY_LAYOUT: str | None = None
_FONT_FACE_CACHE: str | None = None


def _build_embedded_font_css() -> str:
    """Charge la police sportive `Anton` en base64 si présente dans `assets/fonts/`."""
    global _FONT_FACE_CACHE
    if _FONT_FACE_CACHE is not None:
        return _FONT_FACE_CACHE
    rules: list[str] = []
    anton = _FONTS_DIR / "Anton-Regular.ttf"
    if anton.exists():
        b64 = base64.b64encode(anton.read_bytes()).decode("ascii")
        rules.append(
            f"@font-face {{ font-family: 'KoraDisplay'; src: url('data:font/ttf;base64,{b64}') format('truetype'); font-weight: 400 900; font-style: normal; }}"
        )
    _FONT_FACE_CACHE = "\n".join(rules)
    return _FONT_FACE_CACHE


def resolve_agency_layout(
    layout_override: str | None,
    multi_match_count: int,
    is_live: bool,
    theme_name: str,
) -> AgencyLayout:
    global _LAST_AGENCY_LAYOUT
    if layout_override:
        mapped = _LEGACY_TO_AGENCY_LAYOUT.get(layout_override.strip().lower())
        if mapped:
            _LAST_AGENCY_LAYOUT = mapped
            return mapped

    candidates: list[AgencyLayout] = [
        "agency_banner_crest",
        "agency_broadcast_wide",
        "agency_clash_square",
    ]
    if multi_match_count >= 2 and not is_live and theme_name not in ("casino", "vip"):
        candidates.insert(0, "agency_gameweek_slate")
    pool = [c for c in candidates if c != _LAST_AGENCY_LAYOUT] or candidates
    chosen = secrets.choice(pool)
    _LAST_AGENCY_LAYOUT = chosen
    return chosen


def _normalize_hex(raw: str | None, fallback: str) -> str:
    s = str(raw or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return f"#{s.upper()}"
    return fallback


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{max(0, min(255, rgb[0])):02X}{max(0, min(255, rgb[1])):02X}{max(0, min(255, rgb[2])):02X}"


def _luminance(rgb: tuple[int, int, int]) -> float:
    def _ch(v: int) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    return 0.2126 * _ch(rgb[0]) + 0.7152 * _ch(rgb[1]) + 0.0722 * _ch(rgb[2])


def _darken(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return (
        max(6, int(rgb[0] * factor)),
        max(8, int(rgb[1] * factor)),
        max(12, int(rgb[2] * factor)),
    )


def _lighten(rgb: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return (
        min(255, int(rgb[0] + (255 - rgb[0]) * amount)),
        min(255, int(rgb[1] + (255 - rgb[1]) * amount)),
        min(255, int(rgb[2] + (255 - rgb[2]) * amount)),
    )


def _build_brand_tokens(brand_meta: dict[str, Any]) -> dict[str, str]:
    """Calcule la charte CSS 100 % dynamique à partir de la plateforme partenaire."""
    primary_hex = _normalize_hex(brand_meta.get("primary_color"), "#B10036")
    primary_rgb = _hex_to_rgb(primary_hex)

    raw_secondary = _normalize_hex(brand_meta.get("secondary_color"), "#0B0F19")
    secondary_rgb = _hex_to_rgb(raw_secondary)
    if _luminance(secondary_rgb) > 0.25:
        bg_base_rgb = _darken(primary_rgb, 0.14)
    else:
        bg_base_rgb = (
            min(255, int(secondary_rgb[0] * 0.72 + primary_rgb[0] * 0.12)),
            min(255, int(secondary_rgb[1] * 0.72 + primary_rgb[1] * 0.12)),
            min(255, int(secondary_rgb[2] * 0.72 + primary_rgb[2] * 0.12)),
        )

    raw_accent = brand_meta.get("accent_color")
    if raw_accent and re.fullmatch(r"#?[0-9a-fA-F]{6}", str(raw_accent).strip()):
        accent_hex = _normalize_hex(str(raw_accent), "#F5C451")
        accent_rgb = _hex_to_rgb(accent_hex)
    else:
        accent_rgb = (245, 204, 72)
        accent_hex = _rgb_to_hex(accent_rgb)

    primary_dark_hex = _rgb_to_hex(_darken(primary_rgb, 0.70))
    primary_bright_hex = _rgb_to_hex(_lighten(primary_rgb, 0.18))
    on_primary = "#0B1120" if _luminance(primary_rgb) > 0.45 else "#FFFFFF"

    return {
        "primary": primary_hex,
        "primary_rgb": f"{primary_rgb[0]}, {primary_rgb[1]}, {primary_rgb[2]}",
        "primary_dark": primary_dark_hex,
        "primary_bright": primary_bright_hex,
        "on_primary": on_primary,
        "accent": accent_hex,
        "accent_rgb": f"{accent_rgb[0]}, {accent_rgb[1]}, {accent_rgb[2]}",
        "bg_base": _rgb_to_hex(bg_base_rgb),
        "bg_deep": _rgb_to_hex(_darken(bg_base_rgb, 0.45)),
    }


def _pil_to_data_uri(img: Image.Image, fmt: str = "PNG") -> str:
    buf = io.BytesIO()
    if fmt.upper() == "JPEG":
        img.convert("RGB").save(buf, format="JPEG", quality=90, optimize=True)
        mime = "image/jpeg"
    else:
        img.convert("RGBA").save(buf, format="PNG", optimize=True)
        mime = "image/png"
    return f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def _file_to_data_uri(path: Path) -> str:
    suffix = path.suffix.lower()
    mime = "image/jpeg" if suffix in (".jpg", ".jpeg") else ("image/webp" if suffix == ".webp" else "image/png")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _find_browser_executable() -> str | None:
    for candidate in _SYSTEM_BROWSER_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def _load_recent_ai_files(cache_dir: Path) -> list[str]:
    p = cache_dir / _RECENT_AI_FILE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x) for x in data[-20:]]
    except (OSError, ValueError):
        pass
    return []


def _record_recent_ai_file(cache_dir: Path, filename: str) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        recent = [x for x in _load_recent_ai_files(cache_dir) if x != filename]
        recent.append(filename)
        (cache_dir / _RECENT_AI_FILE).write_text(json.dumps(recent[-20:], ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _prune_ai_cache(cache_dir: Path) -> None:
    try:
        files = sorted(
            (p for p in cache_dir.glob("*.png") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in files[_MAX_CACHED_AI_BACKDROPS:]:
            stale.unlink(missing_ok=True)
    except OSError:
        pass


def generate_ai_sport_backdrop(
    theme_name: str,
    primary_hex: str,
    target_size: tuple[int, int],
    settings: Settings,
    cache_dir: Path | None = None,
) -> Path | None:
    """Génère un fond atmosphérique net via Gemini Image (cooldown rapide 1h si 429)."""
    resolved_cache = cache_dir or DEFAULT_AI_BACKDROP_CACHE_DIR
    api_key = (settings.gemini_api_key or "").strip()

    w, h = target_size
    aspect_ratio = "16:9" if w > h else ("4:5" if h > w else "1:1")
    tag_ratio = aspect_ratio.replace(":", "x")
    color_tag = primary_hex.lstrip("#").lower()

    def _pick_cached() -> Path | None:
        if not resolved_cache.exists():
            return None
        matches = sorted(resolved_cache.glob(f"{theme_name}_{tag_ratio}_{color_tag}_*.png"))
        if not matches:
            matches = sorted(resolved_cache.glob(f"{theme_name}_{tag_ratio}_*.png"))
        if not matches:
            return None
        recent = set(_load_recent_ai_files(resolved_cache))
        fresh = [f for f in matches if f.name not in recent]
        chosen = secrets.choice(fresh or matches)
        _record_recent_ai_file(resolved_cache, chosen.name)
        return chosen

    if not api_key:
        return _pick_cached()

    cooldown_path = resolved_cache / _QUOTA_COOLDOWN_FILE
    if cooldown_path.exists():
        try:
            cd_data = json.loads(cooldown_path.read_text(encoding="utf-8"))
            if (time.time() - float(cd_data.get("ts", 0))) < _QUOTA_COOLDOWN_SECONDS:
                return _pick_cached()
        except (OSError, ValueError, TypeError):
            pass

    scene = _SPORT_SCENE_DESCRIPTIONS.get(theme_name, _SPORT_SCENE_DESCRIPTIONS["football"])
    prompt = (
        f"Ultra-sharp vibrant sports broadcast photography for a betting campaign poster. "
        f"Scene: {scene}. Subtle lighting accents matching {primary_hex}. Crisp focus, rich contrast, "
        f"no text, no letters, no numbers, no logos, no close-up faces or hands."
    )

    try:
        resolved_cache.mkdir(parents=True, exist_ok=True)
        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=20000))
        for model_name in _IMAGE_MODELS:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
                )
                candidates = getattr(response, "candidates", None) or []
                for cand in candidates:
                    parts = getattr(getattr(cand, "content", None), "parts", None) or []
                    for part in parts:
                        inline = getattr(part, "inline_data", None)
                        data = getattr(inline, "data", None) if inline is not None else None
                        if data:
                            raw_bytes = base64.b64decode(data) if isinstance(data, str) else bytes(data)
                            with Image.open(io.BytesIO(raw_bytes)) as loaded:
                                out_img = loaded.convert("RGB")
                                filename = f"{theme_name}_{tag_ratio}_{color_tag}_{int(time.time())}_{secrets.token_hex(2)}.png"
                                out_path = resolved_cache / filename
                                out_img.save(out_path, format="PNG", optimize=True)
                                _record_recent_ai_file(resolved_cache, filename)
                                _prune_ai_cache(resolved_cache)
                                logger.info("Fond Gemini Image généré avec %s -> %s", model_name, filename)
                                return out_path
            except Exception as model_exc:
                err_str = str(model_exc).upper()
                logger.warning("Gemini Image (%s) indisponible : %s", model_name, model_exc)
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    try:
                        cooldown_path.write_text(json.dumps({"ts": time.time(), "reason": "429"}), encoding="utf-8")
                    except OSError:
                        pass
                    break
                if "API_KEY" in err_str:
                    break
    except Exception as exc:
        logger.warning("Génération fond Gemini Image ignorée : %s", exc)

    return _pick_cached()


def _format_kickoff(kickoff_raw: str, is_en: bool) -> tuple[str, str]:
    """Retourne `(date_part, time_part)` pour un rendu broadcast net et expressif."""
    raw = (kickoff_raw or "").strip()
    if not raw or raw.upper() == "TBD":
        return "", ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        months = _EN_MONTHS if is_en else _FR_MONTHS
        return f"{dt.day:02d} {months.get(dt.month, f'{dt.month:02d}')}", f"{dt.strftime('%H:%M')} UTC"
    except ValueError:
        return raw[:10], raw[11:16]


def _enrich_cta_with_partner(
    headline: str,
    subline: str,
    cta: str,
    platform_label: str,
    is_en: bool,
) -> tuple[str, str, str]:
    plat = (platform_label or "").strip()
    if not plat:
        return headline, subline, cta

    sub_clean = (subline or "").strip()
    if plat.lower() not in sub_clean.lower():
        joiner = f" Exclusively on {plat}." if is_en else f" Exclusivement sur {plat}."
        sub_clean = (sub_clean.rstrip(".! ").strip() + "." + joiner).strip()

    cta_clean = (cta or ("BET NOW" if is_en else "PARIER MAINTENANT")).strip().upper()
    if plat.lower() not in cta_clean.lower():
        short_plat = plat.upper() if len(plat) <= 18 else plat[:17].upper().rstrip() + "."
        if "OFFRE" in cta_clean or "OFFER" in cta_clean:
            cta_clean = f"CLAIM ON {short_plat}" if is_en else f"OFFRE SUR {short_plat}"
        elif "LIVE" in cta_clean or "DIRECT" in cta_clean:
            cta_clean = f"BET LIVE ON {short_plat}" if is_en else f"PARIER EN DIRECT · {short_plat}"
        else:
            cta_clean = f"BET ON {short_plat}" if is_en else f"PARIER SUR {short_plat}"
    return headline, sub_clean, cta_clean


def _build_brand_header_html(brand_meta: dict[str, Any], platform_label: str) -> str:
    """Wordmark flottant épuré SANS pilule noire (ou vrai logo PNG si fourni par la plateforme)."""
    raw_logo = str(brand_meta.get("logo_path") or "").strip()
    if raw_logo:
        low_name = Path(raw_logo).name.lower()
        if "kora" not in low_name and "placeholder" not in low_name:
            resolved_p = Path(raw_logo) if Path(raw_logo).is_absolute() else (PROJECT_ROOT / raw_logo)
            if resolved_p.exists() and resolved_p.is_file():
                try:
                    uri = _file_to_data_uri(resolved_p)
                    return f'<div class="partner-logo-img"><img src="{uri}" alt="{html.escape(platform_label)}" /></div>'
                except OSError:
                    pass
    safe_name = html.escape(platform_label.upper()[:28])
    return (
        f'<div class="partner-mark">'
        f'  <span class="partner-slash"></span>'
        f'  <span class="partner-word">{safe_name}</span>'
        f'</div>'
    )


def _build_league_lockup_html(league_uri: str | None, competition: str) -> str:
    """Affiche le vrai logo de ligue plein format flottant + nom en capitale (sans pilule rouge)."""
    safe_comp = html.escape((competition or "SPORTS").upper())
    if league_uri:
        return (
            f'<div class="league-lockup">'
            f'  <img class="league-crest" src="{league_uri}" alt="" />'
            f'  <span class="league-divider"></span>'
            f'  <span class="league-name">{safe_comp}</span>'
            f'</div>'
        )
    return f'<div class="league-lockup"><span class="league-name solo">{safe_comp}</span></div>'


def _build_kickoff_html(date_part: str, time_part: str) -> str:
    """Ligne horaire broadcast nette, pure blanche/or, ultra-lisible."""
    if not date_part and not time_part:
        return ""
    sep = '<span class="ko-sep"></span>' if (date_part and time_part) else ""
    return (
        f'<div class="kickoff-bar">'
        f'  <span class="ko-wing"></span>'
        f'  <span class="ko-date">{html.escape(date_part)}</span>'
        f'  {sep}'
        f'  <span class="ko-time">{html.escape(time_part)}</span>'
        f'  <span class="ko-wing"></span>'
        f'</div>'
    )


def _build_odds_html(odds_map: dict[str, Any], compact: bool = False) -> str:
    has_draw = isinstance(odds_map.get("X"), (int, float))
    entries = [("1", odds_map.get("1")), ("X", odds_map.get("X")), ("2", odds_map.get("2"))] if has_draw else [("1", odds_map.get("1")), ("2", odds_map.get("2"))]
    cls = "odds-row compact" if compact else "odds-row"
    pills = []
    for idx, (label, val) in enumerate(entries):
        val_txt = f"{float(val):.2f}" if isinstance(val, (int, float)) else "—"
        hi = " primary" if idx == 0 else ""
        pills.append(
            f'<div class="odd-pill{hi}"><span class="odd-k">{html.escape(label)}</span><span class="odd-v">{html.escape(val_txt)}</span></div>'
        )
    return f'<div class="{cls}">{"".join(pills)}</div>'


def _build_footer_html(payments: list[str], platform_label: str, is_en: bool) -> str:
    pay_text = " · ".join(str(p) for p in payments[:4]) if payments else ("Instant payouts" if is_en else "Paiements instantanés")
    return (
        f'<footer class="footer">'
        f'  <div class="footer-pay">{html.escape(pay_text)}</div>'
        f'  <div class="footer-brand">{html.escape(platform_label.upper())}</div>'
        f'  <div class="age-badge">-18</div>'
        f'</footer>'
    )


def _build_open_cta_html(headline: str, subline: str, cta: str, platform_label: str) -> str:
    """CTA intégré directement au flyer (zéro boîte modale sombre lourde)."""
    return (
        f'<section class="cta-open">'
        f'  <div class="cta-kicker"><span class="kicker-dot"></span>{html.escape(platform_label.upper())}</div>'
        f'  <h2 class="cta-headline">{html.escape(headline)}</h2>'
        f'  <p class="cta-subline">{html.escape(subline)}</p>'
        f'  <div class="cta-btn"><span>{html.escape(cta)}</span><span class="cta-arrow">&#x276F;</span></div>'
        f'</section>'
    )


def _render_agency_html(
    layout: AgencyLayout,
    width: int,
    height: int,
    tokens: dict[str, str],
    bg_uri: str | None,
    brand_html: str,
    platform_label: str,
    competition: str,
    league_uri: str | None,
    kickoff_date: str,
    kickoff_time: str,
    team_a: str,
    team_b: str,
    badge_a_uri: str | None,
    badge_b_uri: str | None,
    odds_map: dict[str, Any],
    slate_entries: list[dict[str, Any]],
    headline: str,
    subline: str,
    cta: str,
    payments: list[str],
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_en: bool,
) -> str:
    embedded_fonts = _build_embedded_font_css()
    # Photo NETTE, RICHE, CONTRASTÉE — zéro flou et zéro voile laiteux !
    bg_layer_html = (
        f'<div class="bg-image" style="background-image:url(\'{bg_uri}\');"></div>'
        if bg_uri
        else ""
    )

    score_txt = ""
    if is_live and live_score and live_score.get("home") is not None and live_score.get("away") is not None:
        score_txt = f" {live_score['home']}-{live_score['away']}"
    live_pill_html = (
        f'<div class="live-pill"><span class="live-dot"></span>{"LIVE" if is_en else "EN DIRECT"}{html.escape(score_txt)}</div>'
        if is_live
        else ""
    )

    league_html = _build_league_lockup_html(league_uri, competition)
    kickoff_html = _build_kickoff_html(kickoff_date, kickoff_time)
    safe_a = html.escape(team_a.upper())
    safe_b = html.escape(team_b.upper())
    has_both = bool(badge_a_uri and badge_b_uri)
    footer_html = _build_footer_html(payments, platform_label, is_en)
    cta_html = _build_open_cta_html(headline, subline, cta, platform_label)
    matchday_label = ("LIVE MATCH" if is_live else "MATCH DAY") if is_en else ("MATCH EN DIRECT" if is_live else "JOUR DE MATCH")

    if layout == "agency_gameweek_slate":
        cards_html = []
        for entry in slate_entries[:3]:
            ea = html.escape(str(entry["team_a"]).upper())
            eb = html.escape(str(entry["team_b"]).upper())
            ua = entry.get("badge_a_uri")
            ub = entry.get("badge_b_uri")
            both_row = bool(ua and ub)
            odds_h = _build_odds_html(entry.get("odds") or {}, compact=True)
            if both_row:
                row_inner = (
                    f'<div class="gw-team left"><div class="crest-wrap sm"><img src="{ua}" alt="" /></div><span>{ea}</span></div>'
                    f'<div class="vs-circle sm">VS</div>'
                    f'<div class="gw-team right"><span>{eb}</span><div class="crest-wrap sm"><img src="{ub}" alt="" /></div></div>'
                )
            else:
                row_inner = (
                    f'<div class="gw-team solo"><span>{ea}</span></div>'
                    f'<div class="vs-circle sm">VS</div>'
                    f'<div class="gw-team solo"><span>{eb}</span></div>'
                )
            cards_html.append(f'<div class="gw-card"><div class="gw-top">{row_inner}</div>{odds_h}</div>')

        title_gw = "TOP FIXTURES" if is_en else "AFFICHE DE LA JOURNÉE"
        body_html = f"""
        <main class="layout-slate">
          <div class="top-bar">{brand_html}{live_pill_html}</div>
          <header class="slate-header">
            {league_html}
            <h1 class="display-xl">{title_gw}</h1>
          </header>
          <section class="gw-stack">{"".join(cards_html)}</section>
          {cta_html}
        </main>
        {footer_html}
        """
    elif layout == "agency_banner_crest":
        league_crest_big = f'<img class="pennant-league" src="{league_uri}" alt="" />' if league_uri else ""
        if has_both:
            matchup_html = f"""
            <div class="crest-arena">
              <div class="crest-col">
                <div class="crest-wrap xl"><img src="{badge_a_uri}" alt="" /></div>
                <div class="team-label">{safe_a}</div>
              </div>
              <div class="vs-circle lg">VS</div>
              <div class="crest-col">
                <div class="crest-wrap xl"><img src="{badge_b_uri}" alt="" /></div>
                <div class="team-label">{safe_b}</div>
              </div>
            </div>
            """
        else:
            matchup_html = f"""
            <div class="typo-arena">
              <div class="team-xxl">{safe_a}</div>
              <div class="vs-circle md">VS</div>
              <div class="team-xxl">{safe_b}</div>
            </div>
            """
        body_html = f"""
        <main class="layout-banner">
          <div class="top-bar">{brand_html}{live_pill_html}</div>
          <div class="pennant-wrap">
            <div class="pennant">
              {league_crest_big}
              <div class="pennant-comp">{html.escape((competition or 'SPORTS').upper())}</div>
              <h1 class="pennant-title">{matchday_label}</h1>
              {kickoff_html}
            </div>
          </div>
          {matchup_html}
          <section class="scoreboard-strip">
            <div class="odds-cap">{"OFFICIAL ODDS" if is_en else "COTES OFFICIELLES"}</div>
            {_build_odds_html(odds_map)}
          </section>
          {cta_html}
        </main>
        {footer_html}
        """
    elif layout == "agency_broadcast_wide":
        if has_both:
            left_matchup = f"""
            <div class="wide-crests">
              <div class="crest-col">
                <div class="crest-wrap lg"><img src="{badge_a_uri}" alt="" /></div>
                <div class="team-label sm">{safe_a}</div>
              </div>
              <div class="vs-circle md">VS</div>
              <div class="crest-col">
                <div class="crest-wrap lg"><img src="{badge_b_uri}" alt="" /></div>
                <div class="team-label sm">{safe_b}</div>
              </div>
            </div>
            """
        else:
            left_matchup = f"""
            <div class="typo-arena wide">
              <div class="team-xxl wide">{safe_a}</div>
              <div class="vs-circle sm">VS</div>
              <div class="team-xxl wide">{safe_b}</div>
            </div>
            """
        body_html = f"""
        <main class="layout-wide">
          <div class="top-bar">{brand_html}{live_pill_html}</div>
          <div class="wide-grid">
            <div class="wide-left">
              {league_html}
              <h1 class="display-xl wide">{matchday_label}</h1>
              {left_matchup}
              {kickoff_html}
            </div>
            <div class="wide-right">
              <div class="broadcast-odds">
                <div class="odds-cap">{"OFFICIAL ODDS" if is_en else "COTES OFFICIELLES"}</div>
                {_build_odds_html(odds_map)}
              </div>
              {cta_html}
            </div>
          </div>
        </main>
        {footer_html}
        """
    else:  # agency_clash_square (1080x1080)
        if has_both:
            sq_matchup = f"""
            <div class="crest-arena sq">
              <div class="crest-col">
                <div class="crest-wrap lg"><img src="{badge_a_uri}" alt="" /></div>
                <div class="team-label lg">{safe_a}</div>
              </div>
              <div class="vs-circle md">VS</div>
              <div class="crest-col">
                <div class="crest-wrap lg"><img src="{badge_b_uri}" alt="" /></div>
                <div class="team-label lg">{safe_b}</div>
              </div>
            </div>
            """
        else:
            sq_matchup = f"""
            <div class="typo-arena sq">
              <div class="team-xxl">{safe_a}</div>
              <div class="vs-circle sm">VS</div>
              <div class="team-xxl">{safe_b}</div>
            </div>
            """
        body_html = f"""
        <main class="layout-square">
          <div class="top-bar">{brand_html}{live_pill_html}</div>
          <header class="sq-header">
            {league_html}
            <h1 class="display-xl sq">{matchday_label}</h1>
            {kickoff_html}
          </header>
          {sq_matchup}
          <section class="sq-odds">{_build_odds_html(odds_map)}</section>
          {cta_html}
        </main>
        {footer_html}
        """

    return f"""<!DOCTYPE html>
<html lang="{'en' if is_en else 'fr'}">
<head>
<meta charset="utf-8" />
<style>
  {embedded_fonts}
  :root {{
    --p: {tokens['primary']};
    --p-rgb: {tokens['primary_rgb']};
    --p-dark: {tokens['primary_dark']};
    --p-bright: {tokens['primary_bright']};
    --on-p: {tokens['on_primary']};
    --acc: {tokens['accent']};
    --acc-rgb: {tokens['accent_rgb']};
    --bg: {tokens['bg_base']};
    --bg-deep: {tokens['bg_deep']};
    --font-display: 'KoraDisplay', 'Impact', 'Bahnschrift Condensed', 'Agency FB', Arial, sans-serif;
    --font-body: 'Segoe UI', 'Bahnschrift', Arial, sans-serif;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {width}px; height: {height}px; overflow: hidden;
    background: var(--bg-deep);
    color: #FFFFFF;
    font-family: var(--font-body);
    position: relative;
  }}
  /* Photo NETTE, RICHE et VIBRANTE (zéro flou !) */
  .bg-image {{
    position: absolute; inset: 0; z-index: 0;
    background-size: cover; background-position: center;
    filter: brightness(0.84) contrast(1.16) saturate(1.24);
  }}
  /* Dégradé ciblé haut/bas pour contraste sans rendre la photo pâle ni laiteuse */
  .bg-scrim {{
    position: absolute; inset: 0; z-index: 1;
    background:
      radial-gradient(ellipse 75% 42% at 50% 45%, rgba(var(--p-rgb), 0.14) 0%, transparent 72%),
      linear-gradient(180deg, rgba(6,8,14,0.78) 0%, rgba(6,8,14,0.24) 36%, rgba(6,8,14,0.34) 60%, rgba(6,8,14,0.92) 88%, rgba(6,8,14,0.97) 100%);
  }}
  .bg-scrim.wide {{
    background:
      linear-gradient(90deg, rgba(6,8,14,0.28) 0%, rgba(6,8,14,0.18) 38%, rgba(6,8,14,0.72) 62%, rgba(6,8,14,0.90) 100%),
      linear-gradient(180deg, rgba(6,8,14,0.58) 0%, rgba(6,8,14,0.10) 40%, rgba(6,8,14,0.82) 100%);
  }}
  .top-bar {{
    position: relative; z-index: 4;
    display: flex; align-items: center; justify-content: space-between;
    width: 100%;
  }}
  /* Wordmark plateforme SANS pilule noire */
  .partner-mark {{
    display: inline-flex; align-items: center; gap: 11px;
    filter: drop-shadow(0 4px 12px rgba(0,0,0,0.8));
  }}
  .partner-slash {{
    width: 7px; height: 32px;
    background: linear-gradient(180deg, var(--acc), var(--p-bright));
    transform: skewX(-16deg);
    border-radius: 2px;
    box-shadow: 0 0 14px rgba(var(--p-rgb), 0.7);
  }}
  .partner-word {{
    font-family: var(--font-display);
    font-size: 30px; letter-spacing: 0.06em; color: #FFFFFF; line-height: 1;
  }}
  .partner-logo-img img {{
    max-height: 50px; max-width: 220px; object-fit: contain;
    filter: drop-shadow(0 4px 12px rgba(0,0,0,0.65));
  }}
  .live-pill {{
    display: inline-flex; align-items: center; gap: 9px;
    padding: 8px 20px; border-radius: 999px;
    background: #DC2626; color: #FFFFFF;
    font-family: var(--font-display); font-size: 20px; letter-spacing: 0.08em;
    box-shadow: 0 4px 18px rgba(220,38,38,0.65);
  }}
  .live-dot {{ width: 9px; height: 9px; border-radius: 50%; background: #FFFFFF; }}

  /* Lockup de compétition plein format (fini le petit rond blanc dans une pilule rouge !) */
  .league-lockup {{
    display: inline-flex; align-items: center; gap: 14px;
    filter: drop-shadow(0 6px 16px rgba(0,0,0,0.8));
  }}
  .league-crest {{
    width: 68px; height: 68px; object-fit: contain;
  }}
  .league-divider {{
    width: 3px; height: 34px; background: var(--acc); transform: skewX(-14deg);
  }}
  .league-name {{
    font-family: var(--font-display);
    font-size: 30px; letter-spacing: 0.1em; color: #FFFFFF; text-transform: uppercase;
  }}
  .league-name.solo {{
    border-bottom: 3px solid var(--acc); padding-bottom: 4px;
  }}

  /* Ligne horaire broadcast ultra-lisible blanc / or */
  .kickoff-bar {{
    display: inline-flex; align-items: center; gap: 14px; margin-top: 8px;
    filter: drop-shadow(0 4px 14px rgba(0,0,0,0.85));
  }}
  .ko-wing {{
    width: 36px; height: 3px;
    background: linear-gradient(90deg, transparent, var(--acc));
  }}
  .ko-wing:last-child {{
    background: linear-gradient(90deg, var(--acc), transparent);
  }}
  .ko-date {{
    font-family: var(--font-display); font-size: 28px; letter-spacing: 0.08em; color: #FFFFFF;
  }}
  .ko-sep {{
    width: 4px; height: 22px; background: var(--p-bright); transform: skewX(-14deg);
  }}
  .ko-time {{
    font-family: var(--font-display); font-size: 28px; letter-spacing: 0.08em; color: var(--acc);
  }}

  .display-xl {{
    font-family: var(--font-display);
    font-size: 88px; letter-spacing: 0.04em; line-height: 0.96;
    text-transform: uppercase; color: #FFFFFF;
    text-shadow: 0 8px 28px rgba(0,0,0,0.82), 0 2px 0 rgba(var(--p-rgb), 0.75);
  }}
  .display-xl.sq {{ font-size: 92px; margin-top: 6px; }}
  .display-xl.wide {{ font-size: 62px; margin: 4px 0 8px; }}

  .crest-wrap {{
    position: relative; display: flex; align-items: center; justify-content: center;
  }}
  .crest-wrap::before {{
    content: ''; position: absolute; inset: -10%; border-radius: 50%;
    background: radial-gradient(circle, rgba(255,255,255,0.22) 0%, rgba(var(--p-rgb),0.14) 45%, transparent 72%);
    pointer-events: none;
  }}
  .crest-wrap.xl {{ width: 210px; height: 210px; }}
  .crest-wrap.xl img {{ width: 190px; height: 190px; object-fit: contain; filter: drop-shadow(0 12px 24px rgba(0,0,0,0.75)); position: relative; z-index: 1; }}
  .crest-wrap.lg {{ width: 174px; height: 174px; }}
  .crest-wrap.lg img {{ width: 158px; height: 158px; object-fit: contain; filter: drop-shadow(0 10px 22px rgba(0,0,0,0.72)); position: relative; z-index: 1; }}
  .crest-wrap.sm {{ width: 82px; height: 82px; flex-shrink: 0; }}
  .crest-wrap.sm img {{ width: 72px; height: 72px; object-fit: contain; filter: drop-shadow(0 6px 14px rgba(0,0,0,0.65)); position: relative; z-index: 1; }}

  .vs-circle {{
    display: flex; align-items: center; justify-content: center; flex-shrink: 0;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--p-bright), var(--p));
    color: var(--on-p);
    font-family: var(--font-display); letter-spacing: 0.06em;
    border: 2px solid rgba(255,255,255,0.85);
    box-shadow: 0 8px 26px rgba(var(--p-rgb), 0.6);
  }}
  .vs-circle.lg {{ width: 76px; height: 76px; font-size: 32px; }}
  .vs-circle.md {{ width: 66px; height: 66px; font-size: 27px; }}
  .vs-circle.sm {{ width: 52px; height: 52px; font-size: 22px; }}

  .crest-col {{ display: flex; flex-direction: column; align-items: center; gap: 14px; flex: 1; min-width: 0; }}
  .team-label {{
    font-family: var(--font-display); font-size: 40px; letter-spacing: 0.04em;
    text-align: center; line-height: 1.02; color: #FFFFFF;
    text-shadow: 0 5px 18px rgba(0,0,0,0.88);
    max-width: 390px;
  }}
  .team-label.lg {{ font-size: 42px; }}
  .team-label.sm {{ font-size: 30px; max-width: 280px; }}
  .typo-arena {{ display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; width: 100%; }}
  .team-xxl {{
    font-family: var(--font-display); font-size: 58px; letter-spacing: 0.04em;
    text-align: center; line-height: 1.0; color: #FFFFFF;
    text-shadow: 0 8px 26px rgba(0,0,0,0.85);
  }}
  .team-xxl.wide {{ font-size: 46px; }}

  .odds-cap {{
    font-family: var(--font-display); font-size: 18px; letter-spacing: 0.16em;
    color: var(--acc); text-transform: uppercase; margin-bottom: 10px;
    text-align: center; text-shadow: 0 2px 10px rgba(0,0,0,0.8);
  }}
  .odds-row {{ display: flex; align-items: stretch; justify-content: center; gap: 14px; }}
  .odd-pill {{
    min-width: 132px; padding: 10px 20px; border-radius: 12px;
    background: rgba(255,255,255,0.97); color: #0B1120;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    box-shadow: 0 10px 24px rgba(0,0,0,0.42);
  }}
  .odd-pill.primary {{
    background: linear-gradient(135deg, var(--p-bright), var(--p));
    color: var(--on-p);
    box-shadow: 0 10px 26px rgba(var(--p-rgb), 0.55);
  }}
  .odd-k {{ font-size: 13px; font-weight: 900; opacity: 0.8; letter-spacing: 0.08em; }}
  .odd-v {{ font-family: var(--font-display); font-size: 36px; line-height: 1.05; }}
  .odds-row.compact .odd-pill {{ min-width: 112px; padding: 7px 14px; border-radius: 10px; }}
  .odds-row.compact .odd-k {{ font-size: 11px; }}
  .odds-row.compact .odd-v {{ font-size: 28px; }}

  /* CTA ouvert directement intégré au flyer (ZÉRO boîte noire de modale !) */
  .cta-open {{
    position: relative; width: 100%; padding: 8px 16px 4px;
    display: flex; flex-direction: column; align-items: center; text-align: center; gap: 8px;
  }}
  .cta-kicker {{
    display: inline-flex; align-items: center; gap: 9px;
    font-family: var(--font-display); font-size: 18px; letter-spacing: 0.16em;
    color: var(--acc); text-transform: uppercase;
    text-shadow: 0 2px 12px rgba(0,0,0,0.9);
  }}
  .kicker-dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--p-bright); }}
  .cta-headline {{
    font-family: var(--font-display); font-size: 42px; letter-spacing: 0.03em;
    color: #FFFFFF; text-transform: uppercase; line-height: 1.04;
    text-shadow: 0 6px 24px rgba(0,0,0,0.9);
  }}
  .cta-subline {{
    font-size: 20px; font-weight: 600; line-height: 1.3;
    color: rgba(255,255,255,0.96); max-width: 820px;
    text-shadow: 0 3px 16px rgba(0,0,0,0.9);
  }}
  .cta-btn {{
    margin-top: 8px;
    display: inline-flex; align-items: center; justify-content: center; gap: 14px;
    padding: 15px 42px; border-radius: 999px;
    background: linear-gradient(135deg, var(--p-bright), var(--p));
    color: var(--on-p);
    font-family: var(--font-display); font-size: 26px; letter-spacing: 0.07em; text-transform: uppercase;
    box-shadow: 0 12px 32px rgba(var(--p-rgb), 0.65), 0 0 0 2px rgba(255,255,255,0.28);
  }}
  .cta-arrow {{ font-size: 20px; }}

  .footer {{
    position: absolute; bottom: 0; left: 0; right: 0; height: 62px; z-index: 5;
    padding: 0 38px;
    background: rgba(5, 8, 14, 0.94);
    border-top: 2px solid rgba(var(--p-rgb), 0.65);
    display: flex; align-items: center; justify-content: space-between;
  }}
  .footer-pay {{ font-size: 14px; font-weight: 700; color: rgba(255,255,255,0.88); letter-spacing: 0.02em; }}
  .footer-brand {{ font-family: var(--font-display); font-size: 21px; color: #FFFFFF; letter-spacing: 0.08em; }}
  .age-badge {{
    width: 36px; height: 36px; border-radius: 50%;
    background: #DC2626; color: #FFFFFF; border: 2px solid #FFFFFF;
    display: flex; align-items: center; justify-content: center;
    font-size: 13px; font-weight: 900;
  }}

  /* Layout 1: Gameweek Slate (1080x1350) */
  .layout-slate {{
    position: relative; z-index: 3; height: calc(100% - 62px);
    padding: 32px 44px 30px;
    display: flex; flex-direction: column; justify-content: space-between; align-items: center;
  }}
  .slate-header {{ display: flex; flex-direction: column; align-items: center; gap: 8px; text-align: center; }}
  .gw-stack {{ width: 100%; display: flex; flex-direction: column; gap: 20px; }}
  .gw-card {{
    position: relative; width: 100%; padding: 18px 28px 16px;
    border-radius: 18px;
    background: rgba(8, 12, 20, 0.78);
    border: 1px solid rgba(255,255,255,0.18);
    backdrop-filter: blur(10px);
    box-shadow: 0 14px 30px rgba(0,0,0,0.52);
    display: flex; flex-direction: column; gap: 12px;
    overflow: hidden;
  }}
  .gw-card::before {{
    content: ''; position: absolute; left: 0; top: 14%; bottom: 14%; width: 6px;
    border-radius: 0 4px 4px 0;
    background: linear-gradient(180deg, var(--acc), var(--p));
  }}
  .gw-top {{ display: flex; align-items: center; justify-content: space-between; gap: 14px; }}
  .gw-team {{
    flex: 1; display: flex; align-items: center; gap: 16px; min-width: 0;
    font-family: var(--font-display); font-size: 34px; letter-spacing: 0.04em;
    color: #FFFFFF; line-height: 1.02;
  }}
  .gw-team.left {{ justify-content: flex-start; text-align: left; }}
  .gw-team.right {{ justify-content: flex-end; text-align: right; }}
  .gw-team.solo {{ justify-content: center; text-align: center; }}

  /* Layout 2: Banner Crest (1080x1350) — composition validée par l'utilisateur */
  .layout-banner {{
    position: relative; z-index: 3; height: calc(100% - 62px);
    padding: 0 44px 30px;
    display: flex; flex-direction: column; justify-content: space-between; align-items: center;
  }}
  .layout-banner .top-bar {{ position: absolute; top: 28px; left: 36px; right: 36px; width: auto; }}
  .pennant-wrap {{ width: 590px; margin: 0 auto; filter: drop-shadow(0 18px 34px rgba(0,0,0,0.68)); }}
  .pennant {{
    padding: 36px 34px 66px;
    background: linear-gradient(180deg, rgba(10,14,24,0.96) 0%, rgba(var(--p-rgb), 0.42) 100%);
    clip-path: polygon(0 0, 100% 0, 100% 80%, 50% 100%, 0 80%);
    border-top: 6px solid var(--p);
    display: flex; flex-direction: column; align-items: center; text-align: center;
  }}
  .pennant-league {{ width: 84px; height: 84px; object-fit: contain; margin-bottom: 8px; filter: drop-shadow(0 6px 14px rgba(0,0,0,0.5)); }}
  .pennant-comp {{ font-family: var(--font-display); font-size: 24px; letter-spacing: 0.14em; color: var(--acc); }}
  .pennant-title {{ font-family: var(--font-display); font-size: 76px; letter-spacing: 0.04em; color: #FFFFFF; line-height: 0.98; margin: 4px 0 8px; }}
  .crest-arena {{ width: 100%; display: flex; align-items: center; justify-content: space-around; gap: 18px; }}
  .scoreboard-strip {{
    width: 100%; padding: 14px 20px;
    display: flex; flex-direction: column; align-items: center;
  }}

  /* Layout 3: Broadcast Wide (1280x720) */
  .layout-wide {{
    position: relative; z-index: 3; height: calc(100% - 62px);
    padding: 26px 46px 24px;
    display: flex; flex-direction: column; gap: 10px;
  }}
  .wide-grid {{ flex: 1; display: grid; grid-template-columns: 1.15fr 0.95fr; gap: 36px; align-items: center; }}
  .wide-left {{ display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; text-align: center; }}
  .wide-crests {{ width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 14px; }}
  .wide-right {{ display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 22px; }}
  .broadcast-odds {{ width: 100%; }}
  .wide-right .cta-headline {{ font-size: 34px; }}
  .wide-right .cta-subline {{ font-size: 17px; }}
  .wide-right .cta-btn {{ font-size: 22px; padding: 13px 32px; }}

  /* Layout 4: Clash Square (1080x1080) */
  .layout-square {{
    position: relative; z-index: 3; height: calc(100% - 62px);
    padding: 30px 44px 26px;
    display: flex; flex-direction: column; justify-content: space-between; align-items: center;
  }}
  .sq-header {{ display: flex; flex-direction: column; align-items: center; text-align: center; gap: 4px; }}
  .sq-odds {{ width: 100%; }}
</style>
</head>
<body>
  {bg_layer_html}
  <div class="bg-scrim{' wide' if layout == 'agency_broadcast_wide' else ''}"></div>
  {body_html}
</body>
</html>"""


def render_html_to_png(html_doc: str, width: int, height: int, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    exec_path = _find_browser_executable()
    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.set_content(html_doc, wait_until="load")
            page.screenshot(path=str(output_path), full_page=False, type="png")
        finally:
            browser.close()
    return output_path


def export_agency_poster(
    *,
    brief: MarketingBriefV2,
    output_path: Path,
    brand_meta: dict[str, Any],
    competition: str,
    team_a: str,
    team_b: str,
    badge_a: Image.Image | None,
    badge_b: Image.Image | None,
    league_badge: Image.Image | None,
    slate_matches: list[dict[str, Any]],
    odds_map: dict[str, Any],
    kickoff_raw: str,
    headline: str,
    subline: str,
    cta: str,
    payments: list[str],
    platform_label: str,
    theme_name: str,
    is_live: bool,
    live_score: dict[str, Any] | None,
    is_en: bool,
    enable_ai_backdrop: bool,
    settings: Settings,
    layout_override: str | None = None,
    fallback_photo: Image.Image | None = None,
    ai_cache_dir: Path | None = None,
) -> Path:
    layout = resolve_agency_layout(layout_override, len(slate_matches), is_live, theme_name)
    width, height = AGENCY_LAYOUT_DIMENSIONS[layout]
    tokens = _build_brand_tokens(brand_meta)

    bg_uri: str | None = None
    if enable_ai_backdrop:
        ai_path = generate_ai_sport_backdrop(
            theme_name=theme_name,
            primary_hex=tokens["primary"],
            target_size=(width, height),
            settings=settings,
            cache_dir=ai_cache_dir,
        )
        if ai_path is not None and ai_path.exists():
            bg_uri = _file_to_data_uri(ai_path)
    if bg_uri is None and fallback_photo is not None:
        bg_uri = _pil_to_data_uri(fallback_photo, fmt="JPEG")

    headline_e, subline_e, cta_e = _enrich_cta_with_partner(headline, subline, cta, platform_label, is_en)
    brand_html = _build_brand_header_html(brand_meta, platform_label)
    league_uri = _pil_to_data_uri(league_badge) if league_badge is not None else None
    badge_a_uri = _pil_to_data_uri(badge_a) if badge_a is not None else None
    badge_b_uri = _pil_to_data_uri(badge_b) if badge_b is not None else None
    ko_date, ko_time = _format_kickoff(kickoff_raw, is_en)

    slate_entries: list[dict[str, Any]] = []
    for entry in slate_matches[:3]:
        ba = entry.get("badge_a")
        bb = entry.get("badge_b")
        slate_entries.append(
            {
                "team_a": entry.get("team_a") or team_a,
                "team_b": entry.get("team_b") or team_b,
                "badge_a_uri": _pil_to_data_uri(ba) if ba is not None else None,
                "badge_b_uri": _pil_to_data_uri(bb) if bb is not None else None,
                "odds": entry.get("odds") or {},
            }
        )
    if not slate_entries:
        slate_entries = [
            {
                "team_a": team_a,
                "team_b": team_b,
                "badge_a_uri": badge_a_uri,
                "badge_b_uri": badge_b_uri,
                "odds": odds_map,
            }
        ]

    html_doc = _render_agency_html(
        layout=layout,
        width=width,
        height=height,
        tokens=tokens,
        bg_uri=bg_uri,
        brand_html=brand_html,
        platform_label=platform_label,
        competition=competition,
        league_uri=league_uri,
        kickoff_date=ko_date,
        kickoff_time=ko_time,
        team_a=team_a,
        team_b=team_b,
        badge_a_uri=badge_a_uri,
        badge_b_uri=badge_b_uri,
        odds_map=odds_map,
        slate_entries=slate_entries,
        headline=headline_e,
        subline=subline_e,
        cta=cta_e,
        payments=payments,
        is_live=is_live,
        live_score=live_score,
        is_en=is_en,
    )
    return render_html_to_png(html_doc, width, height, output_path)
