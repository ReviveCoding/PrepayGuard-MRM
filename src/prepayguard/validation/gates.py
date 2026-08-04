"""Deterministic challenger promotion gates."""

from __future__ import annotations

from typing import Any

from prepayguard.config import GateConfig

PROMOTION_CHECK_NAMES = (
    "minimum_rows",
    "minimum_prepay_events",
    "minimum_credit_events",
    "point_brier_improvement",
    "cluster_bootstrap_noninferiority",
    "prepay_calibration_nonregression",
    "credit_calibration_nonregression",
    "maximum_aligned_slice_nonregression",
    "slice_evaluation_available",
    "probability_coherence",
)


def _slice_brier_regression(
    baseline_metrics: dict[str, Any], challenger_metrics: dict[str, Any]
) -> tuple[float, int]:
    baseline = {
        (entry["column"], entry["value"]): float(entry["multiclass_brier"])
        for entry in baseline_metrics.get("slices", [])
    }
    challenger = {
        (entry["column"], entry["value"]): float(entry["multiclass_brier"])
        for entry in challenger_metrics.get("slices", [])
    }
    if set(baseline) != set(challenger):
        raise ValueError("Baseline and challenger slice sets must match")
    return max((challenger[key] - baseline[key] for key in baseline), default=0.0), len(baseline)


def promotion_gate(
    baseline_metrics: dict[str, Any],
    challenger_metrics: dict[str, Any],
    bootstrap: dict[str, Any],
    config: GateConfig,
) -> dict[str, Any]:
    maximum_slice_regression, aligned_slice_count = _slice_brier_regression(
        baseline_metrics, challenger_metrics
    )
    checks = {
        "minimum_rows": challenger_metrics["rows"] >= config.minimum_rows,
        "minimum_prepay_events": (
            challenger_metrics["events"]["prepay"] >= config.minimum_prepay_events
        ),
        "minimum_credit_events": (
            challenger_metrics["events"]["credit"] >= config.minimum_credit_events
        ),
        "point_brier_improvement": (
            baseline_metrics["multiclass_brier"] - challenger_metrics["multiclass_brier"]
            >= config.minimum_brier_improvement
        ),
        "cluster_bootstrap_noninferiority": (
            bootstrap["ci_95_upper"] <= config.bootstrap_noninferiority_margin
        ),
        "prepay_calibration_nonregression": (
            challenger_metrics["prepay_ece"]
            <= baseline_metrics["prepay_ece"] + config.maximum_ece_regression
        ),
        "credit_calibration_nonregression": (
            challenger_metrics["credit_ece"]
            <= baseline_metrics["credit_ece"] + config.maximum_ece_regression
        ),
        "maximum_aligned_slice_nonregression": (
            maximum_slice_regression <= config.maximum_worst_slice_regression
        ),
        "slice_evaluation_available": aligned_slice_count > 0,
        "probability_coherence": bool(challenger_metrics["coherence"]["passed"]),
    }
    if tuple(checks) != PROMOTION_CHECK_NAMES:
        raise RuntimeError("Internal promotion check schema is inconsistent")
    passed = all(checks.values())
    return {
        "status": "PROMOTE_TO_FINAL" if passed else "DO_NOT_PROMOTE",
        "passed": passed,
        "checks": checks,
        "failed_checks": [name for name, value in checks.items() if not value],
        "maximum_aligned_slice_brier_regression": maximum_slice_regression,
        "aligned_slice_count": aligned_slice_count,
        "policy": {
            "minimum_rows": config.minimum_rows,
            "minimum_prepay_events": config.minimum_prepay_events,
            "minimum_credit_events": config.minimum_credit_events,
            "minimum_brier_improvement": config.minimum_brier_improvement,
            "bootstrap_noninferiority_margin": config.bootstrap_noninferiority_margin,
            "maximum_ece_regression": config.maximum_ece_regression,
            "maximum_worst_slice_regression": config.maximum_worst_slice_regression,
        },
    }
