"""Execute the frozen, non-production Option D model-validation protocol."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from prepayguard.data.schema import CATEGORICAL_FEATURES, MODEL_FEATURES  # noqa: E402

DATA = ROOT / "data/processed/freddie/prepayguard_one_month_ahead_modeling_v2.csv"
PROTOCOL = ROOT / "governance/model_validation_protocol_v2.json"
GOVERNANCE_RESULT = ROOT / "governance/model_validation_results_v2.json"
OUTPUT = ROOT / "outputs/model-validation-v2-option-d"
SEED = 1729
BOOTSTRAPS = 200
STATE_DIVISION = {
    "CT": "New England",
    "ME": "New England",
    "MA": "New England",
    "NH": "New England",
    "RI": "New England",
    "VT": "New England",
    "NJ": "Middle Atlantic",
    "NY": "Middle Atlantic",
    "PA": "Middle Atlantic",
    "IL": "East North Central",
    "IN": "East North Central",
    "MI": "East North Central",
    "OH": "East North Central",
    "WI": "East North Central",
    "IA": "West North Central",
    "KS": "West North Central",
    "MN": "West North Central",
    "MO": "West North Central",
    "NE": "West North Central",
    "ND": "West North Central",
    "SD": "West North Central",
    "DE": "South Atlantic",
    "DC": "South Atlantic",
    "FL": "South Atlantic",
    "GA": "South Atlantic",
    "MD": "South Atlantic",
    "NC": "South Atlantic",
    "SC": "South Atlantic",
    "VA": "South Atlantic",
    "WV": "South Atlantic",
    "AL": "East South Central",
    "KY": "East South Central",
    "MS": "East South Central",
    "TN": "East South Central",
    "AR": "West South Central",
    "LA": "West South Central",
    "OK": "West South Central",
    "TX": "West South Central",
    "AZ": "Mountain",
    "CO": "Mountain",
    "ID": "Mountain",
    "MT": "Mountain",
    "NV": "Mountain",
    "NM": "Mountain",
    "UT": "Mountain",
    "WY": "Mountain",
    "AK": "Pacific",
    "CA": "Pacific",
    "HI": "Pacific",
    "OR": "Pacific",
    "WA": "Pacific",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _partition(frame: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    return frame.loc[frame["as_of_month"].between(pd.Timestamp(start), pd.Timestamp(end))].copy()


def _fit_model(frame: pd.DataFrame) -> Pipeline:
    categorical = [feature for feature in MODEL_FEATURES if feature in CATEGORICAL_FEATURES]
    numeric = [feature for feature in MODEL_FEATURES if feature not in CATEGORICAL_FEATURES]
    preprocessor = ColumnTransformer(
        [
            ("numeric", Pipeline([("impute", SimpleImputer(strategy="median"))]), numeric),
            (
                "categorical",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
                        ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                categorical,
            ),
        ],
        remainder="drop",
        sparse_threshold=0.0,
    )
    estimator = HistGradientBoostingClassifier(
        learning_rate=0.07,
        max_iter=90,
        max_leaf_nodes=23,
        min_samples_leaf=30,
        l2_regularization=1.0,
        loss="log_loss",
        early_stopping=False,
        random_state=SEED,
    )
    pipeline = Pipeline([("preprocess", preprocessor), ("model", estimator)])
    pipeline.fit(frame[MODEL_FEATURES], frame["prepay_next_month"].astype(int))
    return pipeline


def _temperature_fit(probability: np.ndarray, target: np.ndarray) -> float:
    clipped = np.clip(probability, 1e-12, 1 - 1e-12)
    logits = np.log(clipped / (1 - clipped))

    def objective(log_temperature: float) -> float:
        temperature = float(np.exp(log_temperature))
        calibrated = 1 / (1 + np.exp(-logits / temperature))
        return float(np.mean((calibrated - target) ** 2))

    result = minimize_scalar(objective, bounds=(-3.0, 3.0), method="bounded")
    if not result.success:
        raise RuntimeError("temperature optimization failed")
    return float(np.exp(result.x))


def _temperature_apply(probability: np.ndarray, temperature: float) -> np.ndarray:
    clipped = np.clip(probability, 1e-12, 1 - 1e-12)
    logits = np.log(clipped / (1 - clipped)) / temperature
    return 1 / (1 + np.exp(-logits))


def _calibration_intercept_slope(target: np.ndarray, probability: np.ndarray) -> dict[str, Any]:
    positives = int(target.sum())
    negatives = len(target) - positives
    if positives < 2 or negatives < 2:
        return {
            "intercept": None,
            "slope": None,
            "unsupported_reason": "requires at least two observations from each target class",
        }
    clipped = np.clip(probability, 1e-8, 1 - 1e-8)
    logit = np.log(clipped / (1 - clipped))

    def objective(parameters: np.ndarray) -> float:
        fitted = 1 / (1 + np.exp(-(parameters[0] + parameters[1] * logit)))
        return float(log_loss(target, fitted, labels=[0, 1]))

    result = minimize(objective, np.array([0.0, 1.0]), method="BFGS")
    if not np.isfinite(result.fun):
        return {"intercept": None, "slope": None, "unsupported_reason": "optimization failed"}
    return {
        "intercept": float(result.x[0]),
        "slope": float(result.x[1]),
        "unsupported_reason": None,
    }


def _rank_metric(target: np.ndarray, probability: np.ndarray, metric: str) -> float | None:
    if len(np.unique(target)) < 2:
        return None
    if metric == "roc_auc":
        return float(roc_auc_score(target, probability))
    return float(average_precision_score(target, probability))


def _reliability(target: np.ndarray, probability: np.ndarray) -> list[dict[str, Any]]:
    bins = pd.qcut(probability, q=min(10, len(probability)), duplicates="drop")
    frame = pd.DataFrame({"target": target, "probability": probability, "bin": bins})
    rows = []
    for order, (_, group) in enumerate(frame.groupby("bin", observed=True), start=1):
        rows.append(
            {
                "bin": order,
                "rows": len(group),
                "events": int(group["target"].sum()),
                "observed_rate": float(group["target"].mean()),
                "predicted_rate": float(group["probability"].mean()),
            }
        )
    return rows


def _metrics(frame: pd.DataFrame, probability: np.ndarray) -> dict[str, Any]:
    target = frame["prepay_next_month"].to_numpy(dtype=int)
    result = {
        "rows": len(frame),
        "unique_loans": int(frame["loan_id"].nunique()),
        "events": int(target.sum()),
        "observed_rate": float(target.mean()),
        "predicted_rate": float(probability.mean()),
        "roc_auc": _rank_metric(target, probability, "roc_auc"),
        "pr_auc": _rank_metric(target, probability, "pr_auc"),
        "brier": float(brier_score_loss(target, probability)),
        "log_loss": float(log_loss(target, probability, labels=[0, 1])),
        "calibration": _calibration_intercept_slope(target, probability),
        "reliability": _reliability(target, probability),
    }
    return result


def _bootstrap(frame: pd.DataFrame, probability: np.ndarray) -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    loans = frame["loan_id"].astype(str).unique()
    loan_values = frame["loan_id"].astype(str).to_numpy()
    positions = {loan: np.flatnonzero(loan_values == loan) for loan in loans}
    target = frame["prepay_next_month"].to_numpy(dtype=int)
    values: dict[str, list[float]] = {
        "roc_auc": [],
        "pr_auc": [],
        "brier": [],
        "log_loss": [],
        "observed_rate": [],
        "predicted_rate": [],
    }
    for _ in range(BOOTSTRAPS):
        selected = rng.choice(loans, size=len(loans), replace=True)
        indices = np.concatenate([positions[loan] for loan in selected])
        y = target[indices]
        p = probability[indices]
        values["brier"].append(float(brier_score_loss(y, p)))
        values["log_loss"].append(float(log_loss(y, p, labels=[0, 1])))
        values["observed_rate"].append(float(y.mean()))
        values["predicted_rate"].append(float(p.mean()))
        roc = _rank_metric(y, p, "roc_auc")
        pr = _rank_metric(y, p, "pr_auc")
        if roc is not None:
            values["roc_auc"].append(roc)
        if pr is not None:
            values["pr_auc"].append(pr)
    result: dict[str, Any] = {}
    for name, samples in values.items():
        result[name] = {
            "valid_replicates": len(samples),
            "lower_95": float(np.quantile(samples, 0.025)) if samples else None,
            "upper_95": float(np.quantile(samples, 0.975)) if samples else None,
        }
    return result


def _subgroups(frame: pd.DataFrame, probability: np.ndarray) -> dict[str, list[dict[str, Any]]]:
    working = frame.copy()
    working["probability"] = probability
    working["loan_age_band"] = pd.cut(
        working["loan_age"], [-1, 3, 12, 36, np.inf], labels=["0-3", "4-12", "13-36", "37+"]
    ).astype(str)
    working["census_division"] = working["state"].map(STATE_DIVISION)
    if working["census_division"].isna().any():
        raise ValueError("model validation encountered an unmapped state")
    result: dict[str, list[dict[str, Any]]] = {}
    for field in ("loan_age_band", "census_division"):
        rows = []
        for value, group in working.groupby(field, sort=True):
            metric = _metrics(group, group["probability"].to_numpy(dtype=float))
            metric.pop("reliability")
            metric["group"] = value
            rows.append(metric)
        result[field] = rows
    return result


def _monthly(frame: pd.DataFrame, probability: np.ndarray) -> list[dict[str, Any]]:
    working = frame.copy()
    working["probability"] = probability
    rows = []
    for month, group in working.groupby(working["as_of_month"].dt.strftime("%Y-%m")):
        metric = _metrics(group, group["probability"].to_numpy(dtype=float))
        rows.append(
            {
                "month": month,
                **{
                    key: metric[key]
                    for key in (
                        "rows",
                        "unique_loans",
                        "events",
                        "observed_rate",
                        "predicted_rate",
                        "roc_auc",
                        "pr_auc",
                        "brier",
                        "log_loss",
                    )
                },
            }
        )
    return rows


def main() -> int:
    protocol = json.loads(PROTOCOL.read_bytes())
    if protocol["protocol_status"] != "FROZEN_BEFORE_FRESH_HOLDOUT_OUTCOMES":
        raise ValueError("model validation protocol was not frozen before final-outcome access")
    if _sha256(DATA) != protocol["dataset"]["sha256"]:
        raise ValueError("Option D dataset identity differs from the frozen protocol")
    if OUTPUT.exists() and any(OUTPUT.iterdir()):
        raise ValueError(f"non-production validation output is not empty: {OUTPUT}")
    if GOVERNANCE_RESULT.exists():
        raise FileExistsError(f"governance result already exists: {GOVERNANCE_RESULT}")

    frame = pd.read_csv(DATA, dtype={"loan_id": str})
    frame["as_of_month"] = pd.to_datetime(frame["as_of_month"])
    partitions = {
        "training": _partition(frame, "2019-01-01", "2022-12-01"),
        "calibration_fit": _partition(frame, "2023-02-01", "2023-06-01"),
        "calibration_evaluation": _partition(frame, "2023-08-01", "2023-12-01"),
        "fresh_final_holdout": _partition(frame, "2024-02-01", "2024-12-01"),
    }
    if any(partition.empty for partition in partitions.values()):
        raise ValueError("one or more frozen model-validation partitions is empty")
    model = _fit_model(partitions["training"])
    raw_calibration = model.predict_proba(partitions["calibration_fit"][MODEL_FEATURES])[:, 1]
    temperature = _temperature_fit(
        raw_calibration,
        partitions["calibration_fit"]["prepay_next_month"].to_numpy(dtype=int),
    )

    evaluations: dict[str, Any] = {}
    for name in ("calibration_fit", "calibration_evaluation", "fresh_final_holdout"):
        partition = partitions[name]
        raw = model.predict_proba(partition[MODEL_FEATURES])[:, 1]
        probability = _temperature_apply(raw, temperature)
        evaluations[name] = {
            "metrics": _metrics(partition, probability),
            "bootstrap_95": _bootstrap(partition, probability),
            "subgroups": _subgroups(partition, probability),
            "monthly": _monthly(partition, probability),
            "evidence_status": (
                "CALIBRATION_FIT_NOT_INDEPENDENT"
                if name == "calibration_fit"
                else "INDEPENDENT_CALIBRATION_EVALUATION"
                if name == "calibration_evaluation"
                else "FRESH_HOLDOUT_SINGLE_USE"
            ),
        }

    fresh = evaluations["fresh_final_holdout"]["metrics"]
    fresh_age = {
        row["group"]: row
        for row in evaluations["fresh_final_holdout"]["subgroups"]["loan_age_band"]
    }
    blockers = []
    if fresh["events"] < 30:
        blockers.append("fresh final holdout has fewer than 30 positive events")
    if not any(fresh_age.get(band, {}).get("rows", 0) for band in ("0-3", "4-12")):
        blockers.append("fresh final holdout contains no loan-age 0 to 12 observations")
    blockers.extend(
        [
            "only one 2019 origination cohort is governed locally",
            "no operational threshold policy exists",
            "model promotion and deployment are outside this execution authority",
        ]
    )
    result = {
        "schema_version": "1.0",
        "dataset_sha256": protocol["dataset"]["sha256"],
        "protocol_path": PROTOCOL.relative_to(ROOT).as_posix(),
        "protocol_sha256": _sha256(PROTOCOL),
        "fresh_holdout_outcomes_opened": True,
        "model_family": protocol["model"],
        "features": MODEL_FEATURES,
        "temperature": temperature,
        "partition_counts": {
            name: {
                "rows": len(partition),
                "loans": int(partition["loan_id"].nunique()),
                "events": int(partition["prepay_next_month"].sum()),
            }
            for name, partition in partitions.items()
        },
        "evaluations": evaluations,
        "threshold_metrics": {
            "status": "UNSUPPORTED",
            "reason": "No governed operational threshold policy exists.",
        },
        "calibration_status": (
            "LIMITED"
            if evaluations["calibration_evaluation"]["metrics"]["events"] < 30
            else "DEVELOPMENT_EVIDENCE_ONLY"
        ),
        "fresh_holdout_status": "LIMITED" if blockers else "ADEQUATE_NON_PROMOTIONAL_EVIDENCE",
        "promotion_status": "NOT_EXECUTED_BLOCKED",
        "promotion_blockers": blockers,
    }
    serialized = (json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    OUTPUT.joinpath("results.json").write_bytes(serialized)
    GOVERNANCE_RESULT.write_bytes(serialized)
    print(
        f"fresh_rows={fresh['rows']} fresh_events={fresh['events']} "
        f"fresh_brier={fresh['brier']:.8f} promotion={result['promotion_status']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
