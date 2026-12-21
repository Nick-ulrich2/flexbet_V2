"""Traduction des scores ML en niveaux de risque et raisons claires pour l'équipe CRM.

Un pourcentage brut comme « 78 % » ne suffit pas à un marketeur : ce fichier
transforme chaque prédiction en étiquette lisible (Faible / Modéré / Critique),
en fenêtre d'urgence et en 3 motifs concrets.
"""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
import pandas as pd


def assign_risk_level(prob_pct: np.ndarray | pd.Series) -> pd.Series:
    """Range les probabilités (0 à 100 %) dans 3 catégories faciles à lire."""
    return pd.cut(
        prob_pct,
        bins=[-1.0, 40.0, 70.0, 101.0],
        labels=["Faible", "Modéré", "Critique"],
    ).astype(str)


def estimate_horizon(prob_pct: float, inactivity_days: float) -> str:
    """Donne une fenêtre d'urgence indicative selon le risque et les jours d'absence."""
    if prob_pct >= 75.0 or (prob_pct >= 65.0 and inactivity_days >= 20):
        return "Urgent (0-7j estimés)"
    if prob_pct >= 55.0:
        return "Court terme (7-21j estimés)"
    if prob_pct >= 40.0:
        return "Surveillance (21-30j)"
    return "Stable (>30j)"


def explain_player_reasons(row: pd.Series, medians: dict[str, float]) -> list[str]:
    """Liste les 3 signaux les plus parlants qui expliquent le score de ce joueur."""
    reasons: list[tuple[float, str]] = []

    inact = float(row["days_since_last_activity"])
    if inact >= max(14.0, medians["days_since_last_activity"] * 1.4):
        reasons.append((inact / 10.0, f"Inactivité élevée ({int(round(inact))} jours)"))

    fails = int(round(float(row["payment_failures"])))
    if fails >= 1:
        reasons.append((float(fails) * 2.5, f"Échecs de paiement ({fails})"))

    sat = float(row["satisfaction_score"])
    if sat <= 5.0:
        reasons.append(((10.0 - sat) * 0.9, f"Satisfaction faible ({sat:.1f}/10)"))

    tickets = int(round(float(row["support_tickets_raised"])))
    if tickets >= 2:
        reasons.append((float(tickets) * 1.1, f"Sollicitations support ({tickets} tickets)"))

    sessions = float(row["gaming_sessions_per_week"])
    if sessions <= max(1.0, medians["gaming_sessions_per_week"] * 0.5):
        reasons.append((2.0, f"Baisse d'activité ({sessions:.1f} sessions/sem.)"))

    roi = float(row["roi_player"])
    if roi <= -0.5:
        reasons.append((1.8, "Série de pertes marquée (ROI négatif)"))

    if not reasons:
        reasons.append((0.5, "Profil comportemental proche de la médiane"))

    reasons.sort(key=lambda item: item[0], reverse=True)
    return [label for _, label in reasons[:3]]


def build_player_score_rows(df: pd.DataFrame, scored_at_utc: str) -> list[dict[str, Any]]:
    """Transforme le DataFrame noté en liste de dictionnaires prêts à être insérés en base."""
    medians = {
        "days_since_last_activity": float(df["days_since_last_activity"].median()),
        "gaming_sessions_per_week": float(df["gaming_sessions_per_week"].median()),
    }

    records: list[dict[str, Any]] = []
    for _idx, row in df.iterrows():
        prob_val = float(row["churn_risk_pct"])
        inact_val = float(row["days_since_last_activity"])
        rg_flag = str(row.get("responsible_gambling_flag", "No")).strip().lower() == "yes"
        records.append(
            {
                "id": f"pcs_{uuid.uuid4().hex[:12]}",
                "player_ref": str(row["user_id"]),
                "persona": str(row["persona"]),
                "risk_level": str(row["risk_level"]),
                "churn_risk_pct": prob_val,
                "predicted_horizon": estimate_horizon(prob_val, inact_val),
                "top_reasons": explain_player_reasons(row, medians),
                "avg_bet_usd": round(float(row["avg_bet_amount_usd"]), 2),
                "total_stake_usd": round(float(row["total_stake_usd"]), 2),
                "days_since_last_activity": int(round(inact_val)),
                "payment_failures": int(round(float(row["payment_failures"]))),
                "payment_method": str(row.get("payment_method", "Unknown")),
                "responsible_gambling_flag": 1 if rg_flag else 0,
                "scored_at_utc": scored_at_utc,
            }
        )
    return records
