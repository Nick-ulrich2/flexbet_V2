"""Classement automatique des joueurs en 4 grands profils (algorithme K-Means).

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/ml/churn_engine.py` (étape 2 de l'entraînement ML),
  déclenché depuis la page `/dashboard` (« Recalculer les risques » ou import CSV).
- D'où viennent les données ? Du tableau déjà nettoyé par `preprocessing.py`.
- Où va le résultat ? Les colonnes `cluster` (0 à 3) et `persona` (nom métier)
  sont enregistrées dans `player_churn_scores`, puis utilisées dans le menu
  déroulant des profils sur `/dashboard` et dans le ciblage de `/campaigns`.
- En cas de bug, quoi vérifier en premier ? Que les colonnes de `SEGMENT_FEATURES`
  existent et que le dataset contient au moins 4 joueurs différents.

Le but métier est simple : un gros joueur VIP ne reçoit pas le même SMS qu'un
joueur occasionnel.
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


def _log1p_non_neg(values: np.ndarray) -> np.ndarray:
    """Réduit l'écart entre les très gros montants et les petits (mises, points).

    Sans cette étape, un seul joueur qui mise 50 000 $ ferait croire au modèle
    que tous les autres joueurs sont identiques.
    """
    values_without_negatives = np.clip(values, 0.0, None)
    return np.log1p(values_without_negatives)


def _signed_log1p(values: np.ndarray) -> np.ndarray:
    """Fait la même réduction sur le bénéfice (GGR), tout en gardant le signe + ou -."""
    return np.sign(values) * np.log1p(np.abs(values))


def build_segmentation_pipeline(random_state: int = 42) -> Pipeline:
    """Assemble toutes les étapes qui fabriquent nos 4 groupes de joueurs."""
    non_negative_log_columns = [
        "bets_placed_total",
        "avg_bet_amount_usd",
        "days_since_last_activity",
        "gaming_sessions_per_week",
        "loyalty_points",
    ]

    column_transformations = ColumnTransformer(
        transformers=[
            (
                "compress_positive_amounts",
                FunctionTransformer(_log1p_non_neg),
                non_negative_log_columns,
            ),
            (
                "keep_ratio_between_0_and_1",
                FunctionTransformer(np.clip, kw_args={"a_min": 0, "a_max": 1}),
                ["casino_share_ratio"],
            ),
            (
                "compress_signed_ggr",
                FunctionTransformer(_signed_log1p),
                ["total_ggr_usd"],
            ),
        ],
        remainder="drop",
    )

    return Pipeline(
        steps=[
            ("prepare_columns", column_transformations),
            # Remplit les éventuelles cases vides par la médiane (robuste aux gros montants).
            ("fill_missing_with_median", SimpleImputer(strategy="median")),
            # Met toutes les colonnes à la même échelle (obligatoire pour K-Means).
            ("standard_scaler", StandardScaler()),
            # Coupe les joueurs en 4 groupes qui se ressemblent le plus possible.
            ("kmeans_4_groups", KMeans(n_clusters=4, random_state=random_state, n_init=15)),
        ]
    )


def assign_persona_names(players_table: pd.DataFrame) -> dict[int, str]:
    """Remplace les numéros de groupe (0, 1, 2, 3) par des noms faciles à lire."""
    group_averages = players_table.groupby("cluster")[
        ["total_ggr_usd", "casino_share_ratio", "loyalty_points"]
    ].mean()

    remaining_group_ids = set(group_averages.index.tolist())
    group_id_to_profile_name: dict[int, str] = {}

    # 1. Le groupe qui rapporte le plus d'argent en moyenne devient « VIP ».
    vip_group_id = int(group_averages.loc[list(remaining_group_ids), "total_ggr_usd"].idxmax())
    group_id_to_profile_name[vip_group_id] = "VIP / High-Rollers à Sécuriser"
    remaining_group_ids.remove(vip_group_id)

    # 2. Parmi ceux qui restent, le groupe qui joue le plus au casino/crash.
    casino_group_id = int(group_averages.loc[list(remaining_group_ids), "casino_share_ratio"].idxmax())
    group_id_to_profile_name[casino_group_id] = "Passionnés Casino & Crash Games"
    remaining_group_ids.remove(casino_group_id)

    # 3. Parmi les 2 derniers, celui qui a le plus de points de fidélité.
    loyal_group_id = int(group_averages.loc[list(remaining_group_ids), "loyalty_points"].idxmax())
    group_id_to_profile_name[loyal_group_id] = "Parieurs Sportifs Fidèles"
    remaining_group_ids.remove(loyal_group_id)

    # 4. Le tout dernier groupe regroupe les parieurs les moins réguliers.
    volatile_group_id = int(remaining_group_ids.pop())
    group_id_to_profile_name[volatile_group_id] = "Parieurs Sportifs Volatils (À Fidéliser)"

    return group_id_to_profile_name


def segment_players(
    players_table: pd.DataFrame,
    random_state: int = 42,
) -> tuple[Pipeline, float, dict[int, str]]:
    """Lance le classement en 4 groupes, ajoute 'cluster' et 'persona', et note la qualité."""
    segmentation_pipeline = build_segmentation_pipeline(random_state=random_state)

    # On calcule à quel groupe (0, 1, 2 ou 3) appartient chaque joueur.
    players_table["cluster"] = segmentation_pipeline.fit_predict(players_table[SEGMENT_FEATURES])

    # Le score Silhouette (de -1 à 1) dit si nos 4 groupes sont bien séparés (plus c'est haut, mieux c'est).
    preparation_steps_only = segmentation_pipeline[:-1]
    prepared_features = preparation_steps_only.transform(players_table[SEGMENT_FEATURES])
    silhouette_quality_score = float(silhouette_score(prepared_features, players_table["cluster"]))

    # On donne un vrai nom métier à chaque numéro de groupe.
    group_id_to_profile_name = assign_persona_names(players_table)
    players_table["persona"] = players_table["cluster"].map(group_id_to_profile_name)

    return segmentation_pipeline, silhouette_quality_score, group_id_to_profile_name
