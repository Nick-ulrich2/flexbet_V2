"""Segmentation automatique des joueurs en 4 profils métier (K-Means).

Ce module regroupe des joueurs qui ont des habitudes proches pour permettre aux
équipes marketing d'adapter leurs messages (ex : un VIP ne reçoit pas le même SMS
qu'un joueur occasionnel).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import silhouette_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from app.ml.preprocessing import SEGMENT_FEATURES


def _log1p_non_neg(x: np.ndarray) -> np.ndarray:
    """Écrase les très gros montants (mises, points) pour éviter qu'un seul VIP écrase le groupe."""
    return np.log1p(np.clip(x, 0.0, None))


def _signed_log1p(x: np.ndarray) -> np.ndarray:
    """Fait la même compression logarithmique sur le GGR tout en conservant le signe (+ ou -)."""
    return np.sign(x) * np.log1p(np.abs(x))


def build_segmentation_pipeline(random_state: int = 42) -> Pipeline:
    """Assemble nettoyage, imputation, mise à l'échelle et K-Means (4 clusters)."""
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
            # Indispensable pour K-Means qui calcule des distances géométriques.
            ("scaler", StandardScaler()),
            ("kmeans", KMeans(n_clusters=4, random_state=random_state, n_init=15)),
        ]
    )


def assign_persona_names(df: pd.DataFrame) -> dict[int, str]:
    """Donne un nom métier compréhensible à chaque numéro de cluster (0 à 3)."""
    stats = df.groupby("cluster")[["total_ggr_usd", "casino_share_ratio", "loyalty_points"]].mean()
    remaining = set(stats.index.tolist())
    persona_map: dict[int, str] = {}

    # 1. Le groupe qui génère le plus de revenu moyen devient « VIP ».
    vip_id = int(stats.loc[list(remaining), "total_ggr_usd"].idxmax())
    persona_map[vip_id] = "VIP / High-Rollers à Sécuriser"
    remaining.remove(vip_id)

    # 2. Parmi les restants, celui avec la plus forte part casino/crash.
    casino_id = int(stats.loc[list(remaining), "casino_share_ratio"].idxmax())
    persona_map[casino_id] = "Passionnés Casino & Crash Games"
    remaining.remove(casino_id)

    # 3. Ensuite celui qui cumule le plus de points de fidélité.
    loyal_id = int(stats.loc[list(remaining), "loyalty_points"].idxmax())
    persona_map[loyal_id] = "Parieurs Sportifs Fidèles"
    remaining.remove(loyal_id)

    # 4. Le dernier groupe rassemble les parieurs sportifs les plus irréguliers.
    volatile_id = int(remaining.pop())
    persona_map[volatile_id] = "Parieurs Sportifs Volatils (À Fidéliser)"
    return persona_map


def segment_players(
    df: pd.DataFrame,
    random_state: int = 42,
) -> tuple[Pipeline, float, dict[int, str]]:
    """Exécute K-Means sur `df`, ajoute `cluster` et `persona`, et renvoie le score Silhouette."""
    seg_pipeline = build_segmentation_pipeline(random_state=random_state)
    df["cluster"] = seg_pipeline.fit_predict(df[SEGMENT_FEATURES])

    # Le score de Silhouette (entre -1 et 1) indique si les groupes sont bien séparés.
    x_scaled = seg_pipeline[:-1].transform(df[SEGMENT_FEATURES])
    sil_score = float(silhouette_score(x_scaled, df["cluster"]))

    persona_map = assign_persona_names(df)
    df["persona"] = df["cluster"].map(persona_map)
    return seg_pipeline, sil_score, persona_map
