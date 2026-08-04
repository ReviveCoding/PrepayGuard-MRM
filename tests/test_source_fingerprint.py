from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "source_fingerprint.py"
SPEC = importlib.util.spec_from_file_location(
    "source_fingerprint_under_test",
    SCRIPT,
)

if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Unable to load source fingerprint module")

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class SourceFingerprintTests(unittest.TestCase):
    def test_arbitrarily_named_virtual_environment_is_excluded(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            source = repo / "src" / "project.py"
            source.parent.mkdir()
            source.write_text("VALUE = 1\n", encoding="utf-8")

            before = MODULE.source_manifest(repo)

            environment = repo / "environment-any-name"
            package = environment / "Lib" / "site-packages" / "dependency.py"
            package.parent.mkdir(parents=True)
            (environment / "pyvenv.cfg").write_text(
                "home = C:\\Python311\n",
                encoding="utf-8",
            )
            package.write_text(
                "PLATFORM_VALUE = 'windows'\n",
                encoding="utf-8",
            )

            after = MODULE.source_manifest(repo)
            self.assertEqual(after, before)

    def test_similar_name_without_marker_remains_source(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            candidate = repo / ".venv-reference" / "README.txt"
            candidate.parent.mkdir()
            candidate.write_text(
                "project documentation\n",
                encoding="utf-8",
            )

            paths = {path.relative_to(repo).as_posix() for path in MODULE.source_files(repo)}

            self.assertEqual(
                paths,
                {".venv-reference/README.txt"},
            )


if __name__ == "__main__":
    unittest.main()
