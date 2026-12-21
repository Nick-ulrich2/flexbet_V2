"""Comparaison et sélection du meilleur modèle de prédiction de départ (churn).

On met 3 algorithmes en compétition sur exactement le même jeu de test jamais vu
pendant l'entraînement : on choisit le gagnant sur la métrique ROC-AUC.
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
from sklearn.pipeline import Pipeline

from app.ml.preprocessing import CHURN_FEATURES, build_churn_preprocessor


def build_candidate_models(random_state: int = 42) -> dict[str, Pipeline]:
    """Prépare nos 3 modèles candidats avec une régularisation contre le par-cœur (overfitting)."""
    return {
        # Boosting moderne (cousin de LightGBM) : très fort sur tableaux de données.
        "HistGradientBoosting": Pipeline(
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
        ),
        # Forêt aléatoire : robuste, stable et souvent excellente sur données clients.
        "RandomForest": Pipeline(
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
        ),
        # Modèle linéaire simple : sert de repère (baseline) et exige des variables standardisées.
        "LogisticRegression": Pipeline(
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
        ),
    }


def compute_top_decile_lift(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    top_frac: float = 0.2,
) -> float:
    """Mesure combien de fois mieux que le hasard on repère les partants dans le Top 20 %."""
    n = len(y_true)
    if n == 0 or y_true.sum() == 0:
        return 1.0
    k = max(1, int(round(n * top_frac)))
    top_idx = np.argsort(y_prob)[::-1][:k]
    capture_rate = float(y_true[top_idx].sum()) / float(y_true.sum())
    return round(capture_rate / top_frac, 2)


def benchmark_and_select_champion(
    x_train: pd.DataFrame,
    y_train: np.ndarray,
    x_test: pd.DataFrame,
    y_test: np.ndarray,
    random_state: int = 42,
) -> tuple[str, dict[str, dict[str, Any]], dict[str, float]]:
    """Entraîne les 3 candidats, calcule leurs notes et explique les variables les plus influentes."""
    candidates = build_candidate_models(random_state=random_state)
    benchmark: dict[str, dict[str, Any]] = {}
    best_name = ""
    best_auc = -1.0
    best_eval_pipe: Pipeline | None = None

    for name, pipe in candidates.items():
        pipe.fit(x_train, y_train)
        train_probs = pipe.predict_proba(x_train)[:, 1]
        test_probs = pipe.predict_proba(x_test)[:, 1]
        test_preds = (test_probs >= 0.5).astype(int)

        auc_test = float(roc_auc_score(y_test, test_probs))
        auc_train = float(roc_auc_score(y_train, train_probs))

        # On cherche le seuil de décision qui donne le meilleur compromis Précision / Rappel (F1).
        best_thr, best_f1_thr, prec_thr, rec_thr = 0.5, 0.0, 0.0, 0.0
        for thr in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
            cand_preds = (test_probs >= thr).astype(int)
            cand_f1 = float(f1_score(y_test, cand_preds, zero_division=0))
            if cand_f1 >= best_f1_thr:
                best_f1_thr = cand_f1
                best_thr = thr
                prec_thr = float(precision_score(y_test, cand_preds, zero_division=0))
                rec_thr = float(recall_score(y_test, cand_preds, zero_division=0))

        benchmark[name] = {
            "train_roc_auc": round(auc_train, 4),
            "test_roc_auc": round(auc_test, 4),
            # Écart Train-Test : s'il est trop grand, le modèle apprend par cœur.
            "overfit_gap_auc": round(auc_train - auc_test, 4),
            "accuracy_at_0_5": round(float(accuracy_score(y_test, test_preds)), 4),
            "precision_at_0_5": round(float(precision_score(y_test, test_preds, zero_division=0)), 4),
            "recall_at_0_5": round(float(recall_score(y_test, test_preds, zero_division=0)), 4),
            "f1_at_0_5": round(float(f1_score(y_test, test_preds, zero_division=0)), 4),
            "calibrated_threshold": best_thr,
            "precision_at_calibrated": round(prec_thr, 4),
            "recall_at_calibrated": round(rec_thr, 4),
            "top_20pct_lift": compute_top_decile_lift(y_test, test_probs, top_frac=0.2),
        }
        if auc_test > best_auc:
            best_auc = auc_test
            best_name = name
            best_eval_pipe = pipe

    # Importance par permutation : on mélange une colonne à la fois pour voir combien la note chute.
    assert best_eval_pipe is not None
    perm = permutation_importance(
        best_eval_pipe,
        x_test,
        y_test,
        scoring="roc_auc",
        n_repeats=3,
        random_state=random_state,
    )
    top_drivers = (
        pd.Series(perm.importances_mean, index=CHURN_FEATURES)
        .sort_values(ascending=False)
        .head(8)
    )
    top_drivers_dict = {feat: round(float(val), 4) for feat, val in top_drivers.items()}
    return best_name, benchmark, top_drivers_dict
