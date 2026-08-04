"""Canonical loan-month data contract and validation."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from pandas.api.types import is_datetime64_any_dtype

EVENT_NONE = "none"
EVENT_PREPAY = "prepay"
EVENT_CREDIT = "credit"
EVENT_CENSOR = "censor"
EVENT_TYPES = {EVENT_NONE, EVENT_PREPAY, EVENT_CREDIT, EVENT_CENSOR}

REQUIRED_COLUMNS = {
    "loan_id",
    "report_month",
    "origination_month",
    "current_upb",
    "original_upb",
    "current_rate",
    "original_rate",
    "market_rate",
    "loan_age",
    "remaining_term",
    "original_term",
    "credit_score",
    "original_cltv",
    "original_dti",
    "loan_purpose",
    "state",
    "modification_flag",
    "delinquency_status",
    "estimated_current_ltv",
    "refi_incentive",
    "unemployment_rate",
    "rate_regime",
    "event_type",
}

MODEL_FEATURES = [
    "current_upb",
    "original_upb",
    "current_rate",
    "original_rate",
    "market_rate",
    "loan_age",
    "remaining_term",
    "original_term",
    "credit_score",
    "original_cltv",
    "original_dti",
    "estimated_current_ltv",
    "refi_incentive",
    "positive_incentive_12m",
    "market_rate_change_12m",
    "unemployment_rate",
    "modification_flag",
    "delinquency_status",
    "loan_purpose",
    "state",
    "rate_regime",
]

NUMERIC_FEATURES = [
    feature
    for feature in MODEL_FEATURES
    if feature not in {"delinquency_status", "loan_purpose", "state", "rate_regime"}
]
CATEGORICAL_FEATURES = ["delinquency_status", "loan_purpose", "state", "rate_regime"]


@dataclass(frozen=True)
class ValidationResult:
    rows: int
    loans: int
    start_month: str
    end_month: str
    event_counts: dict[str, int]


def canonicalize_panel(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a type-stable canonical panel without hiding malformed values."""

    if not isinstance(frame, pd.DataFrame):
        raise ValueError("Canonical panel must be a pandas DataFrame")
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"Canonical panel is missing required columns: {sorted(missing)}")
    if frame.empty:
        raise ValueError("Canonical panel is empty")
    result = frame.copy()
    loan_ids = result["loan_id"]
    if loan_ids.isna().any() or loan_ids.astype(str).str.strip().eq("").any():
        raise ValueError("loan_id must be non-null and non-empty")
    result["loan_id"] = loan_ids.astype(str).str.strip()

    for column in ("report_month", "origination_month"):
        try:
            parsed = pd.to_datetime(result[column], errors="coerce", format="mixed")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{column} must contain valid timezone-naive dates") from exc
        if not is_datetime64_any_dtype(parsed.dtype) or isinstance(
            parsed.dtype, pd.DatetimeTZDtype
        ):
            raise ValueError(f"{column} must contain valid timezone-naive dates")
        if parsed.isna().any():
            raise ValueError("report_month and origination_month must be valid dates")
        normalized = parsed.dt.to_period("M").dt.to_timestamp()
        if not bool((parsed == normalized).all()):
            raise ValueError(
                "report_month and origination_month must be normalized to month start at midnight"
            )
        result[column] = normalized

    numeric_columns = {
        "current_upb",
        "original_upb",
        "current_rate",
        "original_rate",
        "market_rate",
        "loan_age",
        "remaining_term",
        "original_term",
        "credit_score",
        "original_cltv",
        "original_dti",
        "modification_flag",
        "estimated_current_ltv",
        "refi_incentive",
        "unemployment_rate",
    }
    for column in numeric_columns:
        original = result[column]
        converted = pd.to_numeric(original, errors="coerce")
        if (original.notna() & converted.isna()).any():
            raise ValueError(f"{column} must be numeric when present")
        result[column] = converted

    for column in ("loan_purpose", "state", "delinquency_status", "rate_regime", "event_type"):
        values = result[column]
        result[column] = values.where(values.isna(), values.astype(str).str.strip())
    return result


def validate_and_canonicalize_panel(frame: pd.DataFrame) -> tuple[pd.DataFrame, ValidationResult]:
    """Canonicalize a panel and validate all cross-row invariants."""

    canonical = canonicalize_panel(frame)
    result = _validate_canonical_panel(canonical)
    return canonical, result


def validate_panel(frame: pd.DataFrame) -> ValidationResult:
    return validate_and_canonicalize_panel(frame)[1]


def _validate_canonical_panel(frame: pd.DataFrame) -> ValidationResult:
    if frame[["loan_id", "report_month"]].duplicated().any():
        raise ValueError("Duplicate (loan_id, report_month) rows detected")
    months = frame["report_month"]
    originations = frame["origination_month"]
    if (months < originations).any():
        raise ValueError("Rows before origination were detected")
    expected_loan_age = (
        (months.dt.year - originations.dt.year) * 12 + months.dt.month - originations.dt.month
    )
    actual_loan_age = pd.to_numeric(frame["loan_age"], errors="coerce")
    if (
        actual_loan_age.isna().any()
        or not np.equal(
            actual_loan_age.to_numpy(dtype=float), expected_loan_age.to_numpy(dtype=float)
        ).all()
    ):
        raise ValueError("loan_age must equal months elapsed since origination_month")
    static_columns = [
        "origination_month",
        "original_upb",
        "original_rate",
        "original_term",
        "credit_score",
        "original_cltv",
        "original_dti",
        "loan_purpose",
        "state",
    ]
    for column in static_columns:
        if (frame.groupby("loan_id")[column].nunique(dropna=False) > 1).any():
            raise ValueError(f"{column} must remain constant within each loan")
    if not set(frame["event_type"].astype(str)).issubset(EVENT_TYPES):
        bad = sorted(set(frame["event_type"].astype(str)) - EVENT_TYPES)
        raise ValueError(f"Unknown event types: {bad}")
    bounded = {
        "credit_score": (300, 850),
        "original_cltv": (0, 998),
        "original_dti": (0, 100),
    }
    for column, (lower, upper) in bounded.items():
        values = pd.to_numeric(frame[column], errors="coerce")
        invalid = values.notna() & ~values.between(lower, upper)
        if invalid.any():
            raise ValueError(f"{column} contains values outside [{lower}, {upper}]")
    finite_non_negative = [
        "current_upb",
        "original_upb",
        "current_rate",
        "original_rate",
        "market_rate",
        "loan_age",
        "remaining_term",
        "original_term",
        "unemployment_rate",
    ]
    for column in finite_non_negative:
        values = pd.to_numeric(frame[column], errors="coerce")
        if values.isna().any() or (values < 0).any() or (~np.isfinite(values)).any():
            raise ValueError(f"{column} must contain finite non-negative values")
    estimated_ltv = pd.to_numeric(frame["estimated_current_ltv"], errors="coerce")
    invalid_estimated_ltv = estimated_ltv.notna() & (
        estimated_ltv.lt(0) | ~np.isfinite(estimated_ltv)
    )
    if invalid_estimated_ltv.any():
        raise ValueError("estimated_current_ltv must be non-negative and finite when present")
    for column in ("loan_age", "remaining_term", "original_term"):
        month_values = frame[column].to_numpy(dtype=float)
        if not np.equal(month_values, np.floor(month_values)).all():
            raise ValueError(f"{column} must contain whole months")
    if (frame["original_term"] <= 0).any():
        raise ValueError("original_term must be positive")
    if (frame["original_upb"] <= 0).any():
        raise ValueError("original_upb must be positive")
    modification = pd.to_numeric(frame["modification_flag"], errors="coerce")
    if modification.isna().any() or not set(modification.unique()).issubset({0, 1}):
        raise ValueError("modification_flag must contain only 0 or 1")
    incentive = pd.to_numeric(frame["refi_incentive"], errors="coerce")
    expected_incentive = pd.to_numeric(frame["current_rate"]) - pd.to_numeric(frame["market_rate"])
    if (~np.isfinite(incentive)).any() or not np.allclose(
        incentive, expected_incentive, atol=1e-8, rtol=0.0
    ):
        raise ValueError("refi_incentive must equal current_rate minus market_rate")
    sorted_frame = frame.assign(_month=months).sort_values(["loan_id", "_month"])
    if (sorted_frame.groupby("loan_id")["_month"].diff().dropna().dt.days <= 0).any():
        raise ValueError("report_month must increase strictly within each loan")
    month_number = sorted_frame["_month"].dt.year * 12 + sorted_frame["_month"].dt.month
    age_gap = sorted_frame.groupby("loan_id")["loan_age"].diff().dropna()
    observed_month_gap = month_number.groupby(sorted_frame["loan_id"]).diff().dropna()
    if not age_gap.eq(observed_month_gap).all():
        raise ValueError("loan_age changes must match elapsed calendar months")
    event_position = sorted_frame["event_type"].ne(EVENT_NONE)
    post_event = event_position.groupby(sorted_frame["loan_id"]).cummax().shift(fill_value=False)
    same_loan = sorted_frame["loan_id"].eq(sorted_frame["loan_id"].shift())
    if (post_event & same_loan).any():
        raise ValueError("Rows after a terminal event were detected")
    last_rows = sorted_frame.groupby("loan_id", sort=False).tail(1)
    global_end = sorted_frame["_month"].max()
    incomplete = last_rows["event_type"].eq(EVENT_NONE) & last_rows["_month"].ne(global_end)
    if incomplete.any():
        raise ValueError("Active loans with incomplete follow-up were detected")
    return ValidationResult(
        rows=len(frame),
        loans=int(frame["loan_id"].nunique()),
        start_month=months.min().strftime("%Y-%m"),
        end_month=months.max().strftime("%Y-%m"),
        event_counts={
            str(key): int(value) for key, value in frame["event_type"].value_counts().items()
        },
    )
