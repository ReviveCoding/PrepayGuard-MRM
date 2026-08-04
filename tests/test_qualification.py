import tempfile
import unittest
from pathlib import Path

from scripts.qualify_local import _distribution_record, _source_identity, main


class QualificationRunnerTests(unittest.TestCase):
    def test_source_identity_retains_required_evidence(self) -> None:
        self.assertEqual(
            _source_identity(
                {
                    "algorithm": "sha256(path NUL file_sha256 LF)",
                    "fingerprint": "a" * 64,
                    "file_count": 74,
                    "files": [{"path": "ignored-in-summary"}],
                }
            ),
            {
                "algorithm": "sha256(path NUL file_sha256 LF)",
                "fingerprint": "a" * 64,
                "file_count": 74,
            },
        )

    def test_distribution_record_contains_size_and_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "package.whl"
            artifact.write_bytes(b"release-bytes")
            self.assertEqual(
                _distribution_record(artifact),
                {
                    "filename": "package.whl",
                    "size_bytes": 13,
                    "sha256": ("a7240e889d036c5a4a5538438f3863fc18085e08ff537f7b89b2295937457d8a"),
                },
            )

    def test_nonempty_evidence_directory_is_rejected_before_commands_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            output.joinpath("99-stale.log").write_text("stale\n", encoding="utf-8")
            self.assertEqual(main(["--profile", "core", "--output-dir", str(output)]), 2)
            self.assertEqual(output.joinpath("99-stale.log").read_text(encoding="utf-8"), "stale\n")


if __name__ == "__main__":
    unittest.main()
