import tempfile
import unittest
from dataclasses import asdict, replace
from importlib import resources
from pathlib import Path

import yaml

from prepayguard.config import _validate, load_config


class ConfigTests(unittest.TestCase):
    def test_demo_config_is_valid(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        self.assertEqual(config.experiment.horizon_months, 12)
        self.assertGreater(config.synthetic.n_loans, 100)

    def test_non_twelve_month_horizon_fails_closed(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        with self.assertRaisesRegex(ValueError, "exactly 12"):
            _validate(replace(config, experiment=replace(config.experiment, horizon_months=6)))

    def test_servicing_fee_cannot_exceed_coupon(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        invalid = replace(
            config,
            valuation=replace(
                config.valuation,
                weighted_average_coupon=0.01,
                servicing_fee_bps=101.0,
            ),
        )
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            _validate(invalid)

    def test_embedded_and_repository_demo_configs_match(self) -> None:
        repository = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        embedded = resources.files("prepayguard").joinpath("resources/demo.yaml")
        with resources.as_file(embedded) as path:
            packaged = load_config(path)
        self.assertEqual(asdict(repository), asdict(packaged))

    def test_wrong_scalar_type_fails_with_clear_validation_error(self) -> None:
        source = Path(__file__).parents[1] / "configs" / "demo.yaml"
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
        raw["synthetic"]["n_loans"] = "1200"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wrong-type.yaml"
            path.write_text(yaml.safe_dump(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "synthetic.n_loans must be an integer"):
                load_config(path)

    def test_nonmapping_section_fails_with_a_user_facing_error(self) -> None:
        source = Path(__file__).parents[1] / "configs" / "demo.yaml"
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
        raw["challenger"] = ["not", "a", "mapping"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wrong-section.yaml"
            path.write_text(yaml.safe_dump(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "expected a mapping"):
                load_config(path)

    def test_duplicate_yaml_key_is_rejected(self) -> None:
        source = Path(__file__).parents[1] / "configs" / "demo.yaml"
        duplicated = source.read_text(encoding="utf-8").replace(
            "  seed: 1729\n",
            "  seed: 1729\n  seed: 99\n",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.yaml"
            path.write_text(duplicated, encoding="utf-8")
            with self.assertRaisesRegex(yaml.YAMLError, "duplicate key"):
                load_config(path)

    def test_every_protected_period_requires_a_full_label_horizon_embargo(self) -> None:
        base = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        invalid_splits = [
            replace(base.splits, calibration_start="2020-12-01"),
            replace(base.splits, hard_test_start="2022-12-01"),
            replace(base.splits, final_test_start="2024-12-01"),
        ]
        for split in invalid_splits:
            with self.subTest(split=split), self.assertRaisesRegex(ValueError, "embargo"):
                _validate(replace(base, splits=split))

    def test_final_period_requires_complete_label_followup(self) -> None:
        base = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        incomplete = replace(base, synthetic=replace(base.synthetic, end_month="2026-11-01"))
        with self.assertRaisesRegex(ValueError, "final-test label horizon"):
            _validate(incomplete)

    def test_config_dates_must_be_month_start_strings(self) -> None:
        base = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        malformed = replace(base, synthetic=replace(base.synthetic, start_month="2015-01-15"))
        with self.assertRaisesRegex(ValueError, "month-start"):
            _validate(malformed)

    def test_seed_and_promotion_policy_cannot_fail_open(self) -> None:
        base = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        with self.assertRaisesRegex(ValueError, "experiment.seed"):
            _validate(replace(base, experiment=replace(base.experiment, seed=-1)))
        permissive = replace(
            base,
            gates=replace(base.gates, minimum_brier_improvement=-0.001),
        )
        with self.assertRaisesRegex(ValueError, "tolerances must be non-negative"):
            _validate(permissive)
        with self.assertRaisesRegex(ValueError, "ECE range"):
            _validate(replace(base, gates=replace(base.gates, maximum_ece_regression=1.01)))

    def test_experiment_name_cannot_inject_report_lines(self) -> None:
        base = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        with self.assertRaisesRegex(ValueError, "single-line"):
            _validate(replace(base, experiment=replace(base.experiment, name="valid\nfalse claim")))


if __name__ == "__main__":
    unittest.main()
