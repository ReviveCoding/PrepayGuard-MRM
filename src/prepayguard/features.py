"""Point-in-time feature engineering."""

from __future__ import annotations

import numpy as np
import pandas as pd


def add_point_in_time_features(panel: pd.DataFrame) -> pd.DataFrame:
    """Add strictly backward-looking features.

    All rolling windows are shifted by one row. The current observation may be
    used, but no future observations or target-derived columns are available.
    """

    frame = panel.copy().sort_values(["loan_id", "report_month"]).reset_index(drop=True)
    months = pd.to_datetime(frame["report_month"])
    month_number = (months.dt.year * 12 + months.dt.month).to_numpy(dtype=np.int64)
    rate_change = np.zeros(len(frame), dtype=float)
    positive_history = np.zeros(len(frame), dtype=float)
    for indices in frame.groupby("loan_id", sort=False).indices.values():
        positions = np.asarray(indices, dtype=np.int64)
        loan_months = month_number[positions]
        rates = frame.loc[positions, "market_rate"].to_numpy(dtype=float)
        incentives = np.clip(
            frame.loc[positions, "refi_incentive"].to_numpy(dtype=float), 0.0, None
        )
        rate_by_month = dict(zip(loan_months.tolist(), rates.tolist(), strict=True))
        rate_change[positions] = [
            rate - rate_by_month.get(int(month - 12), rate)
            for month, rate in zip(loan_months, rates, strict=True)
        ]
        cumulative = np.concatenate(([0.0], np.cumsum(incentives)))
        left = np.searchsorted(loan_months, loan_months - 12, side="left")
        current = np.arange(len(loan_months))
        positive_history[positions] = cumulative[current] - cumulative[left]
    frame["market_rate_change_12m"] = rate_change
    frame["positive_incentive_12m"] = positive_history
    frame["fico_band"] = pd.cut(
        frame["credit_score"],
        bins=[0, 660, 700, 740, 780, np.inf],
        labels=["<660", "660-699", "700-739", "740-779", "780+"],
        right=False,
    ).astype(str)
    frame["incentive_band"] = pd.cut(
        frame["refi_incentive"],
        bins=[-np.inf, -0.5, 0.0, 0.75, 1.5, np.inf],
        labels=["<-0.5", "-0.5-0", "0-0.75", "0.75-1.5", "1.5+"],
        right=False,
    ).astype(str)
    return frame
