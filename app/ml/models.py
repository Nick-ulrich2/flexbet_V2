"""Comparaison de 3 modèles de prédiction de départ (churn) pour garder le meilleur.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/ml/churn_engine.py` (étape 4 de l'entraînement ML),
  lorsque la route `POST /api/v1/workspace/{slug}/churn/train` est appelée.
- D'où viennent les données ? Du découpage 80 % entraînement / 20 % test fait dans
  `churn_engine.py` (après suppression des profils en double).
- Où va le résultat ? Le nom du modèle champion et ses notes (`cv_roc_auc`,
  `test_roc_auc`, `overfit_gap_auc`, etc.) sont sauvegardés dans la table SQL
  `model_registry`.
- En cas de bug, quoi vérifier en premier ? Qu'il y a assez de joueurs partis
  (churn = 1) ET restés (churn = 0) dans le CSV pour faire la validation croisée.

Comment on choisit le gagnant honnêtement :
1. On teste les 3 modèles en validation croisée (uniquement sur les données d'entraînement).
2. On choisit le modèle gagnant et son seuil d'alerte sur cette note de validation croisée.
3. On teste ensuite le modèle une seule fois sur les données de Test jamais vues.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline

from app.ml.preprocessing import CHURN_FEATURES, build_churn_preprocessor


def build_candidate_models(random_state: int = 42) -> dict[str, Pipeline]:
    """Crée nos 3 modèles avec des freins pour éviter qu'ils n'apprennent par cœur."""
    # Modèle 1 : Gradient Boosting (souvent très précis sur des tableaux de chiffres).
    gradient_boosting_model = Pipeline(
        steps=[
            ("preprocessor", build_churn_preprocessor(scale_numeric=False)),
            (
                "classifier",
                HistGradientBoostingClassifier(
                    max_depth=4,
                    learning_rate=0.035,
                    max_iter=180,
                    min_samples_leaf=30,
                    l2_regularization=4.0,
                    class_weight="balanced",
                    random_state=random_state,
                ),
            ),
        ]
    )

    # Modèle 2 : Forêt aléatoire (plusieurs arbres qui votent ensemble, très stable).
    random_forest_model = Pipeline(
        steps=[
            ("preprocessor", build_churn_preprocessor(scale_numeric=False)),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=220,
                    max_depth=9,
                    min_samples_leaf=18,
                    max_features="sqrt",
                    class_weight="balanced",
                    random_state=random_state,
                    n_jobs=-1,
                ),
            ),
        ]
    )

    # Modèle 3 : Régression logistique (simple et rapide, exige des chiffres à la même échelle).
    logistic_regression_model = Pipeline(
        steps=[
            ("preprocessor", build_churn_preprocessor(scale_numeric=True)),
            (
                "classifier",
                LogisticRegression(
                    max_iter=800,
                    C=0.4,
                    class_weight="balanced",
                    random_state=random_state,
                ),
            ),
        ]
    )

    return {
        "HistGradientBoosting": gradient_boosting_model,
        "RandomForest": random_forest_model,
        "LogisticRegression": logistic_regression_model,
    }


def compute_top_decile_lift(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    top_frac: float = 0.2,
) -> float:
    """Mesure combien de fois mieux que le hasard on repère les partants dans les 20 % plus risqués."""
    total_players = len(y_true)
    if total_players == 0 or y_true.sum() == 0:
        return 1.0

    # On prend les indices des joueurs avec les plus grandes probabilités de départ.
    top_group_size = max(1, int(round(total_players * top_frac)))
    highest_risk_indexes = np.argsort(y_prob)[::-1][:top_group_size]

    # Part de tous les vrais départs attrapés dans ce groupe prioritaire.
    captured_churners_ratio = float(y_true[highest_risk_indexes].sum()) / float(y_true.sum())
    return round(captured_churners_ratio / top_frac, 2)


def benchmark_and_select_champion(
    train_features: pd.DataFrame,
    train_labels: np.ndarray,
    test_features: pd.DataFrame,
    test_labels: pd.DataFrame | np.ndarray,
    random_state: int = 42,
) -> tuple[str, dict[str, dict[str, Any]], dict[str, float]]:
    """Compare les 3 modèles sur Train (validation croisée), garde le meilleur et vérifie sur Test."""
    candidate_models = build_candidate_models(random_state=random_state)

    # On choisit jusqu'à 5 groupes de validation équilibrés (sans jamais avoir plus de groupes que de cas).
    count_stayed = int((train_labels == 0).sum())
    count_churned = int((train_labels == 1).sum())
    smallest_class_count = min(count_stayed, count_churned)
    number_of_folds = max(2, min(5, smallest_class_count))
    cross_validation_splitter = StratifiedKFold(
        n_splits=number_of_folds,
        shuffle=True,
        random_state=random_state,
    )

    benchmark: dict[str, dict[str, Any]] = {}
    champion_model_name = ""
    best_cross_val_auc = -1.0
    champion_pipeline: Pipeline | None = None

    for model_name, model_pipeline in candidate_models.items():
        # Étape A : On obtient des prédictions honnêtes sur Train (chaque joueur est noté sans avoir été vu).
        cross_val_probabilities_matrix = cross_val_predict(
            model_pipeline,
            train_features,
            train_labels,
            cv=cross_validation_splitter,
            method="predict_proba",
            n_jobs=1,
        )
        cross_val_churn_probabilities = cross_val_probabilities_matrix[:, 1]
        cross_val_roc_auc = float(roc_auc_score(train_labels, cross_val_churn_probabilities))

        # Étape B : On cherche le seuil (entre 45 % et 70 %) qui donne le meilleur score F1 sur Train.
        best_decision_threshold = 0.5
        best_f1_score = -1.0
        for candidate_threshold in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
            predicted_churn_flags = (cross_val_churn_probabilities >= candidate_threshold).astype(int)
            current_f1_score = float(f1_score(train_labels, predicted_churn_flags, zero_division=0))
            if current_f1_score > best_f1_score:
                best_f1_score = current_f1_score
                best_decision_threshold = candidate_threshold

        # Étape C : On entraîne le modèle sur tout le Train et on le note UNE fois sur le Test vierge.
        model_pipeline.fit(train_features, train_labels)
        train_churn_probabilities = model_pipeline.predict_proba(train_features)[:, 1]
        test_churn_probabilities = model_pipeline.predict_proba(test_features)[:, 1]

        test_predictions_default = (test_churn_probabilities >= 0.5).astype(int)
        test_predictions_calibrated = (test_churn_probabilities >= best_decision_threshold).astype(int)

        test_roc_auc = float(roc_auc_score(test_labels, test_churn_probabilities))
        train_roc_auc = float(roc_auc_score(train_labels, train_churn_probabilities))
        calibrated_precision = float(precision_score(test_labels, test_predictions_calibrated, zero_division=0))
        calibrated_recall = float(recall_score(test_labels, test_predictions_calibrated, zero_division=0))

        benchmark[model_name] = {
            "cv_roc_auc": round(cross_val_roc_auc, 4),
            "train_roc_auc": round(train_roc_auc, 4),
            "test_roc_auc": round(test_roc_auc, 4),
            # Écart Train - Test : s'il est trop grand, le modèle a appris par cœur.
            "overfit_gap_auc": round(train_roc_auc - test_roc_auc, 4),
            "accuracy_at_0_5": round(float(accuracy_score(test_labels, test_predictions_default)), 4),
            "precision_at_0_5": round(float(precision_score(test_labels, test_predictions_default, zero_division=0)), 4),
            "recall_at_0_5": round(float(recall_score(test_labels, test_predictions_default, zero_division=0)), 4),
            "f1_at_0_5": round(float(f1_score(test_labels, test_predictions_default, zero_division=0)), 4),
            "calibrated_threshold": best_decision_threshold,
            "precision_at_calibrated": round(calibrated_precision, 4),
            "recall_at_calibrated": round(calibrated_recall, 4),
            "top_20pct_lift": compute_top_decile_lift(test_labels, test_churn_probabilities, top_frac=0.2),
        }

        # On choisit le champion uniquement grâce à sa note de validation croisée (jamais le Test).
        if cross_val_roc_auc > best_cross_val_auc:
            best_cross_val_auc = cross_val_roc_auc
            champion_model_name = model_name
            champion_pipeline = model_pipeline

    # Étape D : On mesure quelles colonnes pèsent le plus dans les décisions du champion.
    # On mélange une colonne à la fois et on regarde de combien la note baisse.
    assert champion_pipeline is not None
    permutation_result = permutation_importance(
        champion_pipeline,
        test_features,
        test_labels,
        scoring="roc_auc",
        n_repeats=3,
        random_state=random_state,
    )
    importance_series = pd.Series(permutation_result.importances_mean, index=CHURN_FEATURES)
    most_important_features = importance_series.sort_values(ascending=False).head(8)

    feature_importance_map: dict[str, float] = {}
    for feature_name, importance_drop in most_important_features.items():
        feature_importance_map[feature_name] = round(float(importance_drop), 4)

    return champion_model_name, benchmark, feature_importance_map
