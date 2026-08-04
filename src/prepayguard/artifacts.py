"""Fail-closed experiment artifact publication and verification."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import platform
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path
from typing import Any

import joblib

from prepayguard import __version__
from prepayguard.data.io import sha256_file, write_json_atomic
from prepayguard.validation.gates import PROMOTION_CHECK_NAMES

ARTIFACT_SCHEMA_VERSION = "1.2"
ARTIFACT_FILES = (
    "results.json",
    "validation_report.md",
    "model_card.md",
    "models.joblib",
)
RUNTIME_DISTRIBUTIONS = ("joblib", "numpy", "pandas", "scikit-learn", "scipy")
MANIFEST_KEYS = {
    "schema_version",
    "package_version",
    "runtime_versions",
    "run_id",
    "data_fingerprint_sha256",
    "files",
    "raw_data_included",
    "final_test_unlocked",
}


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant is not permitted: {value}")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key is not permitted: {key!r}")
        result[key] = value
    return result


def _load_json_strict(path: Path, label: str) -> object:
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(
            text,
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"{label} is unreadable or non-canonical: {path}") from exc


def _runtime_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        **{name: metadata.version(name) for name in RUNTIME_DISTRIBUTIONS},
    }


def ensure_output_available(output_dir: str | Path) -> Path:
    """Validate an output destination before expensive computation starts."""

    destination = Path(output_dir).expanduser().resolve()
    if destination.exists():
        if not destination.is_dir():
            raise ValueError(f"Output path exists and is not a directory: {destination}")
        if any(destination.iterdir()):
            raise ValueError(
                f"Output directory is not empty: {destination}. Choose a new output directory."
            )
    return destination


@contextmanager
def staged_output_directory(output_dir: str | Path) -> Iterator[Path]:
    """Yield a sibling staging directory and publish it only after successful work.

    Existing non-empty output directories are never modified. Renaming a complete
    sibling directory prevents readers from observing a partially written bundle.
    """

    destination = ensure_output_available(output_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.rmdir()
    staging = Path(tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent))
    try:
        yield staging
        os.replace(staging, destination)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def write_artifact_manifest(
    directory: str | Path,
    *,
    run_id: str,
    data_fingerprint: str,
    final_test_unlocked: bool,
) -> dict[str, Any]:
    root = Path(directory)
    files: dict[str, dict[str, int | str]] = {}
    for name in ARTIFACT_FILES:
        path = root / name
        if not path.is_file():
            raise RuntimeError(f"Cannot publish incomplete artifact bundle; missing {name}")
        files[name] = {"sha256": sha256_file(path), "size_bytes": path.stat().st_size}
    manifest: dict[str, Any] = {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "package_version": __version__,
        "runtime_versions": _runtime_versions(),
        "run_id": run_id,
        "data_fingerprint_sha256": data_fingerprint,
        "files": files,
        "raw_data_included": False,
        "final_test_unlocked": bool(final_test_unlocked),
    }
    write_json_atomic(root / "manifest.json", manifest)
    return manifest


def verify_artifact_bundle(directory: str | Path, *, load_models: bool = False) -> dict[str, Any]:
    """Validate a complete bundle before optional trusted model deserialization.

    ``joblib``/pickle artifacts can execute code while loading. Callers must only set
    ``load_models=True`` for an artifact they trust after checksum verification.
    """

    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Artifact root must be a real directory, not a symlink: {root}")
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError(f"Artifact manifest is missing: {manifest_path}")
    manifest = _load_json_strict(manifest_path, "Artifact manifest")
    if not isinstance(manifest, dict):
        raise ValueError("Artifact manifest root must be an object")
    if set(manifest) != MANIFEST_KEYS:
        raise ValueError(
            "Artifact manifest fields are incomplete or unexpected; "
            f"missing={sorted(MANIFEST_KEYS - set(manifest))}, "
            f"extra={sorted(set(manifest) - MANIFEST_KEYS)}"
        )
    if manifest.get("schema_version") != ARTIFACT_SCHEMA_VERSION:
        raise ValueError(
            "Unsupported artifact schema_version: "
            f"{manifest.get('schema_version')!r}; expected {ARTIFACT_SCHEMA_VERSION!r}"
        )
    package_version = manifest.get("package_version")
    if not isinstance(package_version, str) or not package_version:
        raise ValueError("Artifact package_version must be a non-empty string")
    run_id = manifest.get("run_id")
    if not isinstance(run_id, str) or re.fullmatch(r"[0-9a-f]{16}", run_id) is None:
        raise ValueError("Artifact run_id must be a lowercase 16-character hexadecimal digest")
    data_fingerprint = manifest.get("data_fingerprint_sha256")
    if (
        not isinstance(data_fingerprint, str)
        or re.fullmatch(r"[0-9a-f]{64}", data_fingerprint) is None
    ):
        raise ValueError("Artifact data fingerprint must be a lowercase SHA-256 digest")
    runtime_versions = manifest.get("runtime_versions")
    expected_runtime_keys = {"python", *RUNTIME_DISTRIBUTIONS}
    if not isinstance(runtime_versions, dict) or set(runtime_versions) != expected_runtime_keys:
        raise ValueError("Artifact runtime_versions is incomplete or unexpected")
    if not all(isinstance(value, str) and value for value in runtime_versions.values()):
        raise ValueError("Artifact runtime versions must be non-empty strings")
    if manifest.get("raw_data_included") is not False:
        raise ValueError("Artifact manifest must explicitly state raw_data_included=false")
    final_test_unlocked = manifest.get("final_test_unlocked")
    if type(final_test_unlocked) is not bool:
        raise ValueError("Artifact final_test_unlocked must be a boolean")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != set(ARTIFACT_FILES):
        raise ValueError("Artifact manifest file set is incomplete or unexpected")
    entries = list(root.iterdir())
    if any(path.is_symlink() for path in entries):
        raise ValueError("Artifact bundle cannot contain symbolic links")
    actual_files = {path.name for path in entries}
    expected_files = set(ARTIFACT_FILES) | {"manifest.json"}
    if actual_files != expected_files:
        raise ValueError(
            "Artifact directory file set is incomplete or unexpected; "
            f"missing={sorted(expected_files - actual_files)}, "
            f"extra={sorted(actual_files - expected_files)}"
        )
    for name in ARTIFACT_FILES:
        entry = files[name]
        if not isinstance(entry, dict) or set(entry) != {"sha256", "size_bytes"}:
            raise ValueError(f"Invalid manifest entry for {name}")
        path = root / name
        if not path.is_file():
            raise ValueError(f"Artifact file is missing: {name}")
        expected_size = entry.get("size_bytes")
        expected_digest = entry.get("sha256")
        if type(expected_size) is not int or expected_size <= 0:
            raise ValueError(f"Invalid manifest size for {name}")
        if (
            not isinstance(expected_digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", expected_digest) is None
        ):
            raise ValueError(f"Invalid manifest checksum for {name}")
        if path.stat().st_size != expected_size:
            raise ValueError(f"Artifact size mismatch: {name}")
        if sha256_file(path) != expected_digest:
            raise ValueError(f"Artifact checksum mismatch: {name}")
    results = _load_json_strict(root / "results.json", "Artifact results.json")
    if not isinstance(results, dict) or not isinstance(results.get("experiment"), dict):
        raise ValueError("Artifact results.json must contain an experiment object")
    if results["experiment"].get("run_id") != run_id:
        raise ValueError("Artifact run_id does not match results.json")
    if results["experiment"].get("data_fingerprint_sha256") != data_fingerprint:
        raise ValueError("Artifact data fingerprint does not match results.json")
    final_test = results.get("final_test")
    if not isinstance(final_test, dict) or not isinstance(final_test.get("status"), str):
        raise ValueError("Artifact results.json must contain a final_test status")
    if final_test["status"] not in {"LOCKED_GATE_FAILED", "UNLOCKED_AFTER_GATE"}:
        raise ValueError(f"Artifact final_test status is invalid: {final_test['status']!r}")
    results_unlocked = final_test["status"] == "UNLOCKED_AFTER_GATE"
    if not results_unlocked and set(final_test) != {"status"}:
        raise ValueError("Locked final_test must not contain final metrics or unexpected fields")
    if results_unlocked and set(final_test) != {
        "status",
        "psa",
        "linear",
        "challenger",
        "bootstrap",
    }:
        raise ValueError("Unlocked final_test fields are incomplete or unexpected")
    if final_test_unlocked != results_unlocked:
        raise ValueError("Artifact final-test lock state does not match results.json")
    gate = results.get("promotion_gate")
    if not isinstance(gate, dict) or type(gate.get("passed")) is not bool:
        raise ValueError("Artifact results.json must contain a boolean promotion gate decision")
    expected_gate_status = "PROMOTE_TO_FINAL" if gate["passed"] else "DO_NOT_PROMOTE"
    if gate.get("status") != expected_gate_status:
        raise ValueError("Artifact promotion gate status is internally inconsistent")
    if gate["passed"] != results_unlocked:
        raise ValueError("Artifact promotion gate decision does not match final-test lock state")
    checks = gate.get("checks")
    if not isinstance(checks, dict) or not checks or type(next(iter(checks.values()))) is not bool:
        raise ValueError("Artifact promotion checks must be a non-empty boolean mapping")
    if set(checks) != set(PROMOTION_CHECK_NAMES):
        raise ValueError("Artifact promotion checks are incomplete or unexpected")
    if not all(type(value) is bool for value in checks.values()):
        raise ValueError("Artifact promotion checks must contain only booleans")
    if gate["passed"] != all(checks.values()):
        raise ValueError("Artifact promotion gate decision does not match its checks")
    failed_checks = gate.get("failed_checks")
    expected_failed = [name for name, value in checks.items() if not value]
    if (
        not isinstance(failed_checks, list)
        or not all(isinstance(name, str) for name in failed_checks)
        or len(failed_checks) != len(set(failed_checks))
        or set(failed_checks) != set(expected_failed)
    ):
        raise ValueError("Artifact failed_checks does not match its promotion checks")
    selected_baseline = results.get("selected_baseline")
    if selected_baseline not in {"psa", "linear"}:
        raise ValueError("Artifact selected_baseline must be psa or linear")
    baseline_selection = results.get("baseline_selection")
    if not isinstance(baseline_selection, dict) or set(baseline_selection) != {
        "period",
        "candidates",
    }:
        raise ValueError("Artifact baseline_selection is incomplete or unexpected")
    candidates = baseline_selection.get("candidates")
    if baseline_selection.get("period") != "calibration" or not isinstance(candidates, dict):
        raise ValueError("Artifact baseline must be selected on calibration data")
    if set(candidates) != {"psa", "linear"} or not all(
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and 0.0 <= float(value) <= 2.0
        for value in candidates.values()
    ):
        raise ValueError("Artifact baseline candidate metrics are invalid")
    expected_baseline = min(("psa", "linear"), key=lambda name: float(candidates[name]))
    if selected_baseline != expected_baseline:
        raise ValueError("Artifact selected_baseline does not match calibration metrics")
    loaded_model_names: list[str] = []
    if load_models:
        if package_version != __version__:
            raise ValueError(
                f"Artifact package version {package_version!r} does not match {__version__!r}"
            )
        current_runtime = _runtime_versions()
        if runtime_versions != current_runtime:
            mismatches = {
                name: {"artifact": runtime_versions.get(name), "current": current_runtime[name]}
                for name in sorted(current_runtime)
                if runtime_versions.get(name) != current_runtime[name]
            }
            raise ValueError(f"Artifact runtime versions do not match: {mismatches}")
        model_path = root / "models.joblib"
        model_bytes = model_path.read_bytes()
        if hashlib.sha256(model_bytes).hexdigest() != files["models.joblib"]["sha256"]:
            raise ValueError("Artifact checksum changed before model loading")
        # Deserialize the exact immutable bytes that were hashed. Reading again from
        # a live path would leave a checksum-to-load race.
        models = joblib.load(io.BytesIO(model_bytes))
        if not isinstance(models, dict) or set(models) != {"psa", "linear", "challenger"}:
            raise ValueError("Trusted model bundle has an unexpected model set")
        loaded_model_names = sorted(models)
    return {
        "status": "VERIFIED",
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "run_id": run_id,
        "files_verified": len(ARTIFACT_FILES),
        "models_loaded": loaded_model_names,
    }
