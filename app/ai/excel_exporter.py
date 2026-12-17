"""Export Excel (.xlsx) des joueurs prioritaires hors Jeu Responsable (xlsxwriter)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import xlsxwriter

from app.ai.pdf_exporter import format_driver_labels


def _safe_excel_text(val: Any) -> str:
    """Neutralise l'injection de formules (=, +, -, @) à l'ouverture dans Excel."""
    text = str(val if val is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def export_targets_to_excel(
    targets: list[dict[str, Any]],
    output_path: Path,
    brand_meta: dict[str, Any],
    summary_stats: dict[str, Any],
) -> Path:
    """Crée un classeur Excel propre avec synthèse marque et liste de cibles éligibles."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    brand_name = str(brand_meta.get("name") or "Plateforme")
    currency = str(brand_meta.get("currency") or "USD")
    primary_hex = str(brand_meta.get("primary_color") or "#B10036")
    is_en = str(summary_stats.get("language", "fr")).lower() == "en"

    wb = xlsxwriter.Workbook(str(output_path))
    header_fmt = wb.add_format(
        {"bold": True, "bg_color": primary_hex, "font_color": "#FFFFFF", "border": 1}
    )
    title_fmt = wb.add_format({"bold": True, "font_size": 13, "font_color": primary_hex})
    label_fmt = wb.add_format({"bold": True, "bg_color": "#F8FAFC", "border": 1})
    cell_fmt = wb.add_format({"border": 1})
    money_fmt = wb.add_format({"border": 1, "num_format": "#,##0.00"})
    pct_fmt = wb.add_format({"border": 1, "num_format": "0.0"})

    # Onglet 1 : Résumé exécutif (FR/EN)
    ws_sum = wb.add_worksheet("Platform_Summary" if is_en else "Resume_Plateforme")
    ws_sum.set_column(0, 0, 40)
    ws_sum.set_column(1, 1, 36)
    ws_sum.write(
        0,
        0,
        f"Churn Targets Report — {brand_name}" if is_en else f"Rapport Cibles Churn — {brand_name}",
        title_fmt,
    )

    default_segment = "All segments" if is_en else "Tous profils"
    driver_summary = format_driver_labels(
        summary_stats.get("top_drivers"),
        lang="en" if is_en else "fr",
    )
    rows_summary = (
        [
            ("Platform", brand_name),
            ("Generation Date (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
            ("Target Segment", str(summary_stats.get("target_segment") or default_segment)),
            ("Exported Targeted Players (RG Excluded)", len(targets)),
            ("Protected Players Excluded (Responsible Gambling)", int(summary_stats.get("excluded_rg", 0))),
            ("Top 3 churn drivers", driver_summary),
        ]
        if is_en
        else [
            ("Plateforme", brand_name),
            ("Date génération UTC", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
            ("Segment ciblé", str(summary_stats.get("target_segment") or default_segment)),
            ("Joueurs ciblés exportés (hors RG)", len(targets)),
            ("Joueurs protégés exclus (Jeu Responsable)", int(summary_stats.get("excluded_rg", 0))),
            ("Top 3 facteurs de départ", driver_summary),
        ]
    )
    for r_idx, (k, v) in enumerate(rows_summary, start=2):
        ws_sum.write(r_idx, 0, k, label_fmt)
        if isinstance(v, float):
            ws_sum.write_number(r_idx, 1, v, money_fmt)
        else:
            ws_sum.write_string(r_idx, 1, str(v), cell_fmt) if isinstance(v, str) else ws_sum.write(r_idx, 1, v, cell_fmt)

    # Onglet 2 : Liste des cibles (strictement sans RG)
    ws_tgt = wb.add_worksheet("Priority_Targets" if is_en else "Cibles_Prioritaires")
    columns = (
        [
            ("Player ID", 14),
            ("Persona", 34),
            ("Risk Level", 14),
            ("Churn Score (%)", 15),
            ("Estimated Horizon", 24),
            ("Top Reasons", 48),
            (f"Avg Bet ({currency})", 18),
            (f"Total Stake ({currency})", 18),
            ("Days Inactive", 16),
            ("Payment Failures", 16),
            ("Payment Method", 16),
        ]
        if is_en
        else [
            ("Player ID", 14),
            ("Persona", 34),
            ("Niveau Risque", 14),
            ("Score Churn (%)", 15),
            ("Horizon Estimé", 24),
            ("Raisons Principales", 48),
            (f"Mise Moyenne ({currency})", 18),
            (f"Mise Totale ({currency})", 18),
            ("Jours Inactivité", 16),
            ("Échecs Paiement", 16),
            ("Moyen Paiement", 16),
        ]
    )
    for c_idx, (col_title, width) in enumerate(columns):
        ws_tgt.set_column(c_idx, c_idx, width)
        ws_tgt.write(0, c_idx, col_title, header_fmt)

    row_cursor = 1
    for t in targets:
        if t.get("responsible_gambling_flag"):
            continue
        reasons = "; ".join(t.get("top_reasons") or [])
        ws_tgt.write_string(row_cursor, 0, _safe_excel_text(t.get("player_ref", "")), cell_fmt)
        ws_tgt.write_string(row_cursor, 1, _safe_excel_text(t.get("persona", "")), cell_fmt)
        ws_tgt.write_string(row_cursor, 2, _safe_excel_text(t.get("risk_level", "")), cell_fmt)
        ws_tgt.write_number(row_cursor, 3, float(t.get("churn_risk_pct", 0.0)), pct_fmt)
        ws_tgt.write_string(row_cursor, 4, _safe_excel_text(t.get("predicted_horizon", "")), cell_fmt)
        ws_tgt.write_string(row_cursor, 5, _safe_excel_text(reasons), cell_fmt)
        ws_tgt.write_number(row_cursor, 6, float(t.get("avg_bet_usd", 0.0)), money_fmt)
        ws_tgt.write_number(row_cursor, 7, float(t.get("total_stake_usd", 0.0)), money_fmt)
        ws_tgt.write_number(row_cursor, 8, int(t.get("days_since_last_activity", 0)), cell_fmt)
        ws_tgt.write_number(row_cursor, 9, int(t.get("payment_failures", 0)), cell_fmt)
        ws_tgt.write_string(row_cursor, 10, _safe_excel_text(t.get("payment_method", "")), cell_fmt)
        row_cursor += 1

    ws_tgt.autofilter(0, 0, max(1, row_cursor - 1), len(columns) - 1)
    wb.close()
    return output_path
