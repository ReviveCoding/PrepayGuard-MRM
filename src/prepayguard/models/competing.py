"""PSA, linear, and nonlinear competing-risk probability models."""

from __future__ import annotations

from dataclasses import asdict
from typing import Literal

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from prepayguard.config import ChallengerConfig
from prepayguard.data.schema import CATEGORICAL_FEATURES, MODEL_FEATURES, NUMERIC_FEATURES
from prepayguard.models.calibration import TemperatureScaler


def _preprocessor(scale_numeric: bool) -> ColumnTransformer:
    numeric_steps: list[tuple[str, object]] = [("impute", SimpleImputer(strategy="median"))]
    if scale_numeric:
        numeric_steps.append(("scale", StandardScaler()))
    return ColumnTransformer(
        transformers=[
            ("numeric", Pipeline(numeric_steps), NUMERIC_FEATURES),
            (
                "categorical",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
                        ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                CATEGORICAL_FEATURES,
            ),
        ],
        remainder="drop",
        sparse_threshold=0.0,
    )


class CompetingRiskModel:
    """Three-class first-event model with post-hoc temperature calibration."""

    def __init__(
        self,
        kind: Literal["linear", "challenger"],
        seed: int,
        challenger_config: ChallengerConfig | None = None,
    ) -> None:
        self.kind = kind
        self.seed = seed
        self.challenger_config = challenger_config
        self.pipeline: Pipeline | None = None
        self.calibrator = TemperatureScaler()

    def fit(self, frame: pd.DataFrame) -> CompetingRiskModel:
        missing = set(MODEL_FEATURES + ["target_class"]) - set(frame)
        if missing:
            raise ValueError(f"Training frame is missing columns: {sorted(missing)}")
        if set(frame["target_class"].unique()) != {0, 1, 2}:
            raise ValueError("Training data must contain all three competing-risk classes")
        if self.kind == "linear":
            estimator = LogisticRegression(
                C=0.7,
                max_iter=700,
                solver="lbfgs",
                class_weight=None,
                random_state=self.seed,
            )
            preprocessor = _preprocessor(scale_numeric=True)
        elif self.kind == "challenger":
            if self.challenger_config is None:
                raise ValueError("challenger_config is required for challenger model")
            estimator = HistGradientBoostingClassifier(
                **asdict(self.challenger_config),
                loss="log_loss",
                early_stopping=False,
                random_state=self.seed,
            )
            preprocessor = _preprocessor(scale_numeric=False)
        else:
            raise ValueError(f"Unknown model kind: {self.kind}")
        self.pipeline = Pipeline([("preprocess", preprocessor), ("model", estimator)])
        self.pipeline.fit(frame[MODEL_FEATURES], frame["target_class"].astype(int))
        return self

    def fit_calibrator(self, frame: pd.DataFrame) -> CompetingRiskModel:
        raw = self.predict_proba(frame, calibrated=False)
        self.calibrator.fit(raw, frame["target_class"].to_numpy(dtype=int))
        return self

    def predict_proba(self, frame: pd.DataFrame, calibrated: bool = True) -> np.ndarray:
        if self.pipeline is None:
            raise RuntimeError("Model has not been fitted")
        raw = np.asarray(self.pipeline.predict_proba(frame[MODEL_FEATURES]), dtype=float)
        classes = np.asarray(self.pipeline.named_steps["model"].classes_, dtype=int)
        ordered = np.zeros((len(frame), 3), dtype=float)
        ordered[:, classes] = raw
        if calibrated:
            return self.calibrator.transform(ordered)
        return ordered


class PSABenchmark:
    """Twelve-month PSA age-ramp benchmark with constant competing credit risk."""

    def __init__(self) -> None:
        self.speed_: float | None = None
        self.credit_rate_: float | None = None

    @staticmethod
    def _prepay_probability(age: np.ndarray, speed: float) -> np.ndarray:
        ages = np.asarray(age, dtype=float)
        future_months = ages[:, None] + np.arange(1.0, 13.0)
        annual_cpr = np.minimum(0.002 * future_months, 0.06) * speed
        annual_cpr = np.clip(annual_cpr, 0.0, 0.999999)
        monthly_mortality = 1.0 - (1.0 - annual_cpr) ** (1.0 / 12.0)
        cumulative = 1.0 - np.prod(1.0 - monthly_mortality, axis=1)
        return np.clip(cumulative, 0.0, 0.80)

    def fit(self, frame: pd.DataFrame) -> PSABenchmark:
        target = frame["target_class"].to_numpy(dtype=int)
        age = frame["loan_age"].to_numpy(dtype=float)
        self.credit_rate_ = float(np.clip(np.mean(target == 2), 1e-4, 0.25))
        best_loss = float("inf")
        best_speed = 1.0
        for speed in np.linspace(0.25, 8.0, 156):
            prepay = self._prepay_probability(age, float(speed))
            prepay = np.minimum(prepay, 0.98 - self.credit_rate_)
            probabilities = np.column_stack(
                [1.0 - prepay - self.credit_rate_, prepay, np.full(len(frame), self.credit_rate_)]
            )
            one_hot = np.eye(3)[target]
            loss = float(np.mean(np.sum((probabilities - one_hot) ** 2, axis=1)))
            if loss < best_loss:
                best_loss = loss
                best_speed = float(speed)
        self.speed_ = best_speed
        return self

    def predict_proba(self, frame: pd.DataFrame) -> np.ndarray:
        if self.speed_ is None or self.credit_rate_ is None:
            raise RuntimeError("PSABenchmark has not been fitted")
        prepay = self._prepay_probability(frame["loan_age"].to_numpy(), self.speed_)
        prepay = np.minimum(prepay, 0.98 - self.credit_rate_)
        return np.column_stack(
            [1.0 - prepay - self.credit_rate_, prepay, np.full(len(frame), self.credit_rate_)]
        )
