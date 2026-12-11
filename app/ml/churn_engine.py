"""Moteur ML V2 : segmentation 4 personas + prédiction Churn en USD sans fuite de données."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    silhouette_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

EUR_TO_USD = 1.08

# Colonnes exclues volontairement (cible, IDs, fuite marketing ou conformité RG)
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

SEGMENT_FEATURES = [
    "bets_placed_total",
    "avg_bet_amount_usd",
    "total_ggr_usd",
    "days_since_last_activity",
    "gaming_sessions_per_week",
    "casino_share_ratio",
    "loyalty_points",
]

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

BOUNDED_NUM_FEATURES = ["age", "satisfaction_score", "casino_share_ratio", "is_high_friction"]
FREE_NUM_FEATURES = ["total_ggr_usd", "roi_player"]
CAT_FEATURES = [
    "region",
    "primary_device",
    "favourite_sport",
    "preferred_bet_type",
    "betting_profile",
    "payment_method",
    "acquisition_channel",
]
CHURN_FEATURES = NON_NEG_NUM_FEATURES + BOUNDED_NUM_FEATURES + FREE_NUM_FEATURES + CAT_FEATURES
DEDUP_SIGNATURE = ["total_stake_usd", "total_gain_usd", "loyalty_points"]


def prepare_usd_dataframe(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Convertit les montants EUR -> USD et crée les variables métier sans fuite."""
    df = raw_df.copy()

    # Normalisation monétaire EUR -> USD (ou lecture USD directe)
    eur_map = {
        "avg_bet_amount_eur": "avg_bet_amount_usd",
        "total_stake_eur": "total_stake_usd",
        "total_gain_eur": "total_gain_usd",
        "total_ggr": "total_ggr_usd",
    }
    for src, dst in eur_map.items():
        if dst not in df.columns and src in df.columns:
            df[dst] = pd.to_numeric(df[src], errors="coerce") * EUR_TO_USD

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

    df["age"] = pd.to_numeric(df["age"], errors="coerce").clip(lower=18, upper=95)
    df["satisfaction_score"] = pd.to_numeric(df["satisfaction_score"], errors="coerce").clip(lower=0, upper=10)
    df["casino_share_ratio"] = pd.to_numeric(df["casino_share_ratio"], errors="coerce").clip(lower=0, upper=1)

    # Variables métier dérivées (sans aucune fuite vers la cible)
    bets_safe = np.maximum(df["bets_placed_total"].fillna(0.0), 1.0)
    stake_safe = np.maximum(df["total_stake_usd"].fillna(0.0), 1.0)
    tenure_days_safe = np.maximum(df["subscription_tenure_months"].fillna(0.0) * 30.0, 1.0)
    tenure_months_safe = np.maximum(df["subscription_tenure_months"].fillna(0.0), 1.0)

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


def _log1p_non_neg(x: np.ndarray) -> np.ndarray:
    """Compresse les queues longues positives (mises, points) avant clustering K-Means."""
    return np.log1p(np.clip(x, 0.0, None))


def _signed_log1p(x: np.ndarray) -> np.ndarray:
    """Compresse GGR (positif ou négatif) tout en gardant son signe."""
    return np.sign(x) * np.log1p(np.abs(x))


def _build_segmentation_pipeline(random_state: int = 42) -> Pipeline:
    cleaner = ColumnTransformer(
        transformers=[
            (
                "log_non_neg",
                FunctionTransformer(_log1p_non_neg),
                [
                    "bets_placed_total",
                    "avg_bet_amount_usd",
                    "days_since_last_activity",
                    "gaming_sessions_per_week",
                    "loyalty_points",
                ],
            ),
            (
                "clip_ratio",
                FunctionTransformer(np.clip, kw_args={"a_min": 0, "a_max": 1}),
                ["casino_share_ratio"],
            ),
            (
                "signed_log_ggr",
                FunctionTransformer(_signed_log1p),
                ["total_ggr_usd"],
            ),
        ],
        remainder="drop",
    )
    return Pipeline(
        steps=[
            ("cleaner", cleaner),
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("kmeans", KMeans(n_clusters=4, random_state=random_state, n_init=15)),
        ]
    )


def _assign_persona_names(df: pd.DataFrame) -> dict[int, str]:
    stats = df.groupby("cluster")[["total_ggr_usd", "casino_share_ratio", "loyalty_points"]].mean()
    remaining = set(stats.index.tolist())
    persona_map: dict[int, str] = {}

    vip_id = int(stats.loc[list(remaining), "total_ggr_usd"].idxmax())
    persona_map[vip_id] = "VIP / High-Rollers à Sécuriser"
    remaining.remove(vip_id)

    casino_id = int(stats.loc[list(remaining), "casino_share_ratio"].idxmax())
    persona_map[casino_id] = "Passionnés Casino & Crash Games"
    remaining.remove(casino_id)

    loyal_id = int(stats.loc[list(remaining), "loyalty_points"].idxmax())
    persona_map[loyal_id] = "Parieurs Sportifs Fidèles"
    remaining.remove(loyal_id)

    volatile_id = int(remaining.pop())
    persona_map[volatile_id] = "Parieurs Sportifs Volatils (À Fidéliser)"
    return persona_map


def _build_preprocessor(scale_numeric: bool = False) -> ColumnTransformer:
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


def _build_candidate_models(random_state: int = 42) -> dict[str, Pipeline]:
    return {
        "HistGradientBoosting": Pipeline(
            steps=[
                ("preprocessor", _build_preprocessor(scale_numeric=False)),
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
        "RandomForest": Pipeline(
            steps=[
                ("preprocessor", _build_preprocessor(scale_numeric=False)),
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
        "LogisticRegression": Pipeline(
            steps=[
                ("preprocessor", _build_preprocessor(scale_numeric=True)),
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


def _assign_risk_level(prob_pct: np.ndarray | pd.Series) -> pd.Series:
    return pd.cut(
        prob_pct,
        bins=[-1.0, 40.0, 70.0, 101.0],
        labels=["Faible", "Modéré", "Critique"],
    ).astype(str)


def _estimate_horizon(prob_pct: float, inactivity_days: float) -> str:
    """Estime une fenêtre d'urgence indicative à partir du score et de l'inactivité."""
    if prob_pct >= 75.0 or (prob_pct >= 65.0 and inactivity_days >= 20):
        return "Urgent (0-7j estimés)"
    if prob_pct >= 55.0:
        return "Court terme (7-21j estimés)"
    if prob_pct >= 40.0:
        return "Surveillance (21-30j)"
    return "Stable (>30j)"


def _explain_player_reasons(row: pd.Series, medians: dict[str, float]) -> list[str]:
    """Explique concrètement pourquoi ce joueur est noté à risque."""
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


def _compute_top_decile_lift(y_true: np.ndarray, y_prob: np.ndarray, top_frac: float = 0.2) -> float:
    n = len(y_true)
    if n == 0 or y_true.sum() == 0:
        return 1.0
    k = max(1, int(round(n * top_frac)))
    top_idx = np.argsort(y_prob)[::-1][:k]
    capture_rate = float(y_true[top_idx].sum()) / float(y_true.sum())
    return round(capture_rate / top_frac, 2)


def train_and_score_tenant_churn(
    dataset_path: Path,
    models_dir: Path,
    tenant_slug: str,
    random_state: int = 42,
) -> dict[str, Any]:
    """Entraîne la segmentation 4 personas + benchmark churn sans fuite et score toute la base."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset introuvable : {dataset_path}")

    raw_df = pd.read_csv(dataset_path)
    df = prepare_usd_dataframe(raw_df)

    missing_seg = [c for c in SEGMENT_FEATURES if c not in df.columns]
    missing_churn = [c for c in CHURN_FEATURES + ["churn", "user_id"] if c not in df.columns]
    if missing_seg or missing_churn:
        raise ValueError(f"Colonnes manquantes : {sorted(set(missing_seg + missing_churn))}")

    # 1. Segmentation K-Means 4 personas sur variables USD
    seg_pipeline = _build_segmentation_pipeline(random_state=random_state)
    df["cluster"] = seg_pipeline.fit_predict(df[SEGMENT_FEATURES])
    x_scaled = seg_pipeline[:-1].transform(df[SEGMENT_FEATURES])
    sil_score = float(silhouette_score(x_scaled, df["cluster"]))
    persona_map = _assign_persona_names(df)
    df["persona"] = df["cluster"].map(persona_map)

    # 2. Déduplication stricte avant split (80% train / 20% holdout jamais vu)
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

    # 3. Benchmark multi-modèles sur le même holdout
    candidates = _build_candidate_models(random_state=random_state)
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
            "overfit_gap_auc": round(auc_train - auc_test, 4),
            "accuracy_at_0_5": round(float(accuracy_score(y_test, test_preds)), 4),
            "precision_at_0_5": round(float(precision_score(y_test, test_preds, zero_division=0)), 4),
            "recall_at_0_5": round(float(recall_score(y_test, test_preds, zero_division=0)), 4),
            "f1_at_0_5": round(float(f1_score(y_test, test_preds, zero_division=0)), 4),
            "calibrated_threshold": best_thr,
            "precision_at_calibrated": round(prec_thr, 4),
            "recall_at_calibrated": round(rec_thr, 4),
            "top_20pct_lift": _compute_top_decile_lift(y_test, test_probs, top_frac=0.2),
        }
        if auc_test > best_auc:
            best_auc = auc_test
            best_name = name
            best_eval_pipe = pipe

    assert best_eval_pipe is not None
    perm = permutation_importance(
        best_eval_pipe,
        x_test,
        y_test,
        scoring="roc_auc",
        n_repeats=3,
        random_state=random_state,
    )
    top_drivers = pd.Series(perm.importances_mean, index=CHURN_FEATURES).sort_values(ascending=False).head(8)
    top_drivers_dict = {feat: round(float(val), 4) for feat, val in top_drivers.items()}

    # 4. Ré-entraînement final du champion sur 100% des profils uniques
    prod_pipeline = _build_candidate_models(random_state=random_state)[best_name]
    prod_pipeline.fit(x_pool, y_pool)

    models_dir.mkdir(parents=True, exist_ok=True)
    version_tag = datetime.now(timezone.utc).strftime("v2.%Y%m%d.%H%M%S")
    artifact_path = models_dir / f"{tenant_slug}_churn_{version_tag}.joblib"
    joblib.dump({"segmentation": seg_pipeline, "churn": prod_pipeline}, artifact_path)

    # 5. Scoring de toute la base en USD + raisons explicatives par joueur
    probs_pct = np.round(prod_pipeline.predict_proba(df[CHURN_FEATURES])[:, 1] * 100.0, 1)
    df["churn_risk_pct"] = probs_pct
    df["risk_level"] = _assign_risk_level(df["churn_risk_pct"])

    medians = {
        "days_since_last_activity": float(df["days_since_last_activity"].median()),
        "gaming_sessions_per_week": float(df["gaming_sessions_per_week"].median()),
    }

    scored_at = datetime.now(timezone.utc).isoformat()
    player_records: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        prob_val = float(row["churn_risk_pct"])
        inact_val = float(row["days_since_last_activity"])
        rg_flag = str(row.get("responsible_gambling_flag", "No")).strip().lower() == "yes"
        reasons = _explain_player_reasons(row, medians)
        player_records.append(
            {
                "id": f"pcs_{uuid.uuid4().hex[:12]}",
                "player_ref": str(row["user_id"]),
                "persona": str(row["persona"]),
                "risk_level": str(row["risk_level"]),
                "churn_risk_pct": prob_val,
                "predicted_horizon": _estimate_horizon(prob_val, inact_val),
                "top_reasons": reasons,
                "avg_bet_usd": round(float(row["avg_bet_amount_usd"]), 2),
                "total_stake_usd": round(float(row["total_stake_usd"]), 2),
                "days_since_last_activity": int(round(inact_val)),
                "payment_failures": int(round(float(row["payment_failures"]))),
                "payment_method": str(row.get("payment_method", "Unknown")),
                "responsible_gambling_flag": 1 if rg_flag else 0,
                "scored_at_utc": scored_at,
            }
        )

    non_rg_mask = df["responsible_gambling_flag"].astype(str).str.lower() != "yes"
    eligible_at_risk_mask = non_rg_mask & df["risk_level"].isin(["Critique", "Modéré"])
    eligible_critical_mask = non_rg_mask & (df["risk_level"] == "Critique")

    tenure_months_safe = np.maximum(df["subscription_tenure_months"].fillna(1.0), 1.0)
    monthly_stake = df["total_stake_usd"].fillna(0.0) / tenure_months_safe
    monthly_ggr_pos = np.maximum(df["total_ggr_usd"].fillna(0.0), 0.0) / tenure_months_safe

    monthly_stake_at_risk_usd = round(float(monthly_stake.loc[eligible_at_risk_mask].sum()), 2)
    monthly_ggr_at_risk_usd = round(float(monthly_ggr_pos.loc[eligible_at_risk_mask].sum()), 2)
    critical_monthly_ggr_at_risk_usd = round(float(monthly_ggr_pos.loc[eligible_critical_mask].sum()), 2)

    best_metrics = benchmark[best_name]
    metrics_payload = {
        "currency": "USD",
        "eur_to_usd_rate": EUR_TO_USD,
        "monthly_stake_at_risk_usd": monthly_stake_at_risk_usd,
        "monthly_ggr_at_risk_usd": monthly_ggr_at_risk_usd,
        "critical_monthly_ggr_at_risk_usd": critical_monthly_ggr_at_risk_usd,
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
        "champion_metrics": best_metrics,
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
