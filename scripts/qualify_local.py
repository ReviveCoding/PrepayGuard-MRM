#!/usr/bin/env python3
"""Canonical local/CI quality-gate runner for PrepayGuard-MRM."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Security note: subprocess is limited to locally constructed argv lists without a shell.


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("core", "standard"), default="standard")
    parser.add_argument("--output-dir", default="qualification/results/local")
    return parser


def _venv_python(root: Path) -> Path:
    return root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _source_manifest(repo: Path) -> dict[str, Any]:
    """Load the canonical fingerprint implementation without relying on import path state."""

    script = repo / "scripts" / "source_fingerprint.py"
    spec = importlib.util.spec_from_file_location("prepayguard_source_fingerprint", script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load source fingerprint implementation: {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = module.source_manifest(repo)
    if not isinstance(manifest, dict):
        raise RuntimeError("Source fingerprint implementation returned an invalid manifest")
    return manifest


def _source_identity(manifest: dict[str, Any]) -> dict[str, Any]:
    """Retain the stable identity fields needed in qualification evidence."""

    return {
        "algorithm": manifest["algorithm"],
        "fingerprint": manifest["fingerprint"],
        "file_count": manifest["file_count"],
    }


def _distribution_record(path: Path) -> dict[str, Any]:
    with path.open("rb") as file_object:
        digest = hashlib.file_digest(file_object, "sha256").hexdigest()
    return {
        "filename": path.name,
        "size_bytes": path.stat().st_size,
        "sha256": digest,
    }


def _clear_generated_test_state(repo: Path) -> None:
    """Remove stale local bytecode and coverage data before measuring this source tree."""

    for name in (".coverage", "coverage.xml"):
        path = repo / name
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            raise RuntimeError(f"Expected generated test state to be a file: {path}")
    for name in (".pytest_cache", ".mypy_cache", ".ruff_cache"):
        path = repo / name
        if path.is_symlink():
            raise RuntimeError(f"Refusing to clean a symlinked cache: {path}")
        if path.exists():
            shutil.rmtree(path)
    for source_root in (repo / "src", repo / "tests", repo / "scripts"):
        for cache in source_root.rglob("__pycache__"):
            if cache.is_symlink():
                raise RuntimeError(f"Refusing to clean a symlinked bytecode cache: {cache}")
            if cache.exists():
                shutil.rmtree(cache)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo = Path(__file__).resolve().parents[1]
    output = (repo / args.output_dir).resolve()
    if output.is_symlink() or (output.exists() and (not output.is_dir() or any(output.iterdir()))):
        print(f"ERROR: qualification output must be a new or empty real directory: {output}")
        return 2
    output.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    evidence: dict[str, Any] = {}
    _clear_generated_test_state(repo)
    source_before = _source_manifest(repo)
    evidence["source_identity"] = {"before": _source_identity(source_before), "after": None}

    def run(
        name: str,
        command: list[str],
        cwd: Path = repo,
        expected_returncodes: tuple[int, ...] = (0,),
    ) -> str:
        started = time.perf_counter()
        # Commands are locally constructed argv lists; no shell is involved.
        completed = subprocess.run(  # nosec B603
            command,
            cwd=cwd,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        duration = time.perf_counter() - started
        log_path = output / f"{len(records) + 1:02d}-{name}.log"
        log_path.write_text(completed.stdout, encoding="utf-8")
        log_reference = (
            str(log_path.relative_to(repo)) if log_path.is_relative_to(repo) else str(log_path)
        )
        record = {
            "name": name,
            "command": command,
            "cwd": str(cwd),
            "exit_code": completed.returncode,
            "duration_seconds": round(duration, 3),
            "log": log_reference,
        }
        records.append(record)
        print(f"[{name}] exit={completed.returncode} duration={duration:.2f}s")
        if completed.returncode not in expected_returncodes:
            _write_summary(output, args.profile, records, "FAILED", evidence)
            raise SystemExit(completed.returncode)
        return completed.stdout

    version = sys.version_info
    if not ((3, 11) <= version[:2] <= (3, 12)):
        print("ERROR: qualification requires supported Python 3.11 or 3.12", file=sys.stderr)
        _write_summary(output, args.profile, records, "FAILED", evidence)
        return 2

    python = sys.executable
    run("pip-check", [python, "-m", "pip", "check"])
    run("environment-inventory", [python, "-m", "pip", "freeze", "--all"])
    run(
        "dependency-audit",
        [
            python,
            "-m",
            "pip_audit",
            "--strict",
            "--progress-spinner",
            "off",
            "--cache-dir",
            str(output / "pip-audit-cache"),
            str(repo),
        ],
    )
    run("ruff-format", [python, "-m", "ruff", "format", "--check", "."])
    run("ruff-lint", [python, "-m", "ruff", "check", "."])
    run("bandit", [python, "-m", "bandit", "-r", "src", "scripts", "-q"])
    run("mypy", [python, "-m", "mypy", "src"])
    run("collect", [python, "-m", "pytest", "--collect-only", "-q"])
    suite_repetitions = 2 if args.profile == "standard" else 1
    coverage_fail_under = 80 if args.profile == "standard" else 75
    evidence["coverage_fail_under"] = coverage_fail_under
    for index in range(suite_repetitions):
        run(
            f"pytest-{index + 1}",
            [
                python,
                "-m",
                "pytest",
                "--cov=prepayguard",
                "--cov-branch",
                "--cov-report=term-missing",
                f"--cov-fail-under={coverage_fail_under}",
            ],
        )
    run("unittest", [python, "-m", "unittest", "discover", "-s", "tests", "-v"])
    for generated in (repo / "dist", repo / "build"):
        if generated.exists():
            shutil.rmtree(generated)
        if generated.exists():
            raise RuntimeError(f"Failed to clean generated build path: {generated}")
    run("build", [python, "scripts/build_release.py"])
    distributions = sorted((repo / "dist").glob("*"))
    wheels = sorted((repo / "dist").glob("*.whl"))
    source_distributions = sorted((repo / "dist").glob("*.tar.gz"))
    if len(distributions) != 2 or len(wheels) != 1 or len(source_distributions) != 1:
        print(
            "ERROR: build must produce exactly one wheel and one .tar.gz source distribution",
            file=sys.stderr,
        )
        _write_summary(output, args.profile, records, "FAILED", evidence)
        return 2
    evidence["distributions"] = [_distribution_record(path) for path in distributions]
    run("twine", [python, "-m", "twine", "check", "--strict", *map(str, distributions)])

    smoke_repetitions = 3 if args.profile == "standard" else 2
    with tempfile.TemporaryDirectory(prefix="prepayguard-qualified-") as directory:
        clean_root = Path(directory)
        run("venv", [python, "-m", "venv", str(clean_root / "venv")])
        clean_python = _venv_python(clean_root / "venv")
        run(
            "wheel-env-pip-upgrade",
            [
                str(clean_python),
                "-m",
                "pip",
                "install",
                "--upgrade",
                "-c",
                str(repo / "constraints" / "qualification.txt"),
                "pip",
            ],
        )
        run(
            "wheel-install",
            [str(clean_python), "-m", "pip", "install", "--no-cache-dir", str(wheels[0])],
        )
        run("wheel-pip-check", [str(clean_python), "-m", "pip", "check"])
        run("installed-version", [str(clean_python), "-m", "prepayguard", "--version"], clean_root)
        run("installed-help", [str(clean_python), "-m", "prepayguard", "--help"], clean_root)
        deterministic_observations: list[dict[str, Any]] = []
        for index in range(smoke_repetitions):
            artifact = clean_root / f"demo-{index + 1}"
            demo_output = run(
                f"installed-demo-{index + 1}",
                [
                    str(clean_python),
                    "-m",
                    "prepayguard",
                    "demo",
                    "--output",
                    str(artifact),
                ],
                clean_root,
            )
            try:
                summary = json.loads(demo_output)
                deterministic_observations.append(
                    {
                        "run_id": summary["run_id"],
                        "selected_baseline": summary["selected_baseline"],
                        "promotion_status": summary["promotion_status"],
                        "hard_test_challenger_brier": summary["hard_test_challenger_brier"],
                        "final_test_status": summary["final_test_status"],
                    }
                )
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                print(f"ERROR: installed demo summary is invalid: {exc}", file=sys.stderr)
                _write_summary(output, args.profile, records, "FAILED", evidence)
                return 2
            run(
                f"artifact-reload-{index + 1}",
                [
                    str(clean_python),
                    "-m",
                    "prepayguard",
                    "verify-artifact",
                    "--artifact",
                    str(artifact),
                    "--load-models",
                ],
                clean_root,
            )
            if index == 0:
                collision_output = run(
                    "installed-output-collision",
                    [
                        str(clean_python),
                        "-m",
                        "prepayguard",
                        "demo",
                        "--output",
                        str(artifact),
                    ],
                    clean_root,
                    expected_returncodes=(2,),
                )
                if "not empty" not in collision_output:
                    print("ERROR: collision failure did not identify the non-empty output")
                    _write_summary(output, args.profile, records, "FAILED", evidence)
                    return 2
        if len({json.dumps(item, sort_keys=True) for item in deterministic_observations}) != 1:
            print("ERROR: repeated installed demos produced different controlled outputs")
            evidence["deterministic_observations"] = deterministic_observations
            _write_summary(output, args.profile, records, "FAILED", evidence)
            return 2
        evidence["deterministic_observations"] = deterministic_observations

    source_after = _source_manifest(repo)
    source_unchanged = source_after == source_before
    evidence["source_identity"]["after"] = _source_identity(source_after)
    evidence["source_identity"]["unchanged"] = source_unchanged
    if not source_unchanged:
        print("ERROR: release source changed during qualification", file=sys.stderr)
        _write_summary(output, args.profile, records, "FAILED", evidence)
        return 2

    _write_summary(output, args.profile, records, "PASSED", evidence)
    print("PREPAYGUARD_QUALIFICATION=PASS")
    return 0


def _write_summary(
    output: Path,
    profile: str,
    records: list[dict[str, Any]],
    status: str,
    evidence: dict[str, Any],
) -> None:
    payload = {
        "schema_version": "1.1",
        "profile": profile.upper(),
        "status": status,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "architecture": platform.machine(),
        },
        "commands": records,
        **evidence,
    }
    (output / "command_results.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    raise SystemExit(main())
