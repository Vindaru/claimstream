"""Two versions of the claim-risk model, so the tests can compare a champion and a challenger.

  * v1 champion: logistic regression on the approved features. Simple, monotonic, explainable per member.
  * v2 challenger: gradient-boosted trees on the same features plus ZIP area. Usually a higher AUC, which is
    exactly why it needs testing before anyone ships it.
The score is the predicted probability of a high-cost claim next year x 100, rounded to a whole number (0-100).
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from data import CHALLENGER_EXTRA, FEATURES, TARGET

NUMERIC = ["age", "tenure_years", "prior_claims_12m", "chronic_conditions", "er_visits_12m"]


@dataclass
class RiskModel:
    name: str
    features: list
    pipeline: Pipeline
    limits: dict = field(default_factory=dict)  # valid input ranges, checked before scoring

    def validate(self, df: pd.DataFrame):
        missing = [c for c in self.features if c not in df.columns]
        if missing:
            raise ValueError(f"missing input fields: {missing}")
        for col in NUMERIC:
            values = pd.to_numeric(df[col], errors="coerce")
            if values.isna().any():
                raise ValueError(f"{col} must be a number")
            lo, hi = self.limits.get(col, (-np.inf, np.inf))
            if ((values < lo) | (values > hi)).any():
                raise ValueError(f"{col} outside the valid range {lo}-{hi}")

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        self.validate(df)
        return self.pipeline.predict_proba(df[self.features])[:, 1]

    def score(self, df: pd.DataFrame) -> np.ndarray:
        return np.rint(self.predict_proba(df) * 100).astype(int)


LIMITS = {"age": (0, 120), "tenure_years": (0, 80), "prior_claims_12m": (0, 100), "chronic_conditions": (0, 20),
          "er_visits_12m": (0, 100)}


def train_champion(train: pd.DataFrame) -> RiskModel:
    cats = ["plan_type", "state"]
    pre = ColumnTransformer([("num", StandardScaler(), NUMERIC),
                             ("cat", OneHotEncoder(handle_unknown="ignore"), cats)])
    pipe = Pipeline([("pre", pre), ("clf", LogisticRegression(max_iter=1000))]).fit(train[FEATURES], train[TARGET])
    return RiskModel("v1-logistic", list(FEATURES), pipe, LIMITS)


def train_challenger(train: pd.DataFrame) -> RiskModel:
    feats = FEATURES + CHALLENGER_EXTRA
    cats = ["plan_type", "state"] + CHALLENGER_EXTRA
    pre = ColumnTransformer([("num", "passthrough", NUMERIC),
                             ("cat", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1), cats)])
    clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=80,
                                         categorical_features=list(range(len(NUMERIC), len(NUMERIC) + len(cats))),
                                         random_state=0)
    pipe = Pipeline([("pre", pre), ("clf", clf)]).fit(train[feats], train[TARGET])
    return RiskModel("v2-boosted+zip", feats, pipe, LIMITS)
