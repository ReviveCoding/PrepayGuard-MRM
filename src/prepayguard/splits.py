"""Temporal split enforcement."""

from __future__ import annotations

from dataclasses import asdict

import pandas as pd

from prepayguard.config import SplitConfig


def temporal_splits(frame: pd.DataFrame, config: SplitConfig) -> dict[str, pd.DataFrame]:
    months = pd.to_datetime(frame["report_month"])
    split = {
        "train": frame.loc[months <= pd.Timestamp(config.train_end)].copy(),
        "calibration": frame.loc[
            months.between(
                pd.Timestamp(config.calibration_start), pd.Timestamp(config.calibration_end)
            )
        ].copy(),
        "hard_test": frame.loc[
            months.between(pd.Timestamp(config.hard_test_start), pd.Timestamp(config.hard_test_end))
        ].copy(),
        "final_test": frame.loc[
            months.between(
                pd.Timestamp(config.final_test_start), pd.Timestamp(config.final_test_end)
            )
        ].copy(),
    }
    for name, subset in split.items():
        if subset.empty:
            raise ValueError(f"Temporal split {name!r} is empty; config={asdict(config)}")
    train_max = pd.to_datetime(split["train"]["report_month"]).max()
    calibration_min = pd.to_datetime(split["calibration"]["report_month"]).min()
    if train_max >= calibration_min:
        raise ValueError("Training and calibration periods overlap")
    return split
