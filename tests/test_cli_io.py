import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prepayguard.cli import main
from prepayguard.data.io import read_table, sha256_file, write_csv_atomic, write_manifest
from prepayguard.data.synthetic import generate_synthetic_panel


class CliAndIoTests(unittest.TestCase):
    def test_csv_validate_command_and_manifest(self) -> None:
        panel = generate_synthetic_panel(100, "2020-01-01", "2022-12-01", 4)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            csv_path = root / "panel.csv"
            manifest_path = root / "manifest.json"
            panel.to_csv(csv_path, index=False)
            self.assertEqual(len(read_table(csv_path)), len(panel))
            self.assertEqual(len(sha256_file(csv_path)), 64)
            write_manifest(manifest_path, {"status": "ok"})
            self.assertTrue(manifest_path.is_file())
            self.assertEqual(main(["validate", "--data", str(csv_path)]), 0)

    def test_unsupported_table_format_fails(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            read_table("not-a-table.txt")

    def test_cli_returns_two_for_missing_file(self) -> None:
        self.assertEqual(main(["validate", "--data", "missing.csv"]), 2)

    def test_version_is_available_without_a_subcommand(self) -> None:
        with mock.patch("sys.stdout"), self.assertRaises(SystemExit) as raised:
            main(["--version"])
        self.assertEqual(raised.exception.code, 0)

    def test_invalid_yaml_is_user_facing_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.yaml"
            path.write_text("experiment: [", encoding="utf-8")
            self.assertEqual(
                main(
                    [
                        "run",
                        "--data",
                        "unused.csv",
                        "--config",
                        str(path),
                        "--output",
                        "x",
                        "--data-mode",
                        "synthetic",
                    ]
                ),
                2,
            )

    def test_csv_round_trip_preserves_opaque_loan_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ids.csv"
            path.write_text("loan_id,value\n001,1\n01,2\nNA,3\n", encoding="utf-8")
            self.assertListEqual(read_table(path)["loan_id"].tolist(), ["001", "01", "NA"])

    def test_csv_publication_race_never_overwrites_competing_output(self) -> None:
        panel = generate_synthetic_panel(100, "2020-01-01", "2022-12-01", 4).head(2)
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "panel.csv"

            def competing_publisher(_source: Path, target: Path) -> None:
                Path(target).write_text("competitor\n", encoding="utf-8")
                raise FileExistsError(target)

            with (
                mock.patch("prepayguard.data.io.os.link", side_effect=competing_publisher),
                self.assertRaisesRegex(ValueError, "already exists"),
            ):
                write_csv_atomic(panel, destination)
            self.assertEqual(destination.read_text(encoding="utf-8"), "competitor\n")
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
