"""End-to-end experiment orchestration with a sealed final test."""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from threadpoolctl import threadpool_limits

from prepayguard import __version__
from prepayguard.artifacts import (
    ensure_output_available,
    staged_output_directory,
    verify_artifact_bundle,
    write_artifact_manifest,
)
from prepayguard.config import AppConfig, validate_config
from prepayguard.data.schema import validate_and_canonicalize_panel
from prepayguard.evaluation.bootstrap import clustered_brier_difference
from prepayguard.evaluation.metrics import evaluate_probabilities
from prepayguard.features import add_point_in_time_features
from prepayguard.labels import build_landmarks
from prepayguard.models.competing import CompetingRiskModel, PSABenchmark
from prepayguard.reporting import write_json, write_model_card, write_validation_report
from prepayguard.splits import temporal_splits
from prepayguard.validation.gates import promotion_gate
from prepayguard.valuation import valuation_summary

DATA_MODES = {"licensed_real_data", "public_proxy_data", "synthetic"}
RUN_ID_SCHEMA_VERSION = "2"


def _stable_run_id(config: AppConfig, data_mode: str, panel: pd.DataFrame) -> str:
    return _run_id_from_fingerprint(config, data_mode, _data_fingerprint(panel))


def _run_id_from_fingerprint(config: AppConfig, data_mode: str, data_fingerprint: str) -> str:
    payload = {
        "run_id_schema_version": RUN_ID_SCHEMA_VERSION,
        "package_version": __version__,
        "config": asdict(config),
        "data_mode": data_mode,
        "data_fingerprint_sha256": data_fingerprint,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _data_fingerprint(panel: pd.DataFrame) -> str:
    """Hash full canonical content, dtypes, and columns independent of row order."""

    ordered_columns = sorted(panel.columns)
    ordered = panel.sort_values(["loan_id", "report_month"], kind="mergesort")[
        ordered_columns
    ].reset_index(drop=True)
    digest = hashlib.sha256()
    digest.update(json.dumps(ordered_columns).encode("utf-8"))
    digest.update(
        json.dumps([str(ordered[name].dtype) for name in ordered_columns]).encode("utf-8")
    )
    digest.update(pd.util.hash_pandas_object(ordered, index=False).to_numpy().tobytes())
    return digest.hexdigest()


def _model_metrics(
    frame: pd.DataFrame, models: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], dict[str, np.ndarray]]:
    probabilities: dict[str, np.ndarray] = {}
    metrics: dict[str, dict[str, Any]] = {}
    for name, model in models.items():
        probability = model.predict_proba(frame)
        probabilities[name] = probability
        metrics[name] = evaluate_probabilities(frame, probability)
    return metrics, probabilities


def run_experiment(
    panel: pd.DataFrame,
    config: AppConfig,
    output_dir: str | Path,
    data_mode: str,
) -> dict[str, Any]:
    ensure_output_available(output_dir)
    if data_mode not in DATA_MODES:
        raise ValueError(f"data_mode must be one of {sorted(DATA_MODES)}")
    validate_config(config)
    panel, validation = validate_and_canonicalize_panel(panel)
    actual_end = panel["report_month"].max().to_period("M")
    required_end = (
        pd.Timestamp(config.splits.final_test_end).to_period("M") + config.experiment.horizon_months
    )
    if actual_end < required_end:
        raise ValueError(
            "Observed panel end does not cover the full final-test label horizon; "
            f"actual_end={actual_end}, required_end={required_end}"
        )
    featured = add_point_in_time_features(panel)
    landmarks = build_landmarks(featured, config.experiment.horizon_months)
    split = temporal_splits(landmarks, config.splits)

    # Bound native BLAS/OpenMP pools so local laptops and shared CI runners do
    # not oversubscribe while fitting the reference experiment.
    with threadpool_limits(limits=1):
        psa = PSABenchmark().fit(split["train"])
        linear = CompetingRiskModel("linear", config.experiment.seed).fit(split["train"])
        challenger = CompetingRiskModel(
            "challenger", config.experiment.seed, config.challenger
        ).fit(split["train"])
        linear.fit_calibrator(split["calibration"])
        challenger.fit_calibrator(split["calibration"])
    models = {"psa": psa, "linear": linear, "challenger": challenger}

    calibration_metrics, _ = _model_metrics(split["calibration"], models)
    selected_baseline = min(
        ("psa", "linear"), key=lambda name: calibration_metrics[name]["multiclass_brier"]
    )
    hard_metrics, hard_probabilities = _model_metrics(split["hard_test"], models)
    hard_bootstrap = clustered_brier_difference(
        split["hard_test"],
        hard_probabilities[selected_baseline],
        hard_probabilities["challenger"],
        config.experiment.bootstrap_replicates,
        config.experiment.seed + 1,
    )
    gate = promotion_gate(
        hard_metrics[selected_baseline], hard_metrics["challenger"], hard_bootstrap, config.gates
    )
    final_results: dict[str, Any] = {"status": "LOCKED_GATE_FAILED"}
    final_probabilities: dict[str, np.ndarray] | None = None
    if gate["passed"]:
        final_metrics, final_probabilities = _model_metrics(split["final_test"], models)
        final_bootstrap = clustered_brier_difference(
            split["final_test"],
            final_probabilities[selected_baseline],
            final_probabilities["challenger"],
            config.experiment.bootstrap_replicates,
            config.experiment.seed + 2,
        )
        final_results = {
            "status": "UNLOCKED_AFTER_GATE",
            **final_metrics,
            "bootstrap": final_bootstrap,
        }

    if final_probabilities is not None:
        valuation_probability = final_probabilities["challenger"]
        valuation_frame = split["final_test"]
        valuation_source = "promoted_challenger_final_test"
    else:
        valuation_probability = hard_probabilities[selected_baseline]
        valuation_frame = split["hard_test"]
        valuation_source = f"nonpromoted_fallback_{selected_baseline}_hard_test"
    data_fingerprint = _data_fingerprint(panel)
    run_id = _run_id_from_fingerprint(config, data_mode, data_fingerprint)
    results: dict[str, Any] = {
        "experiment": {
            "name": config.experiment.name,
            "run_id": run_id,
            "data_mode": data_mode,
            "seed": config.experiment.seed,
            "horizon_months": config.experiment.horizon_months,
            "data_fingerprint_sha256": data_fingerprint,
            "created_at_utc": datetime.now(UTC).isoformat(),
        },
        "data_validation": asdict(validation),
        "landmarks": {
            "rows": int(len(landmarks)),
            "loans": int(landmarks["loan_id"].nunique()),
            "split_rows": {name: int(len(value)) for name, value in split.items()},
        },
        "splits": asdict(config.splits),
        "baseline_selection": {
            "period": "calibration",
            "candidates": {
                name: calibration_metrics[name]["multiclass_brier"] for name in ("psa", "linear")
            },
        },
        "selected_baseline": selected_baseline,
        "hard_test": {**hard_metrics, "bootstrap": hard_bootstrap},
        "promotion_gate": gate,
        "final_test": final_results,
        "valuation": valuation_summary(
            valuation_probability,
            config.valuation,
            valuation_frame["current_upb"].to_numpy(dtype=float),
            probability_source=valuation_source,
        ),
        "reproducibility": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "config": asdict(config),
        },
    }
    with staged_output_directory(output_dir) as output:
        write_json(output / "results.json", results)
        write_validation_report(output / "validation_report.md", results)
        write_model_card(output / "model_card.md", results)
        joblib.dump(models, output / "models.joblib", compress=3)
        write_artifact_manifest(
            output,
            run_id=run_id,
            data_fingerprint=data_fingerprint,
            final_test_unlocked=bool(gate["passed"]),
        )
        verify_artifact_bundle(output)
    return results
