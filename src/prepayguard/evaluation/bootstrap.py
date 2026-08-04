"""Cluster bootstrap comparisons at the loan level."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def clustered_brier_difference(
    frame: pd.DataFrame,
    baseline_probabilities: np.ndarray,
    challenger_probabilities: np.ndarray,
    replicates: int,
    seed: int,
) -> dict[str, Any]:
    raw_target = pd.to_numeric(frame["target_class"], errors="coerce").to_numpy(dtype=float)
    if replicates <= 0:
        raise ValueError("replicates must be positive")
    expected_shape = (len(frame), 3)
    baseline_probabilities = np.asarray(baseline_probabilities, dtype=float)
    challenger_probabilities = np.asarray(challenger_probabilities, dtype=float)
    if (
        baseline_probabilities.shape != expected_shape
        or challenger_probabilities.shape != expected_shape
    ):
        raise ValueError(f"Probability matrices must both have shape {expected_shape}")
    if (
        not np.isfinite(raw_target).all()
        or not np.equal(raw_target, np.floor(raw_target)).all()
        or not set(raw_target).issubset({0.0, 1.0, 2.0})
    ):
        raise ValueError("target_class must contain only integer values 0, 1, or 2")
    target = raw_target.astype(int)
    if frame["loan_id"].isna().any() or frame["loan_id"].astype(str).str.strip().eq("").any():
        raise ValueError("loan_id must be non-null and non-empty for clustered bootstrap")
    for name, probabilities in (
        ("baseline", baseline_probabilities),
        ("challenger", challenger_probabilities),
    ):
        if (
            not np.isfinite(probabilities).all()
            or ((probabilities < 0) | (probabilities > 1)).any()
            or not np.allclose(probabilities.sum(axis=1), 1.0, atol=1e-8, rtol=0.0)
        ):
            raise ValueError(f"{name} probabilities must be finite, bounded, and normalized")
    one_hot = np.eye(3)[target]
    baseline_loss = np.sum((baseline_probabilities - one_hot) ** 2, axis=1)
    challenger_loss = np.sum((challenger_probabilities - one_hot) ** 2, axis=1)
    row_difference = challenger_loss - baseline_loss
    cluster_totals = (
        pd.DataFrame({"loan_id": frame["loan_id"].astype(str), "difference": row_difference})
        .groupby("loan_id", sort=False)["difference"]
        .agg(["sum", "count"])
    )
    if len(cluster_totals) < 2:
        raise ValueError("At least two loan clusters are required for bootstrap")
    cluster_sums = cluster_totals["sum"].to_numpy(dtype=float)
    cluster_counts = cluster_totals["count"].to_numpy(dtype=float)
    rng = np.random.default_rng(seed)
    samples = np.empty(replicates, dtype=float)
    for index in range(replicates):
        draw = rng.integers(0, len(cluster_sums), size=len(cluster_sums))
        samples[index] = cluster_sums[draw].sum() / cluster_counts[draw].sum()
    point = float(row_difference.mean())
    lower, upper = np.quantile(samples, [0.025, 0.975])
    return {
        "estimand": "challenger_minus_baseline_multiclass_brier",
        "point_estimate": point,
        "ci_95_lower": float(lower),
        "ci_95_upper": float(upper),
        "replicates": int(replicates),
        "clusters": int(len(cluster_sums)),
        "seed": int(seed),
    }
