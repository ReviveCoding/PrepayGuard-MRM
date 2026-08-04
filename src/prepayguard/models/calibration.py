"""Multiclass temperature scaling on a dedicated calibration period."""

from __future__ import annotations

import numpy as np
from scipy.optimize import minimize_scalar


class TemperatureScaler:
    def __init__(self) -> None:
        self.temperature_: float | None = None

    @staticmethod
    def _validate_probabilities(probabilities: np.ndarray) -> np.ndarray:
        values = np.asarray(probabilities, dtype=float)
        if values.ndim != 2 or values.shape[1] != 3 or len(values) == 0:
            raise ValueError("TemperatureScaler expects a non-empty n x 3 probability matrix")
        if (
            not np.isfinite(values).all()
            or ((values < 0) | (values > 1)).any()
            or not np.allclose(values.sum(axis=1), 1.0, atol=1e-8, rtol=0.0)
        ):
            raise ValueError(
                "TemperatureScaler probabilities must be finite, bounded, and normalized"
            )
        return values

    @staticmethod
    def _apply(probabilities: np.ndarray, temperature: float) -> np.ndarray:
        clipped = np.clip(np.asarray(probabilities, dtype=float), 1e-12, 1.0)
        logits = np.log(clipped) / temperature
        logits -= logits.max(axis=1, keepdims=True)
        exp = np.exp(logits)
        return exp / exp.sum(axis=1, keepdims=True)

    def fit(self, probabilities: np.ndarray, target: np.ndarray) -> TemperatureScaler:
        probabilities = self._validate_probabilities(probabilities)
        numeric_target = np.asarray(target, dtype=float)
        if numeric_target.ndim != 1 or len(probabilities) != len(numeric_target):
            raise ValueError("Probability and target lengths differ")
        if (
            not np.isfinite(numeric_target).all()
            or not np.equal(numeric_target, np.floor(numeric_target)).all()
            or not set(numeric_target).issubset({0.0, 1.0, 2.0})
        ):
            raise ValueError(
                "TemperatureScaler targets must contain only integer values 0, 1, or 2"
            )
        target = numeric_target.astype(int)

        one_hot = np.eye(3)[target]

        def objective(log_temperature: float) -> float:
            calibrated = self._apply(probabilities, float(np.exp(log_temperature)))
            return float(np.mean(np.sum((calibrated - one_hot) ** 2, axis=1)))

        result = minimize_scalar(objective, bounds=(-3.0, 3.0), method="bounded")
        if not result.success or not np.isfinite(result.fun):
            raise RuntimeError("Temperature optimization failed")
        self.temperature_ = float(np.exp(result.x))
        return self

    def transform(self, probabilities: np.ndarray) -> np.ndarray:
        if self.temperature_ is None:
            raise RuntimeError("TemperatureScaler has not been fitted")
        return self._apply(self._validate_probabilities(probabilities), self.temperature_)
