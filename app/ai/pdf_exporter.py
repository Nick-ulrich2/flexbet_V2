"""Export PDF multi-marques des cahiers des charges stratégiques (ReportLab)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.ai.schemas import MarketingBriefV2

DRIVER_LABELS_FR: dict[str, str] = {
    "satisfaction_score": "Score de satisfaction",
    "days_since_last_activity": "Jours sans activité",
    "engagement_intensity_hrs": "Temps de jeu récent",
    "payment_failure_rate": "Taux d'échecs de paiement",
    "payment_failures": "Échecs de paiement",
    "primary_device": "Appareil utilisé",
    "inactivity_to_tenure_ratio": "Inactivité relative",
    "region": "Zone géographique",
    "acquisition_channel": "Canal d'acquisition",
    "time_on_site_mins": "Durée des sessions",
    "bets_placed_total": "Nombre de paris",
    "avg_bet_amount_usd": "Montant moyen par pari",
    "payment_method": "Moyen de paiement",
}

DRIVER_LABELS_EN: dict[str, str] = {
    "satisfaction_score": "Satisfaction score",
    "days_since_last_activity": "Days without activity",
    "engagement_intensity_hrs": "Recent play time",
    "payment_failure_rate": "Payment failure rate",
    "payment_failures": "Payment failures",
    "primary_device": "Device used",
    "inactivity_to_tenure_ratio": "Relative inactivity",
    "region": "Geographic area",
    "acquisition_channel": "Acquisition channel",
    "time_on_site_mins": "Session duration",
    "bets_placed_total": "Number of bets",
    "avg_bet_amount_usd": "Average bet amount",
    "payment_method": "Payment method",
}


def format_driver_labels(drivers: list[str] | None, limit: int = 3, lang: str = "fr") -> str:
    """Convertit les noms techniques des indicateurs ML en libellés FR/EN clairs."""
    is_en = str(lang or "fr").lower() == "en"
    if not drivers:
        return "Inactivity, Satisfaction, Payment failures" if is_en else "Inactivité, Satisfaction, Échecs de paiement"
    mapping = DRIVER_LABELS_EN if is_en else DRIVER_LABELS_FR
    labels = [mapping.get(d, d.replace("_", " ")) for d in drivers[:limit]]
    return ", ".join(labels)


def export_brief_to_pdf(
    brief: MarketingBriefV2,
    output_path: Path,
    brand_meta: dict[str, Any],
    kpi_meta: dict[str, Any] | None = None,
) -> Path:
    """Génère un cahier des charges PDF A4 aux couleurs dynamiques de la marque."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    primary = colors.HexColor(brand_meta.get("primary_color") or "#B10036")
    secondary = colors.HexColor(brand_meta.get("secondary_color") or "#18181B")
    brand_name = str(brand_meta.get("name") or brief.brand_name)
    currency = str(brand_meta.get("currency") or "USD")
    domain = str(brand_meta.get("domain") or "")
    logo_rel = str(brand_meta.get("logo_path") or "")

    project_root = Path(__file__).resolve().parents[2]
    logo_file = (project_root / logo_rel) if logo_rel else None
    kora_light = project_root / "assets" / "brands" / "kora_light.png"
    # L'en-tête PDF est sombre (#18181B) : utiliser la variante blanche + R rouge pour un contraste net.
    if logo_file is not None and logo_file.name.lower() in ("kora.png", "kora_pdf.png") and kora_light.exists():
        logo_file = kora_light

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "FlexTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=primary,
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "FlexH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=15,
        textColor=secondary,
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "FlexBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=4,
    )
    sms_style = ParagraphStyle(
        "FlexSms",
        parent=body_style,
        fontName="Helvetica-Bold",
        backColor=colors.HexColor("#FDF2F5"),
        borderColor=primary,
        borderWidth=1,
        borderPadding=8,
    )

    kpi = kpi_meta or {}
    is_en = str(kpi.get("language", "fr")).lower() == "en"

    def _draw_page_chrome(canv, doc) -> None:
        canv.saveState()
        w, h = A4
        canv.setFillColor(secondary)
        canv.rect(0, h - 1.5 * cm, w, 1.5 * cm, stroke=0, fill=1)
        canv.setFillColor(primary)
        canv.rect(0, h - 1.62 * cm, w, 0.12 * cm, stroke=0, fill=1)
        if logo_file and logo_file.exists():
            try:
                canv.drawImage(
                    str(logo_file),
                    1.5 * cm,
                    h - 1.3 * cm,
                    width=3.2 * cm,
                    height=0.95 * cm,
                    preserveAspectRatio=True,
                    mask="auto",
                )
            except OSError:
                pass
        canv.setFillColor(colors.white)
        canv.setFont("Helvetica-Bold", 10)
        header_label = (
            f"{brand_name} ({domain}) · {currency}"
            if domain and not domain.endswith(".local")
            else f"{brand_name} · {currency}"
        )
        canv.drawRightString(w - 1.5 * cm, h - 0.95 * cm, header_label)

        canv.setFillColor(colors.HexColor("#64748B"))
        canv.setFont("Helvetica", 8)
        footer_text = (
            f"{brand_name} — CRM & ML Decision Support (RG Excluded)"
            if is_en
            else f"{brand_name} — Aide à la décision CRM & ML (Hors RG)"
        )
        canv.drawString(1.5 * cm, 1.0 * cm, footer_text)
        canv.drawRightString(w - 1.5 * cm, 1.0 * cm, f"Page {doc.page}")
        canv.restoreState()

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=1.6 * cm,
        rightMargin=1.6 * cm,
        topMargin=2.2 * cm,
        bottomMargin=1.8 * cm,
        title=brief.brief_title,
    )

    story: list[Any] = [
        Paragraph(escape(brief.brief_title), title_style),
        Paragraph(
            (
                f"<b>Segment:</b> {escape(brief.target_segment)} &nbsp;|&nbsp; "
                f"<b>Lever:</b> {escape(brief.recommended_lever)}"
                if is_en
                else f"<b>Segment :</b> {escape(brief.target_segment)} &nbsp;|&nbsp; "
                f"<b>Levier :</b> {escape(brief.recommended_lever)}"
            ),
            body_style,
        ),
        Spacer(1, 6),
    ]

    top_drivers = format_driver_labels(kpi.get("top_drivers"), lang="en" if is_en else "fr")
    summary_rows = (
        [
            ["Targeted players to contact", f"{brief.eligible_critical_players} players"],
            ["Responsible Gambling (RG) excluded", f"{brief.responsible_gambling_excluded_count} players (protected)"],
            ["Top 3 churn drivers", top_drivers],
        ]
        if is_en
        else [
            ["Joueurs ciblés à contacter", f"{brief.eligible_critical_players} joueurs"],
            ["Exclus Jeu Responsable (RG)", f"{brief.responsible_gambling_excluded_count} joueurs (protégés)"],
            ["Top 3 facteurs de départ", top_drivers],
        ]
    )
    tbl = Table(summary_rows, colWidths=[6.5 * cm, 11.2 * cm])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8FAFC")),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#0F172A")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend([tbl, Spacer(1, 8)])

    story.append(Paragraph("1. Strategic objective" if is_en else "1. Objectif stratégique", h2_style))
    story.append(Paragraph(escape(brief.campaign_objective), body_style))

    def _add_bullets(heading: str, items: list[str]) -> None:
        story.append(Paragraph(heading, h2_style))
        for item in items:
            story.append(Paragraph(f"• {escape(item)}", body_style))

    _add_bullets("2. Recommended mechanics" if is_en else "2. Mécaniques recommandées", brief.mechanics)
    _add_bullets("3. Local payment integration" if is_en else "3. Intégration paiements locaux", brief.local_payment_integration)
    _add_bullets("4. CRM operational instructions" if is_en else "4. Instructions opérationnelles CRM", brief.operational_instructions)

    story.append(Paragraph("5. Featured sports matches (Legal feed)" if is_en else "5. Affiches sportives sélectionnées (Flux légal)", h2_style))
    match_rows = [
        ["Match", "Competition", "Kickoff UTC", "Odds angle"]
        if is_en
        else ["Match", "Compétition", "Coup d'envoi UTC", "Angle cotes"]
    ]
    for m in brief.featured_matches:
        match_rows.append([m.match_label, m.competition, m.kickoff_time_utc, m.suggested_odds_angle])
    m_tbl = Table(match_rows, colWidths=[5.0 * cm, 3.8 * cm, 4.0 * cm, 4.9 * cm])
    m_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), secondary),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.2),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([m_tbl, Spacer(1, 8)])

    story.append(Paragraph("6. Adaptable SMS template for marketers" if is_en else "6. SMS standard adaptable par le marketeur", h2_style))
    story.append(Paragraph(escape(brief.sms_draft.sms_text), sms_style))
    story.append(
        Paragraph(
            (
                f"<i>Included link: {escape(brief.sms_draft.target_url)} | "
                f"Promo note: {escape(brief.sms_draft.promo_placeholder_note)}</i>"
                if is_en
                else f"<i>Lien inclus : {escape(brief.sms_draft.target_url)} | "
                f"Note promo : {escape(brief.sms_draft.promo_placeholder_note)}</i>"
            ),
            body_style,
        )
    )

    _add_bullets("7. Responsible Gambling & Guardrails" if is_en else "7. Conformité Jeu Responsable & Garde-fous", brief.compliance_guardrails)
    story.append(Paragraph("8. KPIs & Tracking" if is_en else "8. KPIs & Suivi", h2_style))
    story.append(
        Paragraph(
            (
                f"<b>Primary metric:</b> {escape(brief.kpis.primary_metric)} "
                f"(Horizon: {brief.kpis.target_horizon_days} days)"
                if is_en
                else f"<b>Indicateur principal :</b> {escape(brief.kpis.primary_metric)} "
                f"(Horizon : {brief.kpis.target_horizon_days} jours)"
            ),
            body_style,
        )
    )
    for crit in brief.kpis.success_criteria:
        story.append(Paragraph(f"• {escape(crit)}", body_style))

    doc.build(story, onFirstPage=_draw_page_chrome, onLaterPages=_draw_page_chrome)
    return output_path
