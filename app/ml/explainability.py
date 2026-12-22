"""Traduction des scores du modèle en messages simples pour l'équipe marketing.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/ml/churn_engine.py` (étape 5, juste après que le
  modèle a donné une probabilité entre 0 et 100 % à chaque joueur).
- Où va le résultat ? Les lignes renvoyées par `build_player_score_rows` sont
  insérées dans la table SQL `player_churn_scores`, puis affichées telles quelles
  dans le tableau de la page `/dashboard` et dans les exports CSV / Excel.
- En cas de bug, quoi vérifier en premier ? Que les colonnes utilisées pour les
  raisons (`days_since_last_activity`, `payment_failures`, `satisfaction_score`,
  `support_tickets_raised`, `gaming_sessions_per_week`, `roi_player`) sont bien
  présentes dans le tableau noté.

Un chiffre comme « 78 % » ne dit pas quoi faire à un marketeur.
Ce fichier transforme chaque note en niveau clair (Faible / Modéré / Critique),
en urgence estimée (ex : 0 à 7 jours) et en 3 raisons concrètes.
"""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
import pandas as pd


def _get_reason_weight(reason_item: tuple[float, str]) -> float:
    """Sert à trier les raisons de la plus importante à la moins importante."""
    weight = reason_item[0]
    return weight


def assign_risk_level(churn_probability_percent: np.ndarray | pd.Series) -> pd.Series:
    """Range chaque risque (de 0 % à 100 %) dans 3 catégories faciles à lire."""
    risk_labels = pd.cut(
        churn_probability_percent,
        bins=[-1.0, 40.0, 70.0, 101.0],
        labels=["Faible", "Modéré", "Critique"],
    )
    return risk_labels.astype(str)


def estimate_horizon(churn_probability_percent: float, days_without_activity: float) -> str:
    """Estime dans combien de temps il faut contacter le joueur."""
    if churn_probability_percent >= 75.0:
        return "Urgent (0-7j estimés)"
    if churn_probability_percent >= 65.0 and days_without_activity >= 20:
        return "Urgent (0-7j estimés)"
    if churn_probability_percent >= 55.0:
        return "Court terme (7-21j estimés)"
    if churn_probability_percent >= 40.0:
        return "Surveillance (21-30j)"
    return "Stable (>30j)"


def explain_player_reasons(player_row: pd.Series, platform_medians: dict[str, float]) -> list[str]:
    """Trouve les 3 raisons principales qui expliquent le risque de départ d'un joueur."""
    scored_reasons: list[tuple[float, str]] = []

    days_inactive = float(player_row["days_since_last_activity"])
    inactivity_alert_limit = max(14.0, platform_medians["days_since_last_activity"] * 1.4)
    if days_inactive >= inactivity_alert_limit:
        importance_score = days_inactive / 10.0
        scored_reasons.append((importance_score, f"Inactivité élevée ({int(round(days_inactive))} jours)"))

    failed_payments_count = int(round(float(player_row["payment_failures"])))
    if failed_payments_count >= 1:
        importance_score = float(failed_payments_count) * 2.5
        scored_reasons.append((importance_score, f"Échecs de paiement ({failed_payments_count})"))

    satisfaction_note = float(player_row["satisfaction_score"])
    if satisfaction_note <= 5.0:
        importance_score = (10.0 - satisfaction_note) * 0.9
        scored_reasons.append((importance_score, f"Satisfaction faible ({satisfaction_note:.1f}/10)"))

    support_tickets_count = int(round(float(player_row["support_tickets_raised"])))
    if support_tickets_count >= 2:
        importance_score = float(support_tickets_count) * 1.1
        scored_reasons.append((importance_score, f"Sollicitations support ({support_tickets_count} tickets)"))

    weekly_sessions_count = float(player_row["gaming_sessions_per_week"])
    low_activity_limit = max(1.0, platform_medians["gaming_sessions_per_week"] * 0.5)
    if weekly_sessions_count <= low_activity_limit:
        scored_reasons.append((2.0, f"Baisse d'activité ({weekly_sessions_count:.1f} sessions/sem.)"))

    player_return_rate = float(player_row["roi_player"])
    if player_return_rate <= -0.5:
        scored_reasons.append((1.8, "Série de pertes marquée (ROI négatif)"))

    # Si aucun signal grave n'est trouvé, on ajoute une phrase neutre.
    if len(scored_reasons) == 0:
        scored_reasons.append((0.5, "Profil comportemental proche de la médiane"))

    # On trie par importance décroissante et on garde au maximum 3 raisons.
    scored_reasons.sort(key=_get_reason_weight, reverse=True)
    top_three_labels: list[str] = []
    for _weight, label in scored_reasons[:3]:
        top_three_labels.append(label)
    return top_three_labels


def build_player_score_rows(scored_players_table: pd.DataFrame, scored_at_utc: str) -> list[dict[str, Any]]:
    """Prépare une ligne prête à être enregistrée en base de données pour chaque joueur."""
    platform_medians = {
        "days_since_last_activity": float(scored_players_table["days_since_last_activity"].median()),
        "gaming_sessions_per_week": float(scored_players_table["gaming_sessions_per_week"].median()),
    }

    database_rows: list[dict[str, Any]] = []
    for _row_index, player_row in scored_players_table.iterrows():
        player_churn_percent = float(player_row["churn_risk_pct"])
        player_inactive_days = float(player_row["days_since_last_activity"])
        raw_rg_flag = str(player_row.get("responsible_gambling_flag", "No")).strip().lower()
        is_responsible_gambling_blocked = raw_rg_flag == "yes"

        database_rows.append(
            {
                "id": f"pcs_{uuid.uuid4().hex[:12]}",
                "player_ref": str(player_row["user_id"]),
                "persona": str(player_row["persona"]),
                "risk_level": str(player_row["risk_level"]),
                "churn_risk_pct": player_churn_percent,
                "predicted_horizon": estimate_horizon(player_churn_percent, player_inactive_days),
                "top_reasons": explain_player_reasons(player_row, platform_medians),
                "avg_bet_usd": round(float(player_row["avg_bet_amount_usd"]), 2),
                "total_stake_usd": round(float(player_row["total_stake_usd"]), 2),
                "days_since_last_activity": int(round(player_inactive_days)),
                "payment_failures": int(round(float(player_row["payment_failures"]))),
                "payment_method": str(player_row.get("payment_method", "Unknown")),
                "responsible_gambling_flag": 1 if is_responsible_gambling_blocked else 0,
                "scored_at_utc": scored_at_utc,
            }
        )
    return database_rows
