from __future__ import annotations

import json
import re
import tomllib
import unittest
from pathlib import Path


class ReleaseMetadataTests(unittest.TestCase):
    def test_release_version_is_consistent(self) -> None:
        repo = Path(__file__).parents[1]
        version = tomllib.loads(repo.joinpath("pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ]["version"]

        init_text = repo.joinpath("src/prepayguard/__init__.py").read_text(encoding="utf-8")
        init_match = re.search(r'^__version__ = "([^"]+)"$', init_text, flags=re.MULTILINE)
        self.assertIsNotNone(init_match)
        self.assertEqual(init_match.group(1), version)  # type: ignore[union-attr]

        citation = repo.joinpath("CITATION.cff").read_text(encoding="utf-8")
        self.assertRegex(citation, rf"(?m)^version: {re.escape(version)}$")
        self.assertTrue(
            repo.joinpath("RELEASE_NOTES.md")
            .read_text(encoding="utf-8")
            .startswith(f"# PrepayGuard-MRM {version} release notes\n")
        )
        handoff = json.loads(
            repo.joinpath("release_candidate_handoff.json").read_text(encoding="utf-8")
        )
        self.assertEqual(handoff["version"], version)


if __name__ == "__main__":
    unittest.main()
