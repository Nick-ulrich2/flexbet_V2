"""Démonstrateur ML temporel V2 : fenêtre glissante 21j -> prédiction départ sous 21j."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_score, recall_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.churn_engine import prepare_usd_dataframe

TEMPORAL_FEATURES = [
    "bets_last_7d",
    "bets_prev_14d",
    "bets_trend_ratio",
    "stake_last_7d_usd",
    "stake_prev_14d_usd",
    "stake_trend_ratio",
    "active_days_21d",
    "days_since_last_event",
    "payment_failures_21d",
    "payment_failure_rate_21d",
    "deposits_21d",
    "logins_last_7d",
    "logins_prev_14d",
]


def _compute_top_lift(y_true: np.ndarray, y_prob: np.ndarray, top_frac: float = 0.2) -> float:
    n = len(y_true)
    if n == 0 or y_true.sum() == 0:
        return 1.0
    k = max(1, int(round(n * top_frac)))
    top_idx = np.argsort(y_prob)[::-1][:k]
    capture = float(y_true[top_idx].sum()) / float(y_true.sum())
    return round(capture / top_frac, 2)


def generate_synthetic_player_events(
    dataset_path: Path,
    tenant_id: str,
    n_players: int = 350,
    n_days: int = 84,
    random_state: int = 42,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Simule 84 jours d'événements datés réalistes à partir des profils USD réels."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset introuvable : {dataset_path}")

    df = prepare_usd_dataframe(pd.read_csv(dataset_path))
    rng = np.random.default_rng(random_state)

    # Échantillonnage stratifié si possible (ou complet si petit dataset)
    take = min(n_players, len(df))
    churn_pos = df[df["churn"].astype(int) == 1]
    churn_neg = df[df["churn"].astype(int) == 0]
    n_pos = min(len(churn_pos), max(take // 3, int(take * 0.35)))
    n_neg = min(len(churn_neg), take - n_pos)
    sampled = pd.concat(
        [
            churn_pos.sample(n=n_pos, random_state=random_state),
            churn_neg.sample(n=n_neg, random_state=random_state),
        ],
        ignore_index=True,
    ).sample(frac=1.0, random_state=random_state)

    end_day = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    start_day = end_day - timedelta(days=n_days - 1)

    events: list[dict[str, Any]] = []
    player_meta: dict[str, dict[str, Any]] = {}

    # Répartit des trajectoires de décrochage sur [35..80] + joueurs en décrochage final (85..95)
    for idx, row in sampled.iterrows():
        ref = str(row["user_id"])
        is_rg = str(row.get("responsible_gambling_flag", "No")).strip().lower() == "yes"
        avg_bet = max(2.0, float(row["avg_bet_amount_usd"]))
        pay_method = str(row.get("payment_method") or "EcoCash")
        sessions_pw = max(1.0, float(row["gaming_sessions_per_week"]))
        base_bet_prob = float(np.clip(sessions_pw / 10.0, 0.20, 0.72))

        is_churner = int(row["churn"]) == 1
        # Mix de décrochages passés (fenêtres train/test) et décrochages en cours (alertes à J0)
        churn_day: int | None = None
        if is_churner:
            bucket = idx % 3
            if bucket == 0:
                churn_day = int(rng.integers(max(30, n_days - 49), max(32, n_days - 23)))
            elif bucket == 1:
                churn_day = int(rng.integers(max(35, n_days - 20), n_days - 1))
            else:
                # Décrochage progressif visible dans les 14 derniers jours (pas encore parti)
                churn_day = n_days + int(rng.integers(3, 12))

        player_meta[ref] = {
            "responsible_gambling_flag": 1 if is_rg else 0,
            "payment_method": pay_method,
            "avg_bet_usd": round(avg_bet, 2),
        }

        for d in range(n_days):
            if churn_day is not None and d >= churn_day:
                continue

            cur_dt = start_day + timedelta(days=d)
            days_before_churn = (churn_day - d) if churn_day is not None else 999

            # Dégradation réaliste dans les 2 à 3 semaines avant décrochage
            if days_before_churn <= 21:
                decay_factor = max(0.18, days_before_churn / 21.0)
                day_bet_prob = base_bet_prob * decay_factor
                fail_prob = 0.24 + 0.12 * (1.0 - decay_factor)
            else:
                day_bet_prob = base_bet_prob
                fail_prob = 0.04 if is_churner else 0.02

            # Login léger indépendant
            if rng.random() < max(0.15, day_bet_prob * 0.85):
                events.append(
                    {
                        "id": f"ev_{uuid.uuid4().hex[:12]}",
                        "tenant_id": tenant_id,
                        "player_ref": ref,
                        "event_type": "login",
                        "vertical": "sportsbook",
                        "amount_usd": 0.0,
                        "payment_method": None,
                        "event_status": "success",
                        "metadata_json": json.dumps({"simulated_demo": True}),
                        "event_at_utc": (cur_dt - timedelta(minutes=15)).isoformat(),
                    }
                )

            if rng.random() < day_bet_prob:
                stake = round(float(avg_bet * rng.uniform(0.65, 1.45)), 2)
                events.append(
                    {
                        "id": f"ev_{uuid.uuid4().hex[:12]}",
                        "tenant_id": tenant_id,
                        "player_ref": ref,
                        "event_type": "bet_placed",
                        "vertical": "sportsbook",
                        "amount_usd": stake,
                        "payment_method": pay_method,
                        "event_status": "success",
                        "metadata_json": json.dumps({"simulated_demo": True}),
                        "event_at_utc": cur_dt.isoformat(),
                    }
                )
                if rng.random() < 0.35:
                    events.append(
                        {
                            "id": f"ev_{uuid.uuid4().hex[:12]}",
                            "tenant_id": tenant_id,
                            "player_ref": ref,
                            "event_type": "deposit",
                            "vertical": "wallet",
                            "amount_usd": stake,
                            "payment_method": pay_method,
                            "event_status": "success",
                            "metadata_json": json.dumps({"simulated_demo": True}),
                            "event_at_utc": (cur_dt - timedelta(minutes=5)).isoformat(),
                        }
                    )

            if rng.random() < fail_prob:
                events.append(
                    {
                        "id": f"ev_{uuid.uuid4().hex[:12]}",
                        "tenant_id": tenant_id,
                        "player_ref": ref,
                        "event_type": "payment_failed",
                        "vertical": "wallet",
                        "amount_usd": round(float(avg_bet), 2),
                        "payment_method": pay_method,
                        "event_status": "failed",
                        "metadata_json": json.dumps({"simulated_demo": True}),
                        "event_at_utc": (cur_dt + timedelta(minutes=10)).isoformat(),
                    }
                )

    return events, player_meta


def build_sliding_window_features(
    events_df: pd.DataFrame,
    cutoff_dt: pd.Timestamp,
    window_days: int = 21,
    horizon_days: int = 21,
    include_label: bool = True,
) -> pd.DataFrame:
    """Agrège les 21 jours d'habitudes avant cutoff_dt et étiquette un arrêt dans les 21j suivants."""
    win_start = cutoff_dt - pd.Timedelta(days=window_days)
    recent_start = cutoff_dt - pd.Timedelta(days=7)

    hist = events_df[(events_df["dt"] >= win_start) & (events_df["dt"] < cutoff_dt)].copy()
    if hist.empty:
        return pd.DataFrame()

    # Seuls les joueurs ayant au moins 1 pari dans la fenêtre de 21j sont suivis
    active_bets = hist[hist["event_type"] == "bet_placed"]
    tracked_players = sorted(active_bets["player_ref"].unique())
    if not tracked_players:
        return pd.DataFrame()

    fut_bets = pd.DataFrame()
    if include_label:
        fut_end = cutoff_dt + pd.Timedelta(days=horizon_days)
        fut_bets = events_df[
            (events_df["dt"] >= cutoff_dt)
            & (events_df["dt"] < fut_end)
            & (events_df["event_type"] == "bet_placed")
        ]
    future_active_set = set(fut_bets["player_ref"].unique()) if not fut_bets.empty else set()

    rows: list[dict[str, Any]] = []
    grouped = {ref: sub for ref, sub in hist.groupby("player_ref")}
    for ref in tracked_players:
        sub = grouped[ref]
        bets_sub = sub[sub["event_type"] == "bet_placed"]
        bets_7d = bets_sub[bets_sub["dt"] >= recent_start]
        bets_14d = bets_sub[bets_sub["dt"] < recent_start]

        cnt_7d = int(len(bets_7d))
        cnt_14d = int(len(bets_14d))
        stake_7d = float(bets_7d["amount_usd"].sum())
        stake_14d = float(bets_14d["amount_usd"].sum())

        logins_sub = sub[sub["event_type"] == "login"]
        logins_7d = int((logins_sub["dt"] >= recent_start).sum())
        logins_14d = int((logins_sub["dt"] < recent_start).sum())

        fails_21d = int((sub["event_type"] == "payment_failed").sum())
        deposits_21d = int((sub["event_type"] == "deposit").sum())
        active_days = int(bets_sub["dt"].dt.floor("D").nunique())
        last_ev_dt = sub["dt"].max()
        days_since_last = float((cutoff_dt - last_ev_dt).total_seconds() / 86400.0)

        bets_trend = (cnt_7d / 1.0) / ((cnt_14d / 2.0) + 0.5)
        stake_trend = (stake_7d / 1.0) / ((stake_14d / 2.0) + 1.0)
        fail_rate = fails_21d / max(1.0, float(cnt_7d + cnt_14d + fails_21d))

        rec = {
            "player_ref": ref,
            "bets_last_7d": cnt_7d,
            "bets_prev_14d": cnt_14d,
            "bets_trend_ratio": round(bets_trend, 3),
            "stake_last_7d_usd": round(stake_7d, 2),
            "stake_prev_14d_usd": round(stake_14d, 2),
            "stake_trend_ratio": round(stake_trend, 3),
            "active_days_21d": active_days,
            "days_since_last_event": round(max(0.0, days_since_last), 1),
            "payment_failures_21d": fails_21d,
            "payment_failure_rate_21d": round(fail_rate, 3),
            "deposits_21d": deposits_21d,
            "logins_last_7d": logins_7d,
            "logins_prev_14d": logins_14d,
        }
        if include_label:
            rec["churn_next_21d"] = 0 if ref in future_active_set else 1
        rows.append(rec)

    return pd.DataFrame(rows)


def _explain_temporal_reasons(row: pd.Series) -> list[str]:
    reasons: list[tuple[float, str]] = []
    if float(row["bets_trend_ratio"]) <= 0.55 and int(row["bets_prev_14d"]) >= 2:
        reasons.append((3.0, f"Baisse de fréquence paris ({int(row['bets_last_7d'])} sur 7j vs {int(row['bets_prev_14d'])} sur 14j préc.)"))
    if int(row["payment_failures_21d"]) >= 2:
        reasons.append((2.6, f"Échecs de paiement récents ({int(row['payment_failures_21d'])} sur 21j)"))
    if float(row["days_since_last_event"]) >= 5.0:
        reasons.append((2.2, f"Aucune activité récente ({row['days_since_last_event']:.0f}j depuis dernier événement)"))
    if float(row["stake_trend_ratio"]) <= 0.5 and float(row["stake_prev_14d_usd"]) >= 20.0:
        reasons.append((1.9, "Chute des mises hebdomadaires (>50%)"))
    if not reasons:
        reasons.append((0.5, "Rythme stable sur les 21 derniers jours"))
    reasons.sort(key=lambda x: x[0], reverse=True)
    return [label for _, label in reasons[:3]]


def train_and_score_temporal_churn(
    events: list[dict[str, Any]],
    player_meta: dict[str, dict[str, Any]],
    models_dir: Path,
    tenant_slug: str,
    window_days: int = 21,
    horizon_days: int = 21,
    random_state: int = 42,
) -> dict[str, Any]:
    """Entraîne un vrai modèle temporel (21j passés -> 21j futurs) et score les joueurs actifs."""
    if not events:
        raise ValueError("Aucun événement joueur disponible pour le modèle temporel.")

    events_df = pd.DataFrame(events)
    events_df["dt"] = pd.to_datetime(events_df["event_at_utc"], utc=True)
    max_dt = events_df["dt"].max() + pd.Timedelta(seconds=1)

    train_cutoffs = [max_dt - pd.Timedelta(days=d) for d in (49, 42, 35)]
    holdout_cutoff = max_dt - pd.Timedelta(days=horizon_days)

    train_frames = [
        build_sliding_window_features(events_df, c, window_days=window_days, horizon_days=horizon_days, include_label=True)
        for c in train_cutoffs
    ]
    train_df = pd.concat([f for f in train_frames if not f.empty], ignore_index=True)
    test_df = build_sliding_window_features(
        events_df, holdout_cutoff, window_days=window_days, horizon_days=horizon_days, include_label=True
    )

    if train_df.empty or test_df.empty:
        raise ValueError("Fenêtres temporelles insuffisantes pour entraîner le modèle 21j -> 21j.")

    y_train = train_df["churn_next_21d"].to_numpy()
    y_test = test_df["churn_next_21d"].to_numpy()
    if len(np.unique(y_train)) < 2 or len(np.unique(y_test)) < 2:
        raise ValueError("Les classes 0 et 1 doivent être présentes dans l'historique temporel.")

    x_train = train_df[TEMPORAL_FEATURES]
    x_test = test_df[TEMPORAL_FEATURES]

    candidates = {
        "HistGradientBoostingTemporal": Pipeline(
            steps=[
                ("imp", SimpleImputer(strategy="median")),
                (
                    "clf",
                    HistGradientBoostingClassifier(
                        max_depth=3,
                        learning_rate=0.04,
                        max_iter=120,
                        min_samples_leaf=20,
                        l2_regularization=4.0,
                        class_weight="balanced",
                        random_state=random_state,
                    ),
                ),
            ]
        ),
        "LogisticRegressionTemporal": Pipeline(
            steps=[
                ("imp", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression(max_iter=500, C=0.5, class_weight="balanced", random_state=random_state)),
            ]
        ),
    }

    benchmark: dict[str, dict[str, Any]] = {}
    best_name = ""
    best_auc = -1.0
    best_pipe: Pipeline | None = None

    for name, pipe in candidates.items():
        pipe.fit(x_train, y_train)
        tr_probs = pipe.predict_proba(x_train)[:, 1]
        te_probs = pipe.predict_proba(x_test)[:, 1]
        te_preds = (te_probs >= 0.5).astype(int)

        auc_tr = float(roc_auc_score(y_train, tr_probs))
        auc_te = float(roc_auc_score(y_test, te_probs))
        benchmark[name] = {
            "train_roc_auc": round(auc_tr, 4),
            "test_roc_auc": round(auc_te, 4),
            "overfit_gap_auc": round(auc_tr - auc_te, 4),
            "precision_at_0_5": round(float(precision_score(y_test, te_preds, zero_division=0)), 4),
            "recall_at_0_5": round(float(recall_score(y_test, te_preds, zero_division=0)), 4),
            "top_20pct_lift": _compute_top_lift(y_test, te_probs, top_frac=0.2),
        }
        if auc_te > best_auc:
            best_auc = auc_te
            best_name = name
            best_pipe = pipe

    assert best_pipe is not None
    perm = permutation_importance(best_pipe, x_test, y_test, scoring="roc_auc", n_repeats=3, random_state=random_state)
    top_drivers = {
        feat: round(float(val), 4)
        for feat, val in pd.Series(perm.importances_mean, index=TEMPORAL_FEATURES).sort_values(ascending=False).head(6).items()
    }

    # Ré-entraînement sur toutes les fenêtres datées connues (train + holdout)
    full_hist_df = pd.concat([train_df, test_df], ignore_index=True)
    prod_pipe = best_pipe.fit(full_hist_df[TEMPORAL_FEATURES], full_hist_df["churn_next_21d"].to_numpy())

    models_dir.mkdir(parents=True, exist_ok=True)
    version_tag = datetime.now(timezone.utc).strftime("temporal_v2.%Y%m%d.%H%M%S")
    artifact_path = models_dir / f"{tenant_slug}_{version_tag}.joblib"
    joblib.dump(prod_pipe, artifact_path)

    # Scoring des joueurs actifs sur les 21 derniers jours jusqu'à aujourd'hui (hors RG)
    live_df = build_sliding_window_features(
        events_df, max_dt, window_days=window_days, horizon_days=horizon_days, include_label=False
    )
    alerts: list[dict[str, Any]] = []
    if not live_df.empty:
        probs_pct = np.round(prod_pipe.predict_proba(live_df[TEMPORAL_FEATURES])[:, 1] * 100.0, 1)
        live_df["churn_21d_risk_pct"] = probs_pct
        live_df = live_df.sort_values("churn_21d_risk_pct", ascending=False)

        for _, row in live_df.iterrows():
            ref = str(row["player_ref"])
            meta = player_meta.get(ref, {})
            if meta.get("responsible_gambling_flag"):
                continue
            risk = float(row["churn_21d_risk_pct"])
            horizon = "Décrochage imminent (7-14j)" if risk >= 70.0 else (
                "Risque sous 2-3 semaines (14-21j)" if risk >= 45.0 else "Activité régulière (>21j)"
            )
            alerts.append(
                {
                    "player_ref": ref,
                    "churn_21d_risk_pct": risk,
                    "urgency_window": horizon,
                    "trend_reasons": _explain_temporal_reasons(row),
                    "bets_last_7d": int(row["bets_last_7d"]),
                    "bets_prev_14d": int(row["bets_prev_14d"]),
                    "payment_failures_21d": int(row["payment_failures_21d"]),
                    "days_since_last_event": float(row["days_since_last_event"]),
                    "payment_method": meta.get("payment_method", "Unknown"),
                    "avg_bet_usd": meta.get("avg_bet_usd", 0.0),
                }
            )

    metrics_payload = {
        "is_simulated_demo": True,
        "disclaimer": (
            "Démonstrateur temporel basé sur des séquences player_events simulées à partir des profils V1 "
            "(fenêtre 21 jours d'observation -> horizon 21 jours). Prêt à ingérer les vrais logs datés entreprise."
        ),
        "window_days": window_days,
        "horizon_days": horizon_days,
        "train_snapshots_rows": int(len(train_df)),
        "holdout_snapshot_rows": int(len(test_df)),
        "holdout_churn_rate_pct": round(float(y_test.mean() * 100.0), 1),
        "champion_model": best_name,
        "champion_metrics": benchmark[best_name],
        "benchmark": benchmark,
        "top_temporal_drivers": top_drivers,
        "active_non_rg_scored": len(alerts),
        "top_alerts": alerts[:30],
    }

    return {
        "version": version_tag,
        "model_family": "temporal_churn_21d",
        "artifact_path": str(artifact_path),
        "metrics": metrics_payload,
        "alerts": alerts,
    }
