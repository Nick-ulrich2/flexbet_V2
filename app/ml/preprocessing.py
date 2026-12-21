"""Préparation des données joueurs avant de les donner aux modèles de Machine Learning.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/ml/churn_engine.py` et `app/ml/models.py`, lancés
  depuis `app/services/churn_service.py` quand le manager clique sur
  « Recalculer les risques » ou importe un CSV sur la page `/dashboard`.
- D'où viennent les données ? Du fichier CSV joueurs propre à la plateforme
  (ex : `data/datasets/...csv`).
- Où va le résultat ? Le tableau nettoyé sert à entraîner les modèles, et les
  notes finales partent dans la table SQL `player_churn_scores`.
- En cas de bug, quoi vérifier en premier ? Que le CSV contient bien toutes les
  colonnes listées dans `required_columns` (avec les bons noms exacts).

Ce que fait ce fichier en 4 étapes :
1. Passer tous les montants en dollars (USD) pour comparer les plateformes entre elles.
2. Remplacer les chiffres impossibles (ex : âge = -5 ou 200) par des limites réalistes.
3. Créer 7 nouveaux indicateurs simples qui parlent mieux au modèle que les chiffres bruts.
4. Préparer le bloc qui bouche les cases vides (valeurs manquantes) sans jamais tricher.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

# Taux de change fixe utilisé pour convertir les euros en dollars américains.
EUR_TO_USD = 1.08

# Colonnes que l'on retire volontairement avant d'entraîner le modèle :
# - user_id : c'est juste un numéro, pas un comportement.
# - churn : c'est la réponse que le modèle doit apprendre à deviner.
# - responsible_gambling_flag : utilisé APRÈS le modèle pour bloquer les envois marketing.
# - colonnes de campagnes pub déjà passées : elles risquent de fausser la prédiction.
LEAKAGE_AND_EXCLUDED_COLS = {
    "user_id",
    "churn",
    "responsible_gambling_flag",
    "ad_spend_eur",
    "ctr",
    "conversion_rate",
    "roas",
    "promo_discount_pct",
    "promo_discount_applied",
    "acquisition_campaign_type",
}

# Colonnes utilisées pour classer les joueurs en 4 grands groupes (K-Means).
SEGMENT_FEATURES = [
    "bets_placed_total",
    "avg_bet_amount_usd",
    "total_ggr_usd",
    "days_since_last_activity",
    "gaming_sessions_per_week",
    "casino_share_ratio",
    "loyalty_points",
]

# Colonnes chiffrées qui doivent toujours être positives ou égales à 0 (ex : nombre de paris).
NON_NEG_NUM_FEATURES = [
    "subscription_tenure_months",
    "bets_placed_total",
    "avg_bet_amount_usd",
    "total_stake_usd",
    "total_gain_usd",
    "avg_betting_odds",
    "betting_win_rate",
    "payment_failures",
    "days_since_last_activity",
    "gaming_sessions_per_week",
    "avg_gaming_session_mins",
    "time_on_site_mins",
    "loyalty_points",
    "support_tickets_raised",
    "payment_failure_rate",
    "inactivity_to_tenure_ratio",
    "engagement_intensity_hrs",
    "stake_per_bet_usd",
    "tickets_per_month",
]

# Colonnes chiffrées coincées entre un minimum et un maximum précis (ex : note de 0 à 10).
BOUNDED_NUM_FEATURES = ["age", "satisfaction_score", "casino_share_ratio", "is_high_friction"]

# Colonnes chiffrées qui peuvent être positives ou négatives (un joueur peut gagner ou perdre).
FREE_NUM_FEATURES = ["total_ggr_usd", "roi_player"]

# Colonnes texte (catégories) que l'on transforme en colonnes de 0 et de 1.
CAT_FEATURES = [
    "region",
    "primary_device",
    "favourite_sport",
    "preferred_bet_type",
    "betting_profile",
    "payment_method",
    "acquisition_channel",
]

# Liste finale de toutes les informations données au modèle qui prédit le départ d'un joueur.
CHURN_FEATURES = NON_NEG_NUM_FEATURES + BOUNDED_NUM_FEATURES + FREE_NUM_FEATURES + CAT_FEATURES

# Ces 3 colonnes servent à repérer deux lignes identiques (doublons) avant de couper Train et Test.
DEDUP_SIGNATURE = ["total_stake_usd", "total_gain_usd", "loyalty_points"]


def prepare_usd_dataframe(raw_players_table: pd.DataFrame) -> pd.DataFrame:
    """Nettoie le tableau CSV, met les montants en dollars et calcule 7 nouveaux indicateurs."""
    # On travaille sur une copie pour ne jamais modifier le tableau d'origine par erreur.
    cleaned_players_table = raw_players_table.copy()

    # Étape 1 : Si les montants sont en euros, on crée les mêmes colonnes converties en dollars.
    euro_to_dollar_columns = {
        "avg_bet_amount_eur": "avg_bet_amount_usd",
        "total_stake_eur": "total_stake_usd",
        "total_gain_eur": "total_gain_usd",
        "total_ggr": "total_ggr_usd",
    }
    for euro_column_name, dollar_column_name in euro_to_dollar_columns.items():
        if dollar_column_name not in cleaned_players_table.columns and euro_column_name in cleaned_players_table.columns:
            # errors="coerce" transforme tout texte bizarre (ex : "N/A") en case vide (NaN).
            numeric_euro_values = pd.to_numeric(cleaned_players_table[euro_column_name], errors="coerce")
            cleaned_players_table[dollar_column_name] = numeric_euro_values * EUR_TO_USD

    # Étape 2 : On vérifie qu'il ne manque aucune colonne indispensable avant de faire nos calculs.
    required_columns = [
        "user_id",
        "churn",
        "age",
        "satisfaction_score",
        "casino_share_ratio",
        "subscription_tenure_months",
        "bets_placed_total",
        "avg_bet_amount_usd",
        "total_stake_usd",
        "total_gain_usd",
        "total_ggr_usd",
        "payment_failures",
        "days_since_last_activity",
        "gaming_sessions_per_week",
        "avg_gaming_session_mins",
        "support_tickets_raised",
    ]
    missing_columns: list[str] = []
    for column_name in required_columns:
        if column_name not in cleaned_players_table.columns:
            missing_columns.append(column_name)

    if len(missing_columns) > 0:
        raise ValueError(f"Colonnes obligatoires manquantes dans le dataset : {missing_columns}")

    # Étape 3 : Sur les compteurs et montants, une valeur négative est impossible → on la ramène à 0.
    positive_only_columns = [
        "subscription_tenure_months",
        "bets_placed_total",
        "avg_bet_amount_usd",
        "total_stake_usd",
        "total_gain_usd",
        "payment_failures",
        "days_since_last_activity",
        "gaming_sessions_per_week",
        "avg_gaming_session_mins",
        "time_on_site_mins",
        "loyalty_points",
        "support_tickets_raised",
    ]
    for column_name in positive_only_columns:
        if column_name in cleaned_players_table.columns:
            numeric_values = pd.to_numeric(cleaned_players_table[column_name], errors="coerce")
            cleaned_players_table[column_name] = numeric_values.clip(lower=0)

    # Étape 4 : On garde l'âge, la satisfaction et la part casino dans des limites réalistes.
    cleaned_players_table["age"] = pd.to_numeric(cleaned_players_table["age"], errors="coerce").clip(lower=18, upper=95)
    cleaned_players_table["satisfaction_score"] = pd.to_numeric(
        cleaned_players_table["satisfaction_score"], errors="coerce"
    ).clip(lower=0, upper=10)
    cleaned_players_table["casino_share_ratio"] = pd.to_numeric(
        cleaned_players_table["casino_share_ratio"], errors="coerce"
    ).clip(lower=0, upper=1)

    # Étape 5 : On prépare des diviseurs d'au moins 1 pour ne jamais diviser par zéro.
    # Ici fillna(0.0) sert juste à éviter qu'une case vide ne casse le calcul d'une division.
    safe_total_bets = np.maximum(cleaned_players_table["bets_placed_total"].fillna(0.0), 1.0)
    safe_total_stake_usd = np.maximum(cleaned_players_table["total_stake_usd"].fillna(0.0), 1.0)
    safe_tenure_days = np.maximum(cleaned_players_table["subscription_tenure_months"].fillna(0.0) * 30.0, 1.0)
    safe_tenure_months = np.maximum(cleaned_players_table["subscription_tenure_months"].fillna(0.0), 1.0)

    # Étape 6 : On crée 7 indicateurs métier faciles à comprendre pour aider le modèle.
    # Part des paris touchés par un échec de paiement.
    failed_payments = cleaned_players_table["payment_failures"].fillna(0.0)
    cleaned_players_table["payment_failure_rate"] = failed_payments / safe_total_bets

    # Rendement du joueur : négatif s'il perd plus qu'il ne gagne.
    total_gain_usd = cleaned_players_table["total_gain_usd"].fillna(0.0)
    total_stake_usd = cleaned_players_table["total_stake_usd"].fillna(0.0)
    cleaned_players_table["roi_player"] = (total_gain_usd - total_stake_usd) / safe_total_stake_usd

    # Temps d'absence comparé à l'ancienneté du joueur.
    days_inactive = cleaned_players_table["days_since_last_activity"].fillna(0.0)
    cleaned_players_table["inactivity_to_tenure_ratio"] = days_inactive / safe_tenure_days

    # Nombre d'heures jouées par semaine.
    sessions_per_week = cleaned_players_table["gaming_sessions_per_week"].fillna(0.0)
    average_session_minutes = cleaned_players_table["avg_gaming_session_mins"].fillna(0.0)
    cleaned_players_table["engagement_intensity_hrs"] = (sessions_per_week * average_session_minutes) / 60.0

    # Montant moyen misé par pari.
    cleaned_players_table["stake_per_bet_usd"] = total_stake_usd / safe_total_bets

    # Nombre de demandes au support client par mois d'ancienneté.
    support_tickets = cleaned_players_table["support_tickets_raised"].fillna(0.0)
    cleaned_players_table["tickets_per_month"] = support_tickets / safe_tenure_months

    # Indicateur simple (1 ou 0) : joueur énervé (au moins 2 échecs paiement OU note <= 4/10).
    satisfaction_score = cleaned_players_table["satisfaction_score"].fillna(10.0)
    has_payment_problem = failed_payments >= 2
    has_low_satisfaction = satisfaction_score <= 4.0
    cleaned_players_table["is_high_friction"] = (has_payment_problem | has_low_satisfaction).astype(int)

    return cleaned_players_table


def build_churn_preprocessor(scale_numeric: bool = False) -> ColumnTransformer:
    """Prépare le nettoyage automatique exécuté à l'intérieur du modèle.

    Pourquoi mettre SimpleImputer ici (et pas avant) ?
    Parce que la médiane et la valeur la plus fréquente sont calculées
    UNIQUEMENT sur les joueurs d'entraînement (Train), jamais sur le Test.
    Ainsi, le modèle ne « regarde » jamais les données de Test en avance.
    """
    all_numeric_columns = NON_NEG_NUM_FEATURES + BOUNDED_NUM_FEATURES + FREE_NUM_FEATURES

    # On remplit les cases vides des chiffres par la médiane :
    # elle résiste mieux que la moyenne quand quelques gros VIP tirent les montants vers le haut.
    numeric_cleaning_steps: list[tuple[str, Any]] = [
        ("imputer_median", SimpleImputer(strategy="median")),
    ]

    # La régression logistique a besoin que tous les chiffres soient sur la même échelle.
    if scale_numeric:
        numeric_cleaning_steps.append(("scaler", StandardScaler()))

    numeric_pipeline = Pipeline(steps=numeric_cleaning_steps)

    # Pour le texte (ex : moyen de paiement), on remplit les vides par la réponse la plus fréquente,
    # puis on transforme chaque catégorie en colonne de 0 ou 1.
    categorical_pipeline = Pipeline(
        steps=[
            ("imputer_most_frequent", SimpleImputer(strategy="most_frequent")),
            ("one_hot_encoder", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )

    return ColumnTransformer(
        transformers=[
            ("numeric_columns", numeric_pipeline, all_numeric_columns),
            ("categorical_columns", categorical_pipeline, CAT_FEATURES),
        ],
        remainder="drop",
    )
