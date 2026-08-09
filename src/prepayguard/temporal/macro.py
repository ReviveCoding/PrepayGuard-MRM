"""Release-aware macro selection for PrepayGuard v2."""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from prepayguard.temporal.provenance import (
    SOURCE_HPI,
    SOURCE_LAUS,
    SOURCE_PMMS,
    validate_provenance,
)

NEW_YORK = "America/New_York"


def _month(value: object, field: str) -> pd.Timestamp:
    try:
        parsed = pd.Timestamp(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid monthly period") from exc
    if pd.isna(parsed) or parsed.tzinfo is not None:
        raise ValueError(f"{field} must be timezone-naive")
    normalized = parsed.to_period("M").to_timestamp()
    if parsed != normalized:
        raise ValueError(f"{field} must be normalized to month start")
    return normalized


def scoring_at(as_of_month: object) -> pd.Timestamp:
    """Return final calendar day 23:59:59 America/New_York for a monthly key."""

    month = _month(as_of_month, "as_of_month")
    final_day = month + pd.offsets.MonthEnd(0)
    return pd.Timestamp(
        year=final_day.year,
        month=final_day.month,
        day=final_day.day,
        hour=23,
        minute=59,
        second=59,
        tz=NEW_YORK,
    )


def _records_for(records: pd.DataFrame, source_kind: str) -> pd.DataFrame:
    canonical = validate_provenance(records)
    selected = canonical.loc[canonical["source_kind"].eq(source_kind)].copy()
    if selected.empty:
        raise ValueError(f"No provenance records are available for {source_kind}")
    return selected


def monthly_pmms(records: pd.DataFrame, as_of_months: Iterable[object]) -> pd.DataFrame:
    """Average individually eligible weekly PMMS observations published within each month."""

    pmms = _records_for(records, SOURCE_PMMS)
    results: list[dict[str, object]] = []
    for value in as_of_months:
        month = _month(value, "as_of_month")
        cutoff = scoring_at(month)
        available_local = pd.DatetimeIndex(pmms["available_at"]).tz_convert(NEW_YORK)
        eligible = pmms.loc[
            (pd.DatetimeIndex(pmms["available_at"]) <= cutoff.tz_convert("UTC"))
            & (available_local.tz_localize(None).to_period("M") == month.to_period("M"))
        ].sort_values(["available_at", "observation_date", "record_id"])
        if eligible.empty:
            raise ValueError(f"No eligible PMMS observations for {month.strftime('%Y-%m')}")
        results.append(
            {
                "as_of_month": month,
                "scoring_at": cutoff,
                "market_rate": float(eligible["value"].mean()),
                "market_rate_record_ids": tuple(eligible["record_id"].tolist()),
            }
        )
    return pd.DataFrame(results)


def _latest_revision(eligible: pd.DataFrame) -> pd.Series:
    return eligible.sort_values(
        ["reference_period", "available_at", "realtime_start", "vintage", "record_id"]
    ).iloc[-1]


def select_laus(records: pd.DataFrame, requests: pd.DataFrame) -> pd.DataFrame:
    """Select the latest state LAUS reference month and revision available at scoring time."""

    required = {"as_of_month", "state"}
    missing = required - set(requests.columns)
    if missing:
        raise ValueError(f"LAUS requests are missing columns: {sorted(missing)}")
    laus = _records_for(records, SOURCE_LAUS)
    rows: list[dict[str, object]] = []
    for order, request in requests.reset_index(drop=True).iterrows():
        month = _month(request["as_of_month"], "as_of_month")
        state = str(request["state"]).strip().upper()
        if not state:
            raise ValueError("Missing geography is not allowed for LAUS selection")
        cutoff = scoring_at(month).tz_convert("UTC")
        reference_periods = pd.PeriodIndex(laus["reference_period"], freq="M")
        candidates = laus.loc[
            laus["geography"].eq(state)
            & (pd.DatetimeIndex(laus["available_at"]) <= cutoff)
            & (reference_periods <= month.to_period("M"))
        ]
        if candidates.empty:
            raise ValueError(
                f"No eligible LAUS observation for state={state}, as_of={month.strftime('%Y-%m')}"
            )
        chosen = _latest_revision(candidates)
        rows.append(
            {
                "_request_order": order,
                "unemployment_rate": float(chosen["value"]),
                "unemployment_reference_period": chosen["reference_period"],
                "unemployment_record_id": chosen["record_id"],
            }
        )
    return pd.DataFrame(rows).sort_values("_request_order").drop(columns="_request_order")


def select_hpi(records: pd.DataFrame, requests: pd.DataFrame) -> pd.DataFrame:
    """Select current and origination-quarter HPI from the scoring-time information set."""

    required = {"as_of_month", "origination_month", "state"}
    missing = required - set(requests.columns)
    if missing:
        raise ValueError(f"HPI requests are missing columns: {sorted(missing)}")
    hpi = _records_for(records, SOURCE_HPI)
    rows: list[dict[str, object]] = []
    for order, request in requests.reset_index(drop=True).iterrows():
        month = _month(request["as_of_month"], "as_of_month")
        origination = _month(request["origination_month"], "origination_month")
        state = str(request["state"]).strip().upper()
        if not state:
            raise ValueError("Missing geography is not allowed for HPI selection")
        cutoff = scoring_at(month).tz_convert("UTC")
        state_eligible = hpi.loc[
            hpi["geography"].eq(state) & (pd.DatetimeIndex(hpi["available_at"]) <= cutoff)
        ]
        current_periods = pd.PeriodIndex(state_eligible["reference_period"], freq="Q")
        current_candidates = state_eligible.loc[current_periods <= month.to_period("Q")]
        if current_candidates.empty:
            raise ValueError(
                f"No eligible current HPI for state={state}, as_of={month.strftime('%Y-%m')}"
            )
        current = _latest_revision(current_candidates)
        origination_period = f"{origination.year}-Q{origination.quarter}"
        origination_candidates = state_eligible.loc[
            state_eligible["reference_period"].eq(origination_period)
        ]
        if origination_candidates.empty:
            raise ValueError(
                "No eligible origination-period HPI for "
                f"state={state}, period={origination_period}, as_of={month.strftime('%Y-%m')}"
            )
        original = _latest_revision(origination_candidates)
        rows.append(
            {
                "_request_order": order,
                "hpi": float(current["value"]),
                "hpi_reference_period": current["reference_period"],
                "hpi_record_id": current["record_id"],
                "origination_hpi": float(original["value"]),
                "origination_hpi_reference_period": original["reference_period"],
                "origination_hpi_record_id": original["record_id"],
            }
        )
    return pd.DataFrame(rows).sort_values("_request_order").drop(columns="_request_order")
