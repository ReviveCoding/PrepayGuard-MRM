"""Final consecutive-month, censor-filtered one-month labels for v2."""

from __future__ import annotations

import hashlib
from typing import Any

import pandas as pd

from prepayguard.data.schema import EVENT_CENSOR, EVENT_CREDIT, EVENT_NONE, EVENT_PREPAY

ROW_KEY = ("loan_id", "as_of_month")


def _canonical_loan_ids(values: pd.Series) -> pd.Series:
    # Casting nulls to text can merge unrelated loans before the next-month shift.
    if values.isna().any():
        raise ValueError("loan_id must be non-null and non-empty")
    ids = values.astype(str).str.strip()
    if ids.eq("").any():
        raise ValueError("loan_id must be non-null and non-empty")
    return ids


def _canonical_months(values: pd.Series, field: str) -> pd.Series:
    try:
        parsed = pd.to_datetime(values, errors="coerce", format="mixed")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must contain timezone-naive monthly dates") from exc
    if parsed.isna().any() or isinstance(parsed.dtype, pd.DatetimeTZDtype):
        raise ValueError(f"{field} must contain timezone-naive monthly dates")
    normalized = pd.Series(parsed.dt.to_period("M").dt.to_timestamp(), index=values.index)
    if not parsed.eq(normalized).all():
        raise ValueError(f"{field} must be normalized to month start")
    return normalized


def stable_row_id(loan_id: object, as_of_month: object) -> str:
    month = pd.Timestamp(str(as_of_month)).strftime("%Y-%m")
    return hashlib.sha256(f"{str(loan_id)}\0{month}".encode()).hexdigest()[:24]


def build_one_month_labels(observations: pd.DataFrame) -> pd.DataFrame:
    """Build labels only for an observed, consecutive, eligible next calendar month."""

    required = {"loan_id", "report_month", "event_type"}
    missing = required - set(observations.columns)
    if missing:
        raise ValueError(f"Freddie observations are missing columns: {sorted(missing)}")
    frame = observations.copy()
    frame["loan_id"] = _canonical_loan_ids(frame["loan_id"])
    frame["report_month"] = _canonical_months(frame["report_month"], "report_month")
    if frame[["loan_id", "report_month"]].duplicated().any():
        raise ValueError("Freddie observation row keys must be unique")
    events = frame["event_type"].astype(str).str.strip()
    allowed = {EVENT_NONE, EVENT_PREPAY, EVENT_CREDIT, EVENT_CENSOR}
    unknown = sorted(set(events) - allowed)
    if unknown:
        raise ValueError(f"Unknown event types: {unknown}")
    frame["event_type"] = events
    frame = frame.sort_values(["loan_id", "report_month"]).reset_index(drop=True)
    grouped = frame.groupby("loan_id", sort=False)
    next_month = grouped["report_month"].shift(-1)
    next_event = grouped["event_type"].shift(-1)
    expected_next = frame["report_month"] + pd.offsets.MonthBegin(1)
    consecutive = next_month.eq(expected_next)
    eligible = frame["event_type"].eq(EVENT_NONE) & consecutive & ~next_event.eq(EVENT_CENSOR)
    result = frame.loc[eligible].drop(columns="event_type").copy().reset_index(drop=True)
    selected_next_month = next_month.loc[eligible].reset_index(drop=True)
    selected_next_event = next_event.loc[eligible].reset_index(drop=True)
    result = result.rename(columns={"report_month": "as_of_month"})
    result["scoring_at"] = result["as_of_month"].map(
        lambda month: (
            month + pd.offsets.MonthEnd(0) + pd.Timedelta(hours=23, minutes=59, seconds=59)
        ).tz_localize("America/New_York")
    )
    result["outcome_month"] = selected_next_month
    result["prepay_next_month"] = selected_next_event.eq(EVENT_PREPAY).astype(int)
    result["row_id"] = [
        stable_row_id(loan_id, month)
        for loan_id, month in zip(result["loan_id"], result["as_of_month"], strict=True)
    ]
    if result["row_id"].duplicated().any() or result[list(ROW_KEY)].duplicated().any():
        raise ValueError("v2 stable row keys must be unique")
    return result


def _keyed_labels(frame: pd.DataFrame, name: str) -> pd.DataFrame:
    missing = {"loan_id", "as_of_month", "prepay_next_month"} - set(frame.columns)
    if missing:
        raise ValueError(f"{name} labels are missing columns: {sorted(missing)}")
    result = frame[["loan_id", "as_of_month", "prepay_next_month"]].copy()
    result["loan_id"] = _canonical_loan_ids(result["loan_id"])
    result["as_of_month"] = _canonical_months(result["as_of_month"], f"{name}.as_of_month")
    if result[list(ROW_KEY)].duplicated().any():
        raise ValueError(f"{name} row keys are not unique")
    numeric = pd.to_numeric(result["prepay_next_month"], errors="coerce")
    if numeric.isna().any() or not set(numeric.astype(int)).issubset({0, 1}):
        raise ValueError(f"{name} labels must contain only 0 or 1")
    result["prepay_next_month"] = numeric.astype(int)
    return result


def _minimized_key(loan_id: str, month: pd.Timestamp) -> dict[str, str]:
    return {
        "loan_id_hash": hashlib.sha256(loan_id.encode()).hexdigest()[:12],
        "as_of_month": month.strftime("%Y-%m"),
    }


def reconcile_labels(v1: pd.DataFrame, v2: pd.DataFrame, example_limit: int = 10) -> dict[str, Any]:
    """Reconcile exact categorical labels on the evidenced stable row key."""

    left = _keyed_labels(v1, "v1").rename(columns={"prepay_next_month": "v1_label"})
    right = _keyed_labels(v2, "v2").rename(columns={"prepay_next_month": "v2_label"})
    merged = left.merge(right, on=list(ROW_KEY), how="outer", indicator=True, validate="one_to_one")
    matched = merged["_merge"].eq("both")
    label_match = matched & merged["v1_label"].eq(merged["v2_label"])
    label_mismatch = matched & ~merged["v1_label"].eq(merged["v2_label"])
    examples: list[dict[str, Any]] = []
    for _, row in merged.loc[label_mismatch].head(example_limit).iterrows():
        example: dict[str, Any] = _minimized_key(
            str(row["loan_id"]), pd.Timestamp(row["as_of_month"])
        )
        example.update({"v1_label": int(row["v1_label"]), "v2_label": int(row["v2_label"])})
        examples.append(example)
    matched_count = int(matched.sum())
    mismatch_count = int(label_mismatch.sum())
    return {
        "row_key": list(ROW_KEY),
        "matched_rows": matched_count,
        "v1_only_rows": int(merged["_merge"].eq("left_only").sum()),
        "v2_only_rows": int(merged["_merge"].eq("right_only").sum()),
        "label_matches": int(label_match.sum()),
        "label_mismatches": mismatch_count,
        "mismatch_rate": mismatch_count / matched_count if matched_count else None,
        "explained_label_mismatches": 0,
        "unexplained_label_mismatches": mismatch_count,
        "mismatch_examples": examples,
    }
