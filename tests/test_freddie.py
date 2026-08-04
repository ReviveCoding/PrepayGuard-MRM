import tempfile
import unittest
from pathlib import Path

import pandas as pd
import yaml

from prepayguard.data.freddie import (
    _rate_regime,
    inspect_freddie_inputs,
    prepare_freddie_panel,
)
from prepayguard.data.schema import EVENT_CENSOR, EVENT_PREPAY, validate_panel


class FreddieAdapterTests(unittest.TestCase):
    def _write_fixture(
        self, root: Path, final_code: str = "01", modification: str = "N"
    ) -> tuple[Path, Path, Path, Path]:
        origination = pd.DataFrame(
            {
                "id": ["L1"],
                "orig": ["2020-02-01"],
                "oupb": [200000],
                "orate": [4.0],
                "term": [360],
                "fico": [740],
                "cltv": [80],
                "dti": [35],
                "purpose": ["P"],
                "state_src": ["NJ"],
            }
        )
        performance = pd.DataFrame(
            {
                "id": ["L1", "L1"],
                "month": ["2020-01-01", "2020-02-01"],
                "cupb": [200000, 199800],
                "crate": [4.0, 4.0],
                "age": [0, 1],
                "remain": [360, 359],
                "dq": ["0", "0"],
                "mod": ["N", modification],
                "zbc": ["", final_code],
            }
        )
        macro = pd.DataFrame(
            {
                "report_month": ["2020-01-01", "2020-02-01"],
                "state": ["NJ", "NJ"],
                "market_rate": [3.8, 3.7],
                "unemployment_rate": [3.5, 3.6],
                "hpi": [100.0, 101.0],
            }
        )
        mapping = {
            "delimiter": "|",
            "has_header": True,
            "origination_columns": {
                "loan_id": "id",
                "origination_month": "orig",
                "original_upb": "oupb",
                "original_rate": "orate",
                "original_term": "term",
                "credit_score": "fico",
                "original_cltv": "cltv",
                "original_dti": "dti",
                "loan_purpose": "purpose",
                "state": "state_src",
            },
            "performance_columns": {
                "loan_id": "id",
                "report_month": "month",
                "current_upb": "cupb",
                "current_rate": "crate",
                "loan_age": "age",
                "remaining_term": "remain",
                "delinquency_status": "dq",
                "modification_flag": "mod",
                "zero_balance_code": "zbc",
            },
            "event_codes": {"prepay": ["01"], "credit": ["03"], "censor": ["15"]},
        }
        orig_path = root / "orig.txt"
        perf_path = root / "perf.txt"
        macro_path = root / "macro.csv"
        mapping_path = root / "mapping.yaml"
        origination.to_csv(orig_path, sep="|", index=False)
        performance.to_csv(perf_path, sep="|", index=False)
        macro.to_csv(macro_path, index=False)
        mapping_path.write_text(yaml.safe_dump(mapping), encoding="utf-8")
        return orig_path, perf_path, macro_path, mapping_path

    def test_adapter_builds_valid_canonical_panel(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            self.assertEqual(panel.iloc[-1]["event_type"], EVENT_PREPAY)
            self.assertEqual(validate_panel(panel).rows, 2)

    def test_preflight_validates_headers_and_fingerprints_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            result = inspect_freddie_inputs(paths[0], paths[1], paths[3])
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(len(result["files"]["origination"]["sha256"]), 64)
            self.assertIn("id", result["headers"]["origination"])
            self.assertEqual(result["event_codes"]["prepay"], ["01"])

    def test_preflight_rejects_missing_configured_header(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            origination = pd.read_csv(paths[0], sep="|", dtype=str).rename(
                columns={"fico": "unexpected_fico"}
            )
            origination.to_csv(paths[0], sep="|", index=False)
            with self.assertRaisesRegex(ValueError, "configured source columns"):
                inspect_freddie_inputs(paths[0], paths[1], paths[3])

    def test_preflight_rejects_same_file_for_both_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            with self.assertRaisesRegex(ValueError, "must be different"):
                inspect_freddie_inputs(paths[0], paths[0], paths[3])

    def test_administrative_zero_balance_code_is_censored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory), final_code="15")
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            self.assertEqual(panel.iloc[-1]["event_type"], EVENT_CENSOR)

    def test_unknown_liquidation_code_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory), final_code="99")
            with self.assertRaisesRegex(ValueError, "Unknown non-empty"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_unknown_modification_flag_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory), modification="MAYBE")
            with self.assertRaisesRegex(ValueError, "Unknown modification"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_prior_modification_flag_is_supported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory), modification="P")
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            self.assertEqual(int(panel.iloc[-1]["modification_flag"]), 1)
            self.assertListEqual(panel["loan_age"].astype(int).tolist(), [0, 1])

    def test_official_compact_month_format_is_supported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            origination = pd.read_csv(paths[0], sep="|", dtype=str)
            performance = pd.read_csv(paths[1], sep="|", dtype=str)
            macro = pd.read_csv(paths[2], dtype=str)
            origination["orig"] = "202002"
            performance["month"] = ["202001", "202002"]
            macro["report_month"] = ["202001", "202002"]
            origination.to_csv(paths[0], sep="|", index=False)
            performance.to_csv(paths[1], sep="|", index=False)
            macro.to_csv(paths[2], index=False)
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            self.assertEqual(panel.iloc[0]["report_month"], pd.Timestamp("2020-01-01"))
            self.assertEqual(panel.iloc[0]["origination_month"], pd.Timestamp("2020-01-01"))

    def test_unmodified_reported_age_must_match_first_payment_date(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            performance = pd.read_csv(paths[1], sep="|", dtype=str)
            performance.loc[0, "age"] = "99"
            performance.to_csv(paths[1], sep="|", index=False)
            with self.assertRaisesRegex(ValueError, "loan_age is inconsistent"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_event_code_categories_must_be_lists(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            mapping = yaml.safe_load(paths[3].read_text(encoding="utf-8"))
            mapping["event_codes"]["prepay"] = "01"
            paths[3].write_text(yaml.safe_dump(mapping), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-empty list"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_event_code_overlap_after_normalization_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            mapping = yaml.safe_load(paths[3].read_text(encoding="utf-8"))
            mapping["event_codes"] = {"prepay": [1], "credit": ["01"], "censor": ["15"]}
            paths[3].write_text(yaml.safe_dump(mapping), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "overlap"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_event_codes_must_use_official_numeric_shape(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            mapping = yaml.safe_load(paths[3].read_text(encoding="utf-8"))
            mapping["event_codes"]["credit"] = ["ABC"]
            paths[3].write_text(yaml.safe_dump(mapping), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "one- or two-digit"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_rate_regime_uses_exact_calendar_lag_across_macro_gap(self) -> None:
        months = pd.Series(pd.date_range("2020-01-01", periods=14, freq="MS").delete(5))
        rates = pd.Series([3.0, 4.0] + [4.0] * 10 + [5.0])
        regime = _rate_regime(months, rates)
        self.assertEqual(regime.iloc[-1], "normal")

    def test_unexpected_mapping_section_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            mapping = yaml.safe_load(paths[3].read_text(encoding="utf-8"))
            mapping["ignored_typo"] = True
            paths[3].write_text(yaml.safe_dump(mapping), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_nonpositive_hpi_fails_before_panel_publication(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            macro = pd.read_csv(paths[2])
            macro.loc[0, "hpi"] = 0.0
            macro.to_csv(paths[2], index=False)
            with self.assertRaisesRegex(ValueError, "HPI values must be positive"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_official_numeric_missing_sentinels_become_missing_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            origination = pd.read_csv(paths[0], sep="|", dtype=str)
            origination.loc[0, ["fico", "cltv", "dti"]] = ["9999", "999", "999"]
            origination.to_csv(paths[0], sep="|", index=False)
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            for column in ("credit_score", "original_cltv", "original_dti"):
                self.assertTrue(panel[column].isna().all())
            self.assertTrue(panel["estimated_current_ltv"].isna().all())
            self.assertEqual(validate_panel(panel).rows, 2)

    def test_official_high_cltv_is_not_rejected_by_an_arbitrary_cap(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            origination = pd.read_csv(paths[0], sep="|", dtype=str)
            origination.loc[0, "cltv"] = "998"
            origination.to_csv(paths[0], sep="|", index=False)
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            self.assertEqual(float(panel.iloc[0]["original_cltv"]), 998.0)
            self.assertGreater(float(panel.iloc[0]["estimated_current_ltv"]), 500.0)

    def test_official_servicing_gap_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            performance = pd.read_csv(paths[1], sep="|", dtype=str)
            macro = pd.read_csv(paths[2], dtype=str)
            performance.loc[1, ["month", "age", "remain"]] = ["2020-03-01", "2", "358"]
            macro.loc[1, "report_month"] = "2020-03-01"
            performance.to_csv(paths[1], sep="|", index=False)
            macro.to_csv(paths[2], index=False)
            panel = prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])
            self.assertListEqual(panel["loan_age"].astype(int).tolist(), [0, 2])
            self.assertEqual(validate_panel(panel).rows, 2)

    def test_out_of_contract_official_dti_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            origination = pd.read_csv(paths[0], sep="|", dtype=str)
            origination.loc[0, "dti"] = "80"
            origination.to_csv(paths[0], sep="|", index=False)
            with self.assertRaisesRegex(ValueError, "original_dti"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])

    def test_nonpositive_original_balance_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = self._write_fixture(Path(directory))
            origination = pd.read_csv(paths[0], sep="|", dtype=str)
            origination.loc[0, "oupb"] = "0"
            origination.to_csv(paths[0], sep="|", index=False)
            with self.assertRaisesRegex(ValueError, "original_upb"):
                prepare_freddie_panel(paths[0], paths[1], paths[3], paths[2])


if __name__ == "__main__":
    unittest.main()
