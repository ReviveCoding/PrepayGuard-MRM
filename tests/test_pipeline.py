import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from prepayguard.artifacts import verify_artifact_bundle
from prepayguard.config import load_config
from prepayguard.data.synthetic import generate_synthetic_panel
from prepayguard.pipeline import _data_fingerprint, _stable_run_id, run_experiment
from prepayguard.validation.gates import PROMOTION_CHECK_NAMES


class PipelineTests(unittest.TestCase):
    def test_end_to_end_run_unlocks_final_only_after_controlled_passing_gate(self) -> None:
        base = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        config = replace(
            base,
            experiment=replace(base.experiment, bootstrap_replicates=50),
            synthetic=replace(base.synthetic, n_loans=400),
            challenger=replace(base.challenger, max_iter=25),
            gates=replace(
                base.gates,
                minimum_rows=1,
                minimum_prepay_events=1,
                minimum_credit_events=1,
                minimum_brier_improvement=0.0,
                bootstrap_noninferiority_margin=2.0,
                maximum_ece_regression=1.0,
                maximum_worst_slice_regression=2.0,
            ),
        )
        panel = generate_synthetic_panel(
            config.synthetic.n_loans,
            config.synthetic.start_month,
            config.synthetic.end_month,
            config.experiment.seed,
        )
        with tempfile.TemporaryDirectory() as directory:
            passing_gate = {
                "status": "PROMOTE_TO_FINAL",
                "passed": True,
                "checks": {name: True for name in PROMOTION_CHECK_NAMES},
                "failed_checks": [],
                "policy": {},
            }
            with mock.patch("prepayguard.pipeline.promotion_gate", return_value=passing_gate):
                results = run_experiment(panel, config, directory, "synthetic")
            self.assertTrue(results["promotion_gate"]["passed"])
            self.assertEqual(results["final_test"]["status"], "UNLOCKED_AFTER_GATE")
            for filename in [
                "results.json",
                "validation_report.md",
                "model_card.md",
                "models.joblib",
                "manifest.json",
            ]:
                self.assertTrue((Path(directory) / filename).is_file())
            verified = verify_artifact_bundle(directory, load_models=True)
            self.assertEqual(verified["models_loaded"], ["challenger", "linear", "psa"])

    def test_data_fingerprint_changes_when_content_changes(self) -> None:
        frame = generate_synthetic_panel(100, "2020-01-01", "2022-12-01", 4)
        changed = frame.copy()
        changed.loc[changed.index[0], "credit_score"] += 1
        self.assertNotEqual(_data_fingerprint(frame), _data_fingerprint(changed))

    def test_synthetic_reference_identity_is_cross_platform_stable(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        frame = generate_synthetic_panel(
            config.synthetic.n_loans,
            config.synthetic.start_month,
            config.synthetic.end_month,
            config.experiment.seed,
        )

        self.assertEqual(len(frame), 40_709)
        self.assertEqual(
            _data_fingerprint(frame),
            ("3b463ea22e3188e1fc47eada174dfc9d1adae7e1079e14d798554f0e2e2a3c4c"),
        )
        self.assertEqual(
            _stable_run_id(config, "synthetic", frame),
            "8de58090d1dbcebb",
        )

    def test_run_id_changes_across_software_versions(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        frame = generate_synthetic_panel(100, "2020-01-01", "2022-12-01", 4)
        current = _stable_run_id(config, "synthetic", frame)
        with mock.patch("prepayguard.pipeline.__version__", "999.0.0"):
            other = _stable_run_id(config, "synthetic", frame)
        self.assertNotEqual(current, other)

    def test_nonempty_output_is_rejected_before_panel_validation(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing"
            output.mkdir()
            output.joinpath("known-good.txt").write_text("preserve", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not empty"):
                run_experiment(None, config, output, "must_not_reach_validation")  # type: ignore[arg-type]
            self.assertEqual(output.joinpath("known-good.txt").read_text(), "preserve")

    def test_actual_panel_must_cover_final_label_horizon(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        panel = generate_synthetic_panel(
            100,
            config.synthetic.start_month,
            config.splits.final_test_end,
            config.experiment.seed,
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(ValueError, "full final-test label horizon"),
        ):
            run_experiment(panel, config, Path(directory) / "artifact", "synthetic")


if __name__ == "__main__":
    unittest.main()
