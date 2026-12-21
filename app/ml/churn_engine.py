"""Orchestrateur du moteur ML Anti-Churn (KoraIQ).

Lis ce fichier comme une recette en 5 étapes simples :
1. Préparer et nettoyer les données (`preprocessing.py`)
2. Regrouper les joueurs en 4 profils (`segmentation.py`)
3. Enlever les doublons puis couper Train / Test (80 / 20)
4. Mettre 3 modèles en compétition et garder le champion (`models.py`)
5. Noter tous les joueurs avec des raisons compréhensibles (`explainability.py`)
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from app.ml.explainability import assign_risk_level, build_player_score_rows
from app.ml.models import benchmark_and_select_champion, build_candidate_models
from app.ml.preprocessing import (
    CHURN_FEATURES,
    DEDUP_SIGNATURE,
    EUR_TO_USD,
    LEAKAGE_AND_EXCLUDED_COLS,
    SEGMENT_FEATURES,
    prepare_usd_dataframe,
)
from app.ml.segmentation import segment_players

__all__ = [
    "CHURN_FEATURES",
    "EUR_TO_USD",
    "LEAKAGE_AND_EXCLUDED_COLS",
    "prepare_usd_dataframe",
    "train_and_score_tenant_churn",
]


def train_and_score_tenant_churn(
    dataset_path: Path,
    models_dir: Path,
    tenant_slug: str,
    random_state: int = 42,
) -> dict[str, Any]:
    """Lance toute la chaîne ML pour une enseigne et retourne les métriques + les scores."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset introuvable : {dataset_path}")

    # Étape 1 : Nettoyage, conversion USD et création des ratios métier.
    raw_df = pd.read_csv(dataset_path)
    df = prepare_usd_dataframe(raw_df)

    missing_seg = [c for c in SEGMENT_FEATURES if c not in df.columns]
    missing_churn = [c for c in CHURN_FEATURES + ["churn", "user_id"] if c not in df.columns]
    if missing_seg or missing_churn:
        raise ValueError(f"Colonnes manquantes : {sorted(set(missing_seg + missing_churn))}")

    # Étape 2 : Segmentation K-Means en 4 profils (personas).
    seg_pipeline, sil_score, _persona_map = segment_players(df, random_state=random_state)

    # Étape 3 : On retire les doublons AVANT de couper Train/Test pour éviter toute triche.
    df_unique = df.drop_duplicates(subset=DEDUP_SIGNATURE).copy()
    x_pool = df_unique[CHURN_FEATURES]
    y_pool = df_unique["churn"].astype(int).to_numpy()
    x_train, x_test, y_train, y_test = train_test_split(
        x_pool,
        y_pool,
        test_size=0.2,
        random_state=random_state,
        stratify=y_pool,
    )

    # Étape 4 : Tournoi des 3 modèles + ré-entraînement du gagnant sur 100 % des profils uniques.
    best_name, benchmark, top_drivers_dict = benchmark_and_select_champion(
        x_train, y_train, x_test, y_test, random_state=random_state
    )
    prod_pipeline = build_candidate_models(random_state=random_state)[best_name]
    prod_pipeline.fit(x_pool, y_pool)

    models_dir.mkdir(parents=True, exist_ok=True)
    version_tag = datetime.now(timezone.utc).strftime("v2.%Y%m%d.%H%M%S")
    artifact_path = models_dir / f"{tenant_slug}_churn_{version_tag}.joblib"
    joblib.dump({"segmentation": seg_pipeline, "churn": prod_pipeline}, artifact_path)

    # Étape 5 : Notation de toute la base et explication lisible pour chaque joueur.
    df["churn_risk_pct"] = np.round(prod_pipeline.predict_proba(df[CHURN_FEATURES])[:, 1] * 100.0, 1)
    df["risk_level"] = assign_risk_level(df["churn_risk_pct"])
    scored_at = datetime.now(timezone.utc).isoformat()
    player_records = build_player_score_rows(df, scored_at)

    # Calcul des montants à risque uniquement sur les joueurs éligibles (hors Jeu Responsable).
    non_rg_mask = df["responsible_gambling_flag"].astype(str).str.lower() != "yes"
    eligible_at_risk_mask = non_rg_mask & df["risk_level"].isin(["Critique", "Modéré"])
    eligible_critical_mask = non_rg_mask & (df["risk_level"] == "Critique")

    tenure_months_safe = np.maximum(df["subscription_tenure_months"].fillna(1.0), 1.0)
    monthly_stake = df["total_stake_usd"].fillna(0.0) / tenure_months_safe
    monthly_ggr_pos = np.maximum(df["total_ggr_usd"].fillna(0.0), 0.0) / tenure_months_safe

    metrics_payload = {
        "currency": "USD",
        "eur_to_usd_rate": EUR_TO_USD,
        "monthly_stake_at_risk_usd": round(float(monthly_stake.loc[eligible_at_risk_mask].sum()), 2),
        "monthly_ggr_at_risk_usd": round(float(monthly_ggr_pos.loc[eligible_at_risk_mask].sum()), 2),
        "critical_monthly_ggr_at_risk_usd": round(float(monthly_ggr_pos.loc[eligible_critical_mask].sum()), 2),
        "dataset": {
            "total_rows": int(len(df)),
            "unique_profiles_used_for_eval": int(len(df_unique)),
            "duplicates_excluded_from_eval": int(len(df) - len(df_unique)),
            "train_size": int(len(x_train)),
            "test_size": int(len(x_test)),
            "rg_flagged_players": int((df["responsible_gambling_flag"].astype(str).str.lower() == "yes").sum()),
        },
        "segmentation": {
            "n_clusters": 4,
            "silhouette_score": round(sil_score, 4),
        },
        "champion_model": best_name,
        "champion_metrics": benchmark[best_name],
        "benchmark": benchmark,
        "top_drivers_auc_drop": top_drivers_dict,
        "horizon_limitation_note": (
            "Dataset MVP instantané : les horizons sont des fenêtres d'urgence estimées. "
            "L'horizon exact à 2-3 semaines (modèle temporel) sera activé avec l'historique player_events."
        ),
    }

    return {
        "version": version_tag,
        "model_family": best_name,
        "artifact_path": str(artifact_path),
        "metrics": metrics_payload,
        "player_scores": player_records,
    }
