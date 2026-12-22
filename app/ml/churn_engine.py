"""Chef d'orchestre du moteur ML Anti-Churn (KoraIQ).

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/churn_service.py` (lui-même appelé par
  la route `POST /api/v1/workspace/{slug}/churn/train`, déclenchée par les boutons
  « Importer joueurs (.csv) » et « Recalculer les risques » sur `/dashboard`).
- Où va le résultat ? Le modèle entraîné est enregistré sur le disque dans
  `models/*.joblib`, les métriques vont dans `model_registry`, et les scores de
  chaque joueur vont dans `player_churn_scores`.
- En cas de bug, quoi vérifier en premier ? L'existence du fichier CSV passé en
  `dataset_path` et les noms de colonnes attendus par `preprocessing.py`.

Ce fichier se lit comme une recette en 5 étapes :
1. Nettoyer le CSV et créer les indicateurs utiles (`preprocessing.py`).
2. Classer les joueurs en 4 profils métier (`segmentation.py`).
3. Enlever les doublons puis couper 80 % entraînement / 20 % test.
4. Comparer 3 modèles sur Train et garder le meilleur (`models.py`).
5. Noter toute la base avec des raisons compréhensibles (`explainability.py`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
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


def _prune_old_model_artifacts(models_dir: Path, tenant_slug: str, keep_last: int = 3) -> int:
    """Ne conserve que les `keep_last` derniers fichiers `.joblib` d'une plateforme."""
    if not models_dir.exists():
        return 0
    artifact_files = sorted(
        models_dir.glob(f"{tenant_slug}_churn_*.joblib"),
        key=lambda item: item.name,
        reverse=True,
    )
    removed_count = 0
    for old_file in artifact_files[keep_last:]:
        try:
            old_file.unlink()
            removed_count += 1
        except OSError:
            pass
    return removed_count


def train_and_score_tenant_churn(
    dataset_path: Path,
    models_dir: Path,
    tenant_slug: str,
    random_state: int = 42,
) -> dict[str, Any]:
    """Lance toute la chaîne de Machine Learning pour une plateforme et renvoie les résultats."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset introuvable : {dataset_path}")

    # Étape 1 : Lecture du fichier CSV, nettoyage et conversion en dollars (USD).
    raw_players_table = pd.read_csv(dataset_path)
    cleaned_players_table = prepare_usd_dataframe(raw_players_table)

    # On vérifie que toutes les colonnes nécessaires existent bien dans le tableau.
    missing_segmentation_columns: list[str] = []
    for column_name in SEGMENT_FEATURES:
        if column_name not in cleaned_players_table.columns:
            missing_segmentation_columns.append(column_name)

    required_churn_columns = CHURN_FEATURES + ["churn", "user_id"]
    missing_churn_columns: list[str] = []
    for column_name in required_churn_columns:
        if column_name not in cleaned_players_table.columns:
            missing_churn_columns.append(column_name)

    all_missing_columns = sorted(set(missing_segmentation_columns + missing_churn_columns))
    if len(all_missing_columns) > 0:
        raise ValueError(f"Colonnes manquantes : {all_missing_columns}")

    # Étape 2 : Regroupement automatique des joueurs en 4 profils (VIP, Casino, Fidèles, Volatils).
    segmentation_pipeline, silhouette_quality_score, _group_names = segment_players(
        cleaned_players_table,
        random_state=random_state,
    )

    # Étape 3 : On retire les lignes en double AVANT de couper Train (80 %) et Test (20 %).
    # Si un doublon était à la fois dans Train et dans Test, la note serait trichée.
    unique_players_table = cleaned_players_table.drop_duplicates(subset=DEDUP_SIGNATURE).copy()
    all_unique_features = unique_players_table[CHURN_FEATURES]
    all_unique_labels = unique_players_table["churn"].astype(int).to_numpy()

    train_features, test_features, train_labels, test_labels = train_test_split(
        all_unique_features,
        all_unique_labels,
        test_size=0.2,
        random_state=random_state,
        stratify=all_unique_labels,
    )

    # Étape 4 : Tournoi des 3 modèles, puis ré-entraînement final du champion sur 100 % des profils uniques.
    champion_model_name, models_benchmark, feature_importance_map = benchmark_and_select_champion(
        train_features,
        train_labels,
        test_features,
        test_labels,
        random_state=random_state,
    )
    all_models_for_production = build_candidate_models(random_state=random_state)
    base_production_pipeline = all_models_for_production[champion_model_name]

    # Calibration sigmoïde (Platt scaling) pour que « 70 % » reflète une vraie probabilité
    # malgré `class_weight="balanced"` utilisé pendant l'entraînement.
    min_class_total = int(min((all_unique_labels == 0).sum(), (all_unique_labels == 1).sum()))
    probability_calibrated = min_class_total >= 6
    if probability_calibrated:
        production_model_pipeline = CalibratedClassifierCV(
            estimator=base_production_pipeline,
            method="sigmoid",
            cv=3,
        )
    else:
        production_model_pipeline = base_production_pipeline
    production_model_pipeline.fit(all_unique_features, all_unique_labels)

    # On sauvegarde le modèle sur le disque et on nettoie les vieilles versions.
    models_dir.mkdir(parents=True, exist_ok=True)
    version_tag = datetime.now(timezone.utc).strftime("v2.%Y%m%d.%H%M%S")
    artifact_path = models_dir / f"{tenant_slug}_churn_{version_tag}.joblib"
    saved_bundle = {
        "segmentation": segmentation_pipeline,
        "churn": production_model_pipeline,
    }
    joblib.dump(saved_bundle, artifact_path)
    _prune_old_model_artifacts(models_dir, tenant_slug, keep_last=3)

    # Étape 5 : On donne une note de risque (0 à 100 %) et 3 raisons à chaque joueur.
    churn_probabilities = production_model_pipeline.predict_proba(cleaned_players_table[CHURN_FEATURES])[:, 1]
    cleaned_players_table["churn_risk_pct"] = np.round(churn_probabilities * 100.0, 1)
    cleaned_players_table["risk_level"] = assign_risk_level(cleaned_players_table["churn_risk_pct"])

    scored_at = datetime.now(timezone.utc).isoformat()
    player_records = build_player_score_rows(cleaned_players_table, scored_at)

    # Calcul des montants en jeu uniquement sur les joueurs que l'on a le droit de contacter (hors RG).
    is_not_rg_blocked = cleaned_players_table["responsible_gambling_flag"].astype(str).str.lower() != "yes"
    is_eligible_at_risk = is_not_rg_blocked & cleaned_players_table["risk_level"].isin(["Critique", "Modéré"])
    is_eligible_critical = is_not_rg_blocked & (cleaned_players_table["risk_level"] == "Critique")

    safe_tenure_months = np.maximum(cleaned_players_table["subscription_tenure_months"].fillna(1.0), 1.0)
    monthly_stake_usd = cleaned_players_table["total_stake_usd"].fillna(0.0) / safe_tenure_months
    positive_ggr_usd = np.maximum(cleaned_players_table["total_ggr_usd"].fillna(0.0), 0.0)
    monthly_positive_ggr_usd = positive_ggr_usd / safe_tenure_months

    rg_flagged_count = int((cleaned_players_table["responsible_gambling_flag"].astype(str).str.lower() == "yes").sum())
    duplicates_excluded_count = int(len(cleaned_players_table) - len(unique_players_table))

    metrics_payload = {
        "currency": "USD",
        "eur_to_usd_rate": EUR_TO_USD,
        "monthly_stake_at_risk_usd": round(float(monthly_stake_usd.loc[is_eligible_at_risk].sum()), 2),
        "monthly_ggr_at_risk_usd": round(float(monthly_positive_ggr_usd.loc[is_eligible_at_risk].sum()), 2),
        "critical_monthly_ggr_at_risk_usd": round(float(monthly_positive_ggr_usd.loc[is_eligible_critical].sum()), 2),
        "dataset": {
            "total_rows": int(len(cleaned_players_table)),
            "unique_profiles_used_for_eval": int(len(unique_players_table)),
            "duplicates_excluded_from_eval": duplicates_excluded_count,
            "train_size": int(len(train_features)),
            "test_size": int(len(test_features)),
            "rg_flagged_players": rg_flagged_count,
        },
        "segmentation": {
            "n_clusters": 4,
            "silhouette_score": round(silhouette_quality_score, 4),
        },
        "champion_model": champion_model_name,
        "probability_calibrated": probability_calibrated,
        "champion_metrics": models_benchmark[champion_model_name],
        "benchmark": models_benchmark,
        "top_drivers_auc_drop": feature_importance_map,
        "horizon_limitation_note": (
            "Dataset MVP instantané : les horizons sont des fenêtres d'urgence estimées. "
            "L'horizon exact à 2-3 semaines (modèle temporel) sera activé avec l'historique player_events."
        ),
    }

    return {
        "version": version_tag,
        "model_family": champion_model_name,
        "artifact_path": str(artifact_path),
        "metrics": metrics_payload,
        "player_scores": player_records,
    }
