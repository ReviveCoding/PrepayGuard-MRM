import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from prepayguard.artifacts import (
    ARTIFACT_FILES,
    staged_output_directory,
    verify_artifact_bundle,
    write_artifact_manifest,
)
from prepayguard.data.io import write_json_atomic
from prepayguard.validation.gates import PROMOTION_CHECK_NAMES


class ArtifactTests(unittest.TestCase):
    @staticmethod
    def _failed_checks() -> dict[str, bool]:
        return {name: False for name in PROMOTION_CHECK_NAMES}

    def _bundle(self, root: Path) -> None:
        for name in ARTIFACT_FILES:
            if name == "results.json":
                root.joinpath(name).write_text(
                    json.dumps(
                        {
                            "experiment": {
                                "run_id": "0" * 16,
                                "data_fingerprint_sha256": "0" * 64,
                            },
                            "promotion_gate": {
                                "passed": False,
                                "status": "DO_NOT_PROMOTE",
                                "checks": self._failed_checks(),
                                "failed_checks": list(PROMOTION_CHECK_NAMES),
                            },
                            "selected_baseline": "psa",
                            "baseline_selection": {
                                "period": "calibration",
                                "candidates": {"psa": 0.2, "linear": 0.3},
                            },
                            "final_test": {"status": "LOCKED_GATE_FAILED"},
                        }
                    ),
                    encoding="utf-8",
                )
            else:
                root.joinpath(name).write_bytes(f"fixture:{name}".encode())
        write_artifact_manifest(
            root,
            run_id="0" * 16,
            data_fingerprint="0" * 64,
            final_test_unlocked=False,
        )

    def test_bundle_verification_detects_corruption_before_deserialization(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            self.assertEqual(verify_artifact_bundle(root)["status"], "VERIFIED")
            root.joinpath("models.joblib").write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                verify_artifact_bundle(root, load_models=True)

    def test_unexpected_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            root.joinpath("unexpected.bin").write_bytes(b"not declared")
            with self.assertRaisesRegex(ValueError, "unexpected"):
                verify_artifact_bundle(root)

    def test_unexpected_directory_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            root.joinpath("undeclared").mkdir()
            with self.assertRaisesRegex(ValueError, "unexpected"):
                verify_artifact_bundle(root)

    def test_malformed_results_shape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            root.joinpath("results.json").write_text("[]\n", encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "experiment object"):
                verify_artifact_bundle(root)

    def test_runtime_mismatch_is_rejected_before_deserialization(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            manifest_path = root / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["runtime_versions"]["python"] = "0.0.0"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with (
                mock.patch("prepayguard.artifacts.joblib.load") as load,
                self.assertRaisesRegex(ValueError, "runtime versions do not match"),
            ):
                verify_artifact_bundle(root, load_models=True)
            load.assert_not_called()

    def test_manifest_cannot_claim_an_unlocked_final_test_when_results_are_locked(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            manifest_path = root / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["final_test_unlocked"] = True
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "lock state"):
                verify_artifact_bundle(root)

    def test_manifest_data_fingerprint_must_match_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            manifest_path = root / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["data_fingerprint_sha256"] = "1" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "fingerprint does not match"):
                verify_artifact_bundle(root)

    def test_gate_decision_must_match_final_test_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            results = json.loads(results_path.read_text(encoding="utf-8"))
            results["promotion_gate"] = {
                "passed": True,
                "status": "PROMOTE_TO_FINAL",
                "checks": {name: True for name in PROMOTION_CHECK_NAMES},
                "failed_checks": [],
            }
            results_path.write_text(json.dumps(results), encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "gate decision"):
                verify_artifact_bundle(root)

    def test_duplicate_json_keys_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            text = results_path.read_text(encoding="utf-8")
            duplicate = text.replace(
                f'"run_id": "{"0" * 16}"',
                f'"run_id": "bad", "run_id": "{"0" * 16}"',
            )
            results_path.write_text(duplicate, encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "non-canonical"):
                verify_artifact_bundle(root)

    def test_locked_final_metrics_are_rejected_even_when_rehashed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            results = json.loads(results_path.read_text(encoding="utf-8"))
            results["final_test"]["challenger"] = {"multiclass_brier": 0.0}
            results_path.write_text(json.dumps(results), encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "must not contain final metrics"):
                verify_artifact_bundle(root)

    def test_gate_checks_cannot_disagree_with_decision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            results = json.loads(results_path.read_text(encoding="utf-8"))
            results["promotion_gate"]["checks"] = {name: True for name in PROMOTION_CHECK_NAMES}
            results["promotion_gate"]["failed_checks"] = []
            results_path.write_text(json.dumps(results), encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "does not match its checks"):
                verify_artifact_bundle(root)

    def test_failed_check_order_is_not_semantically_significant(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            results = json.loads(results_path.read_text(encoding="utf-8"))
            results["promotion_gate"]["checks"] = self._failed_checks()
            results["promotion_gate"]["failed_checks"] = list(reversed(PROMOTION_CHECK_NAMES))
            results_path.write_text(json.dumps(results, sort_keys=True), encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            self.assertEqual(verify_artifact_bundle(root)["status"], "VERIFIED")

    def test_required_promotion_check_cannot_be_omitted_and_rehashed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            results = json.loads(results_path.read_text(encoding="utf-8"))
            omitted = PROMOTION_CHECK_NAMES[-1]
            del results["promotion_gate"]["checks"][omitted]
            results["promotion_gate"]["failed_checks"].remove(omitted)
            results_path.write_text(json.dumps(results), encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "incomplete or unexpected"):
                verify_artifact_bundle(root)

    def test_baseline_selection_brier_must_be_in_score_range(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._bundle(root)
            results_path = root / "results.json"
            results = json.loads(results_path.read_text(encoding="utf-8"))
            results["baseline_selection"]["candidates"]["psa"] = -0.1
            results_path.write_text(json.dumps(results), encoding="utf-8")
            write_artifact_manifest(
                root,
                run_id="0" * 16,
                data_fingerprint="0" * 64,
                final_test_unlocked=False,
            )
            with self.assertRaisesRegex(ValueError, "candidate metrics are invalid"):
                verify_artifact_bundle(root)

    def test_staging_failure_preserves_existing_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "published"
            destination.mkdir()
            destination.joinpath("known-good.txt").write_text("good", encoding="utf-8")
            with (
                self.assertRaisesRegex(ValueError, "not empty"),
                staged_output_directory(destination),
            ):
                self.fail("existing output must be rejected")
            self.assertEqual(destination.joinpath("known-good.txt").read_text(), "good")

    def test_atomic_json_failure_preserves_previous_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "state.json"
            destination.write_text('{"state":"good"}\n', encoding="utf-8")
            with (
                mock.patch("prepayguard.data.io.os.replace", side_effect=OSError("injected")),
                self.assertRaisesRegex(OSError, "injected"),
            ):
                write_json_atomic(destination, {"state": "new"})
            self.assertEqual(destination.read_text(encoding="utf-8"), '{"state":"good"}\n')
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_concurrent_publish_has_one_winner_and_no_partial_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "published"
            barrier = threading.Barrier(2)
            outcomes: list[str] = []

            def publish(marker: str) -> None:
                try:
                    with staged_output_directory(destination) as staging:
                        staging.joinpath("marker.txt").write_text(marker, encoding="utf-8")
                        self.assertFalse(destination.exists())
                        barrier.wait(timeout=5)
                    outcomes.append("published")
                except OSError:
                    outcomes.append("rejected")

            threads = [
                threading.Thread(target=publish, args=("a",)),
                threading.Thread(target=publish, args=("b",)),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            self.assertFalse(any(thread.is_alive() for thread in threads))
            self.assertCountEqual(outcomes, ["published", "rejected"])
            self.assertIn(destination.joinpath("marker.txt").read_text(), {"a", "b"})


if __name__ == "__main__":
    unittest.main()
