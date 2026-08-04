"""Proper scores, ranking, calibration, and slice robustness."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score


def multiclass_brier(target: np.ndarray, probabilities: np.ndarray) -> float:
    raw_target = np.asarray(target, dtype=float)
    values = np.asarray(probabilities, dtype=float)
    if raw_target.ndim != 1 or len(raw_target) == 0 or values.shape != (len(raw_target), 3):
        raise ValueError("Brier inputs must be a non-empty target vector and matching n x 3 matrix")
    if (
        not np.isfinite(raw_target).all()
        or not np.equal(raw_target, np.floor(raw_target)).all()
        or not set(raw_target).issubset({0.0, 1.0, 2.0})
    ):
        raise ValueError("Brier targets must contain only 0, 1, or 2")
    coherence = probability_coherence(values)
    if not coherence["passed"]:
        raise ValueError(f"Brier probabilities are incoherent: {coherence}")
    one_hot = np.eye(3)[raw_target.astype(int)]
    return float(np.mean(np.sum((values - one_hot) ** 2, axis=1)))


def expected_calibration_error(
    target_binary: np.ndarray, probability: np.ndarray, bins: int = 10
) -> float:
    target_binary = np.asarray(target_binary, dtype=float)
    probability = np.asarray(probability, dtype=float)
    if type(bins) is not int or bins <= 0:
        raise ValueError("bins must be positive")
    if target_binary.ndim != 1 or probability.shape != target_binary.shape or len(probability) == 0:
        raise ValueError("Calibration inputs must be non-empty, equal-length vectors")
    if not np.isfinite(target_binary).all() or not set(target_binary).issubset({0.0, 1.0}):
        raise ValueError("Calibration targets must be finite binary values")
    if not np.isfinite(probability).all() or ((probability < 0) | (probability > 1)).any():
        raise ValueError("Calibration probabilities must be finite and in [0, 1]")
    edges = np.linspace(0.0, 1.0, bins + 1)
    assignments = np.minimum(np.digitize(probability, edges[1:-1]), bins - 1)
    error = 0.0
    for index in range(bins):
        mask = assignments == index
        if mask.any():
            error += float(mask.mean()) * abs(
                float(target_binary[mask].mean() - probability[mask].mean())
            )
    return float(error)


def probability_coherence(probabilities: np.ndarray, tolerance: float = 1e-8) -> dict[str, Any]:
    probabilities = np.asarray(probabilities, dtype=float)
    if probabilities.ndim != 2 or probabilities.shape[1] != 3 or len(probabilities) == 0:
        raise ValueError("Probability coherence expects a non-empty n x 3 matrix")
    if not np.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Probability tolerance must be finite and non-negative")
    finite = bool(np.isfinite(probabilities).all())
    bounded = bool(((probabilities >= -tolerance) & (probabilities <= 1.0 + tolerance)).all())
    sums = probabilities.sum(axis=1)
    normalized = bool(np.allclose(sums, 1.0, atol=tolerance, rtol=0.0))
    return {
        "finite": finite,
        "bounded": bounded,
        "normalized": normalized,
        "max_sum_error": float(np.max(np.abs(sums - 1.0))),
        "passed": bool(finite and bounded and normalized),
    }


def _safe_rank_metric(target: np.ndarray, probability: np.ndarray, metric: str) -> float | None:
    if len(np.unique(target)) < 2:
        return None
    if metric == "roc_auc":
        return float(roc_auc_score(target, probability))
    if metric == "average_precision":
        return float(average_precision_score(target, probability))
    raise ValueError(metric)


def evaluate_probabilities(
    frame: pd.DataFrame,
    probabilities: np.ndarray,
    slice_columns: tuple[str, ...] = ("rate_regime", "fico_band", "incentive_band", "state"),
) -> dict[str, Any]:
    raw_target = pd.to_numeric(frame["target_class"], errors="coerce").to_numpy(dtype=float)
    if (
        not np.isfinite(raw_target).all()
        or not np.equal(raw_target, np.floor(raw_target)).all()
        or not set(raw_target).issubset({0.0, 1.0, 2.0})
    ):
        raise ValueError("target_class must contain only integer values 0, 1, or 2")
    target = raw_target.astype(int)
    probabilities = np.asarray(probabilities, dtype=float)
    if probabilities.shape != (len(frame), 3):
        raise ValueError(f"Expected probability shape {(len(frame), 3)}, got {probabilities.shape}")
    if len(frame) == 0:
        raise ValueError("Evaluation frame must be non-empty")
    coherence = probability_coherence(probabilities)
    if not coherence["passed"]:
        raise ValueError(f"Probability matrix is incoherent: {coherence}")
    prepay_target = (target == 1).astype(int)
    credit_target = (target == 2).astype(int)
    metrics: dict[str, Any] = {
        "rows": int(len(frame)),
        "loans": int(frame["loan_id"].nunique()),
        "events": {
            "prepay": int(prepay_target.sum()),
            "credit": int(credit_target.sum()),
            "none": int((target == 0).sum()),
        },
        "multiclass_brier": multiclass_brier(target, probabilities),
        "log_loss": float(log_loss(target, probabilities, labels=[0, 1, 2])),
        "prepay_roc_auc": _safe_rank_metric(prepay_target, probabilities[:, 1], "roc_auc"),
        "prepay_average_precision": _safe_rank_metric(
            prepay_target, probabilities[:, 1], "average_precision"
        ),
        "credit_roc_auc": _safe_rank_metric(credit_target, probabilities[:, 2], "roc_auc"),
        "credit_average_precision": _safe_rank_metric(
            credit_target, probabilities[:, 2], "average_precision"
        ),
        "prepay_ece": expected_calibration_error(prepay_target, probabilities[:, 1]),
        "credit_ece": expected_calibration_error(credit_target, probabilities[:, 2]),
        "coherence": coherence,
    }
    slices: list[dict[str, Any]] = []
    one_hot = np.eye(3)[target]
    row_loss = np.sum((probabilities - one_hot) ** 2, axis=1)
    for column in slice_columns:
        if column not in frame:
            continue
        labels = frame[column].fillna("missing").astype(str).to_numpy()
        for value in sorted(set(labels)):
            mask = labels == value
            if mask.sum() < 25:
                continue
            slices.append(
                {
                    "column": column,
                    "value": value,
                    "rows": int(mask.sum()),
                    "prepay_events": int(prepay_target[mask].sum()),
                    "credit_events": int(credit_target[mask].sum()),
                    "multiclass_brier": float(row_loss[mask].mean()),
                    "prepay_ece": expected_calibration_error(
                        prepay_target[mask], probabilities[mask, 1], bins=5
                    ),
                }
            )
    metrics["slices"] = slices
    metrics["worst_slice_brier"] = max(
        (entry["multiclass_brier"] for entry in slices), default=metrics["multiclass_brier"]
    )
    return metrics
