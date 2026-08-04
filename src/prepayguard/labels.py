"""Leakage-safe first-event labels for a fixed prediction horizon."""

from __future__ import annotations

import numpy as np
import pandas as pd

from prepayguard.data.schema import EVENT_CENSOR, EVENT_CREDIT, EVENT_NONE, EVENT_PREPAY

CLASS_NONE = 0
CLASS_PREPAY = 1
CLASS_CREDIT = 2
CLASS_NAMES = {CLASS_NONE: EVENT_NONE, CLASS_PREPAY: EVENT_PREPAY, CLASS_CREDIT: EVENT_CREDIT}


def build_landmarks(panel: pd.DataFrame, horizon_months: int) -> pd.DataFrame:
    """Create at-risk loan-month landmarks and first-event-within-horizon labels.

    A row with a terminal event is never a prediction landmark. For event-free
    labels, complete global follow-up through `horizon_months` is required.
    """

    if horizon_months <= 0:
        raise ValueError("horizon_months must be positive")
    ordered = panel.copy().sort_values(["loan_id", "report_month"]).reset_index(drop=True)
    ordered["report_month"] = pd.to_datetime(ordered["report_month"])
    events = ordered["event_type"].astype(str)
    unknown = sorted(set(events) - {EVENT_NONE, EVENT_PREPAY, EVENT_CREDIT, EVENT_CENSOR})
    if unknown:
        raise ValueError(f"Unknown event types: {unknown}")
    loan_ids = ordered["loan_id"].astype(str)
    month_numbers = ordered["report_month"].dt.year * 12 + ordered["report_month"].dt.month
    event_month = month_numbers.where(events.ne(EVENT_NONE))
    next_event_month = event_month.groupby(loan_ids, sort=False).bfill()
    event_label = events.where(events.ne(EVENT_NONE))
    next_event_label = event_label.groupby(loan_ids, sort=False).bfill()
    cutoff = month_numbers + horizon_months
    future_event = next_event_month.notna() & next_event_month.le(cutoff)
    consecutive_future = np.zeros(len(ordered), dtype=np.int64)
    for indices in ordered.groupby("loan_id", sort=False).indices.values():
        positions = np.asarray(indices, dtype=np.int64)
        loan_months = month_numbers.iloc[positions].to_numpy(dtype=np.int64)
        run = 0
        for offset in range(len(positions) - 2, -1, -1):
            if loan_months[offset + 1] == loan_months[offset] + 1:
                run += 1
            else:
                run = 0
            consecutive_future[positions[offset]] = run
    complete_followup = future_event | (consecutive_future >= horizon_months)
    future_censor = future_event & next_event_label.eq(EVENT_CENSOR)
    eligible = events.eq(EVENT_NONE) & complete_followup & ~future_censor
    if not eligible.any():
        raise ValueError("No uncensored landmarks could be constructed")
    result = ordered.loc[eligible].copy().reset_index(drop=True)
    selected_event = next_event_label.loc[eligible].reset_index(drop=True)
    selected_future = future_event.loc[eligible].reset_index(drop=True)
    result["target_class"] = np.select(
        [
            selected_future & selected_event.eq(EVENT_PREPAY),
            selected_future & selected_event.eq(EVENT_CREDIT),
        ],
        [CLASS_PREPAY, CLASS_CREDIT],
        default=CLASS_NONE,
    ).astype(int)
    result["target_prepay"] = result["target_class"].eq(CLASS_PREPAY).astype(int)
    result["target_credit"] = result["target_class"].eq(CLASS_CREDIT).astype(int)
    result["label_horizon_months"] = horizon_months
    return result
