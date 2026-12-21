"""Préparation des données joueurs (nettoyage, ratios métier et protection anti-fuite).

Ce fichier rassemble tout ce qui transforme un fichier CSV brut en tableau prêt
pour nos modèles de Machine Learning, sans laisser passer de pièges ni de fuites
de données (data leakage).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

# Taux de change fixe utilisé pour comparer toutes les plateformes en USD.
EUR_TO_USD = 1.08

# Colonnes volontairement écartées avant l'entraînement :
# - identifiant (`user_id`) et réponse à deviner (`churn`)
# - drapeau Jeu Responsable (utilisé APRÈS le ML pour bloquer les envois, jamais pour cibler)
# - métriques de campagnes pub déjà lancées qui biaiseraient la prédiction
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

# Variables utilisées par K-Means pour regrouper les joueurs en 4 grands profils.
SEGMENT_FEATURES = [
    "bets_placed_total",
    "avg_bet_amount_usd",
    "total_ggr_usd",
    "days_since_last_activity",
    "gaming_sessions_per_week",
    "casino_share_ratio",
    "loyalty_points",
]

# Colonnes numériques qui ne peuvent jamais être négatives (mises, jours d'absence...).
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

# Colonnes bornées dans un intervalle connu (âge, satisfaction 0-10, part casino 0-1...).
BOUNDED_NUM_FEATURES = ["age", "satisfaction_score", "casino_share_ratio", "is_high_friction"]

# Colonnes numériques pouvant être positives ou négatives (bénéfice joueur, ROI...).
FREE_NUM_FEATURES = ["total_ggr_usd", "roi_player"]

# Colonnes texte (catégories) transformées en 0/1 par OneHotEncoder.
CAT_FEATURES = [
    "region",
    "primary_device",
    "favourite_sport",
    "preferred_bet_type",
    "betting_profile",
    "payment_method",
    "acquisition_channel",
]

# Liste complète des entrées données au modèle de prédiction de départ (churn).
CHURN_FEATURES = NON_NEG_NUM_FEATURES + BOUNDED_NUM_FEATURES + FREE_NUM_FEATURES + CAT_FEATURES

# Empreinte utilisée pour repérer et retirer les profils en double avant le découpage Train/Test.
DEDUP_SIGNATURE = ["total_stake_usd", "total_gain_usd", "loyalty_points"]


def prepare_usd_dataframe(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Nettoie le CSV, convertit les montants en USD et ajoute 7 ratios métier utiles."""
    df = raw_df.copy()

    # Si le fichier est encore en euros, on crée les colonnes équivalentes en dollars.
    eur_map = {
        "avg_bet_amount_eur": "avg_bet_amount_usd",
        "total_stake_eur": "total_stake_usd",
        "total_gain_eur": "total_gain_usd",
        "total_ggr": "total_ggr_usd",
    }
    for src, dst in eur_map.items():
        if dst not in df.columns and src in df.columns:
            df[dst] = pd.to_numeric(df[src], errors="coerce") * EUR_TO_USD

    # On vérifie que les colonnes indispensables au calcul sont bien présentes.
    required_base = [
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
    missing_base = [col for col in required_base if col not in df.columns]
    if missing_base:
        raise ValueError(f"Colonnes obligatoires manquantes dans le dataset : {missing_base}")

    # On remplace toute valeur négative aberrante par 0 sur les compteurs et montants.
    for col in [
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
    ]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").clip(lower=0)

    # On force les colonnes bornées dans des limites réalistes métier.
    df["age"] = pd.to_numeric(df["age"], errors="coerce").clip(lower=18, upper=95)
    df["satisfaction_score"] = pd.to_numeric(df["satisfaction_score"], errors="coerce").clip(lower=0, upper=10)
    df["casino_share_ratio"] = pd.to_numeric(df["casino_share_ratio"], errors="coerce").clip(lower=0, upper=1)

    # Dénominateurs sécurisés à 1 minimum pour éviter toute division par zéro.
    bets_safe = np.maximum(df["bets_placed_total"].fillna(0.0), 1.0)
    stake_safe = np.maximum(df["total_stake_usd"].fillna(0.0), 1.0)
    tenure_days_safe = np.maximum(df["subscription_tenure_months"].fillna(0.0) * 30.0, 1.0)
    tenure_months_safe = np.maximum(df["subscription_tenure_months"].fillna(0.0), 1.0)

    # Feature Engineering : 7 indicateurs métier bien plus parlants que des chiffres bruts.
    df["payment_failure_rate"] = df["payment_failures"].fillna(0.0) / bets_safe
    df["roi_player"] = (df["total_gain_usd"].fillna(0.0) - df["total_stake_usd"].fillna(0.0)) / stake_safe
    df["inactivity_to_tenure_ratio"] = df["days_since_last_activity"].fillna(0.0) / tenure_days_safe
    df["engagement_intensity_hrs"] = (
        df["gaming_sessions_per_week"].fillna(0.0) * df["avg_gaming_session_mins"].fillna(0.0)
    ) / 60.0
    df["stake_per_bet_usd"] = df["total_stake_usd"].fillna(0.0) / bets_safe
    df["tickets_per_month"] = df["support_tickets_raised"].fillna(0.0) / tenure_months_safe
    df["is_high_friction"] = (
        (df["payment_failures"].fillna(0.0) >= 2) | (df["satisfaction_score"].fillna(10.0) <= 4.0)
    ).astype(int)

    return df


def build_churn_preprocessor(scale_numeric: bool = False) -> ColumnTransformer:
    """Construit le bloc de préparation Scikit-Learn utilisé à l'intérieur des pipelines.

    Mettre SimpleImputer et StandardScaler ici garantit qu'ils apprennent
    uniquement sur les données d'entraînement (Train) et jamais sur le Test.
    """
    num_all = NON_NEG_NUM_FEATURES + BOUNDED_NUM_FEATURES + FREE_NUM_FEATURES
    num_steps: list[tuple[str, Any]] = [("imp", SimpleImputer(strategy="median"))]
    if scale_numeric:
        num_steps.append(("scaler", StandardScaler()))

    return ColumnTransformer(
        transformers=[
            ("num", Pipeline(steps=num_steps), num_all),
            (
                "cat",
                Pipeline(
                    steps=[
                        ("imp", SimpleImputer(strategy="most_frequent")),
                        ("ohe", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                CAT_FEATURES,
            ),
        ],
        remainder="drop",
    )
