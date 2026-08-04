#!/usr/bin/env python3
"""Compute the deterministic release-candidate source fingerprint."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

EXCLUDED_PARTS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tools",
    ".venv",
    ".venv-qualify",
    "__pycache__",
    "build",
    "dist",
}
EXCLUDED_NAMES = {
    ".coverage",
    "coverage.xml",
    "qualification_manifest.json",
    "release_bundle_manifest.json",
}


def virtual_environment_roots(repo: Path) -> set[Path]:
    """Find Python environments independently of directory naming."""
    return {
        marker.parent
        for marker in repo.rglob("pyvenv.cfg")
        if marker.is_file() and not marker.is_symlink()
    }


def source_files(repo: Path) -> list[Path]:
    result: list[Path] = []
    environment_roots = virtual_environment_roots(repo)

    for path in repo.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        if any(path.is_relative_to(root) for root in environment_roots):
            continue

        relative = path.relative_to(repo)
        if any(part in EXCLUDED_PARTS or part.endswith(".egg-info") for part in relative.parts):
            continue
        if path.name in EXCLUDED_NAMES:
            continue
        if relative.parts[:2] == ("qualification", "results"):
            continue
        if relative.parts and relative.parts[0] == "outputs" and path.name != ".gitkeep":
            continue
        if relative.parts[:2] == ("data", "raw") and path.name != ".gitkeep":
            continue
        result.append(path)

    return sorted(
        result,
        key=lambda item: item.relative_to(repo).as_posix(),
    )


def source_manifest(repo: Path) -> dict[str, Any]:
    digest = hashlib.sha256()
    files: list[dict[str, Any]] = []
    for path in source_files(repo):
        relative = path.relative_to(repo).as_posix()
        content = path.read_bytes()
        file_digest = hashlib.sha256(content).hexdigest()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_digest.encode("ascii"))
        digest.update(b"\n")
        files.append({"path": relative, "size_bytes": len(content), "sha256": file_digest})
    return {
        "algorithm": "sha256(path NUL file_sha256 LF)",
        "fingerprint": digest.hexdigest(),
        "file_count": len(files),
        "files": files,
    }


if __name__ == "__main__":
    repository = Path(__file__).resolve().parents[1]
    print(json.dumps(source_manifest(repository), indent=2, sort_keys=True))
