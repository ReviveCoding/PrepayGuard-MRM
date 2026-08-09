import unittest

import pandas as pd

from prepayguard.data.schema import (
    EVENT_CENSOR,
    EVENT_NONE,
    EVENT_PREPAY,
    canonicalize_panel,
    validate_panel,
)
from prepayguard.data.synthetic import generate_synthetic_panel
from prepayguard.features import add_point_in_time_features
from prepayguard.labels import CLASS_PREPAY, build_landmarks


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.panel = generate_synthetic_panel(150, "2018-01-01", "2025-12-01", 7)

    def test_synthetic_panel_satisfies_contract(self) -> None:
        result = validate_panel(self.panel)
        self.assertEqual(result.loans, 150)
        self.assertGreater(result.rows, result.loans)

    def test_synthetic_business_values_are_quantized(self) -> None:
        for column, decimals in (
            ("original_upb", 2),
            ("current_upb", 2),
        ):
            values = self.panel[column].astype(float)
            self.assertTrue(
                all(value == round(value, decimals) for value in values),
                msg=f"{column} is not quantized to {decimals} decimals",
            )
        self.assertNotIn("estimated_current_ltv", self.panel)

    def test_point_in_time_rolling_feature_uses_only_history(self) -> None:
        frame = self.panel.loc[self.panel["loan_id"] == self.panel["loan_id"].iloc[0]].copy()
        engineered = add_point_in_time_features(frame)
        first = engineered.iloc[0]
        self.assertEqual(first["positive_incentive_12m"], 0.0)
        if len(engineered) > 1:
            expected = max(float(engineered.iloc[0]["refi_incentive"]), 0.0)
            self.assertAlmostEqual(float(engineered.iloc[1]["positive_incentive_12m"]), expected)

    def test_label_excludes_event_month_and_uses_future_event(self) -> None:
        base = self.panel.iloc[:1].copy()
        rows = []
        for month in pd.date_range("2020-01-01", "2021-02-01", freq="MS"):
            row = base.iloc[0].copy()
            row["loan_id"] = "TEST"
            row["origination_month"] = pd.Timestamp("2020-01-01")
            row["report_month"] = month
            row["loan_age"] = (month.to_period("M") - pd.Period("2020-01", freq="M")).n
            row["event_type"] = EVENT_PREPAY if month == pd.Timestamp("2020-07-01") else EVENT_NONE
            rows.append(row)
            if row["event_type"] != EVENT_NONE:
                break
        frame = pd.DataFrame(rows)
        landmarks = build_landmarks(frame, 12)
        self.assertTrue((landmarks["target_class"] == CLASS_PREPAY).all())
        self.assertFalse((landmarks["report_month"] == pd.Timestamp("2020-07-01")).any())

    def test_duplicate_loan_month_fails(self) -> None:
        duplicated = pd.concat([self.panel, self.panel.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_panel(duplicated)

    def test_active_loan_dropout_fails(self) -> None:
        active_ids = self.panel.groupby("loan_id").tail(1)
        active_ids = active_ids.loc[active_ids["event_type"].eq(EVENT_NONE), "loan_id"]
        if active_ids.empty:
            self.skipTest("Synthetic fixture has no active loans")
        loan_id = active_ids.iloc[0]
        mask = self.panel["loan_id"].eq(loan_id)
        last_index = self.panel.loc[mask, "report_month"].idxmax()
        dropped = self.panel.drop(index=last_index)
        with self.assertRaisesRegex(ValueError, "incomplete follow-up|Non-consecutive"):
            validate_panel(dropped)

    def test_blank_loan_id_and_inconsistent_incentive_fail(self) -> None:
        blank = self.panel.copy()
        blank.loc[blank.index[0], "loan_id"] = ""
        with self.assertRaisesRegex(ValueError, "loan_id"):
            validate_panel(blank)
        inconsistent = self.panel.copy()
        inconsistent.loc[inconsistent.index[0], "refi_incentive"] += 0.1
        with self.assertRaisesRegex(ValueError, "refi_incentive"):
            validate_panel(inconsistent)

    def test_midmonth_timestamp_fails(self) -> None:
        malformed = self.panel.copy()
        malformed.loc[malformed.index[0], "report_month"] = pd.Timestamp("2018-01-15")
        with self.assertRaisesRegex(ValueError, "month start"):
            validate_panel(malformed)

    def test_intraday_month_start_fails(self) -> None:
        malformed = self.panel.copy()
        malformed.loc[malformed.index[0], "report_month"] = pd.Timestamp("2018-01-01 12:00")
        with self.assertRaisesRegex(ValueError, "midnight"):
            validate_panel(malformed)

    def test_equivalent_date_strings_are_canonicalized_before_feature_sorting(self) -> None:
        represented = self.panel.copy()
        represented["report_month"] = represented["report_month"].map(
            lambda value: f"{value.month}/1/{value.year}"
        )
        canonical = canonicalize_panel(represented)
        validate_panel(canonical)
        engineered = add_point_in_time_features(canonical)
        for _, loan in engineered.groupby("loan_id"):
            self.assertTrue(loan["report_month"].is_monotonic_increasing)

    def test_duplicate_after_identifier_and_date_canonicalization_fails(self) -> None:
        duplicate = self.panel.iloc[[0]].copy()
        duplicate.loc[duplicate.index[0], "loan_id"] = f" {duplicate.iloc[0]['loan_id']} "
        month = pd.Timestamp(duplicate.iloc[0]["report_month"])
        duplicate.loc[duplicate.index[0], "report_month"] = f"{month.month}/1/{month.year}"
        malformed = pd.concat([self.panel, duplicate], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_panel(malformed)

    def test_origination_attributes_must_be_static_within_a_loan(self) -> None:
        malformed = self.panel.copy()
        loan_id = malformed.iloc[0]["loan_id"]
        indices = malformed.index[malformed["loan_id"].eq(loan_id)]
        self.assertGreater(len(indices), 1)
        malformed.loc[indices[1], "original_rate"] += 0.25
        with self.assertRaisesRegex(ValueError, "original_rate must remain constant"):
            validate_panel(malformed)

    def test_loan_age_must_advance_one_month_at_a_time(self) -> None:
        malformed = self.panel.copy()
        loan_id = malformed.iloc[0]["loan_id"]
        indices = malformed.index[malformed["loan_id"].eq(loan_id)]
        self.assertGreater(len(indices), 1)
        malformed.loc[indices[1], "loan_age"] += 1
        with self.assertRaisesRegex(ValueError, "loan_age must (equal|changes)"):
            validate_panel(malformed)

    def test_loan_age_must_match_origination_month(self) -> None:
        malformed = self.panel.copy()
        malformed["loan_age"] = malformed["loan_age"] + 120
        with self.assertRaisesRegex(ValueError, "months elapsed since origination"):
            validate_panel(malformed)

    def test_calendar_features_remain_correct_across_servicing_gap(self) -> None:
        loan = self.panel.loc[self.panel["loan_id"] == self.panel["loan_id"].iloc[0]].copy()
        loan = loan.iloc[:14].copy()
        loan = loan.drop(index=loan.index[2]).reset_index(drop=True)
        engineered = add_point_in_time_features(loan)
        target = engineered.iloc[-1]
        prior_month = target["report_month"] - pd.DateOffset(months=12)
        prior = engineered.loc[engineered["report_month"].eq(prior_month)]
        self.assertEqual(len(prior), 1)
        self.assertAlmostEqual(
            float(target["market_rate_change_12m"]),
            float(target["market_rate"] - prior.iloc[0]["market_rate"]),
        )
        window = engineered.loc[
            engineered["report_month"].between(
                target["report_month"] - pd.DateOffset(months=12),
                target["report_month"] - pd.DateOffset(months=1),
            )
        ]
        self.assertAlmostEqual(
            float(target["positive_incentive_12m"]),
            float(window["refi_incentive"].clip(lower=0).sum()),
        )

    def test_event_free_label_requires_consecutive_future_calendar_months(self) -> None:
        base = self.panel.iloc[0].copy()
        rows = []
        for month in pd.date_range("2020-01-01", "2022-03-01", freq="MS"):
            if month == pd.Timestamp("2020-07-01"):
                continue
            row = base.copy()
            row["loan_id"] = "GAP"
            row["origination_month"] = pd.Timestamp("2020-01-01")
            row["report_month"] = month
            row["loan_age"] = (month.to_period("M") - pd.Period("2020-01", freq="M")).n
            row["event_type"] = EVENT_NONE
            rows.append(row)
        landmarks = build_landmarks(pd.DataFrame(rows), 12)
        self.assertFalse(landmarks["report_month"].eq(pd.Timestamp("2020-01-01")).any())

    def test_administrative_terminal_event_censors_prior_landmarks(self) -> None:
        base = self.panel.iloc[0].copy()
        rows = []
        for loan_id, end, terminal in (
            ("CENSORED", "2020-07-01", True),
            ("COMPLETE", "2021-01-01", False),
        ):
            for month in pd.date_range("2020-01-01", end, freq="MS"):
                row = base.copy()
                row["loan_id"] = loan_id
                row["origination_month"] = pd.Timestamp("2020-01-01")
                row["report_month"] = month
                row["loan_age"] = (month.to_period("M") - pd.Period("2020-01", freq="M")).n
                row["event_type"] = (
                    EVENT_CENSOR if terminal and month == pd.Timestamp(end) else EVENT_NONE
                )
                rows.append(row)
        landmarks = build_landmarks(pd.DataFrame(rows), 12)
        self.assertFalse(landmarks["loan_id"].eq("CENSORED").any())
        self.assertTrue(landmarks["loan_id"].eq("COMPLETE").any())


if __name__ == "__main__":
    unittest.main()
