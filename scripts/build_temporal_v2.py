"""Build and qualify the deterministic Option D production-v2 bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from prepayguard.temporal.build import (  # noqa: E402
    V2_ARTIFACT_NAME,
    build_v2_frames,
    write_v2_bundle,
)
from prepayguard.temporal.labels import reconcile_labels  # noqa: E402
from prepayguard.temporal.provenance import (  # noqa: E402
    build_pmms_publication_calendar,
    parse_pmms_history,
    validate_provenance,
)

V1 = ROOT / "data/processed/freddie/prepayguard_one_month_ahead_modeling_v1.csv"
OBSERVATIONS = ROOT / "data/processed/freddie/release47_2019Q1_matched_250_canonical.csv"
LAUS = ROOT / "data/processed/macro/laus_point_in_time_v2.csv"
PMMS_HISTORY = ROOT / "data/raw/macro/v2/retrieval-20260804/freddie_pmms_history.csv"
PMMS_ARCHIVES = ROOT / "data/raw/macro/v2/retrieval-20260804-second-pass/pmms"
QUALIFICATION_NAME = "prepayguard_one_month_ahead_modeling_v2_qualification.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def _split_assignments(months: pd.Series) -> pd.Series:
    config = yaml.safe_load((ROOT / "configs/demo.yaml").read_text(encoding="utf-8"))["splits"]
    values = pd.to_datetime(months)
    result = pd.Series("embargo", index=months.index, dtype="string")
    result.loc[values.le(pd.Timestamp(config["train_end"]))] = "train"
    result.loc[
        values.between(
            pd.Timestamp(config["calibration_start"]), pd.Timestamp(config["calibration_end"])
        )
    ] = "calibration"
    result.loc[
        values.between(
            pd.Timestamp(config["hard_test_start"]), pd.Timestamp(config["hard_test_end"])
        )
    ] = "hard_test"
    result.loc[
        values.between(
            pd.Timestamp(config["final_test_start"]), pd.Timestamp(config["final_test_end"])
        )
    ] = "final_test"
    return result


def _pmms_provenance() -> pd.DataFrame:
    raw = PMMS_HISTORY.read_bytes()
    archives = {
        year: (PMMS_ARCHIVES / f"pmms_archive_{year}.html").read_bytes()
        for year in range(2019, 2026)
    }
    calendar = build_pmms_publication_calendar(raw, archives)
    return parse_pmms_history(
        raw,
        publication_calendar=calendar,
        retrieval_timestamp="2026-08-04T19:28:09.6508065Z",
        start_date="2019-01-01",
        end_date="2025-08-31",
    )


def _validate_laus_provenance(laus: pd.DataFrame) -> dict[str, Any]:
    inventory = json.loads((ROOT / "governance/macro_source_inventory_v2.json").read_bytes())
    expected = {
        reference: pd.to_datetime(stem, format="%m%d%Y").strftime("%Y-%m-%d")
        for reference, stem in inventory["laus"]["required_reference_month_to_archive_stem"]
    }
    states = sorted(set(laus["geography"]))
    references = sorted(set(laus["reference_period"]))
    initial = (
        laus.sort_values("realtime_start")
        .groupby(["geography", "reference_period"], as_index=False)
        .first()
    )
    initial["expected_release"] = initial["reference_period"].map(expected)
    mismatches = initial.loc[
        initial["realtime_start"].ne(initial["expected_release"]),
        ["geography", "reference_period", "realtime_start", "expected_release"],
    ]
    interval_gaps = 0
    for _, group in laus.groupby(["geography", "reference_period"]):
        ordered = group.sort_values("realtime_start")
        starts = pd.to_datetime(ordered["realtime_start"]).iloc[1:].reset_index(drop=True)
        ends = pd.to_datetime(ordered["realtime_end"]).iloc[:-1].reset_index(drop=True)
        interval_gaps += int((starts.ne(ends + pd.Timedelta(days=1))).sum())
    if len(states) != 38 or references != sorted(expected) or not mismatches.empty or interval_gaps:
        raise ValueError(
            "LAUS point-in-time qualification failed: "
            f"states={len(states)}, references={len(references)}, "
            f"release_mismatches={len(mismatches)}, interval_gaps={interval_gaps}"
        )
    return {
        "states": states,
        "state_count": len(states),
        "reference_month_count": len(references),
        "initial_release_date_matches": len(initial),
        "initial_release_date_mismatches": 0,
        "realtime_interval_gaps": 0,
        "seasonal_adjustment": "Seasonally Adjusted",
        "frequency": "Monthly",
        "source_agency": "U.S. Bureau of Labor Statistics",
        "release_id": 112,
    }


def _qualification(
    artifact: pd.DataFrame,
    lineage: pd.DataFrame,
    v1: pd.DataFrame,
    output: Path,
    evidence: dict[str, dict[str, Any]],
    provenance: pd.DataFrame,
    laus_qualification: dict[str, Any],
) -> dict[str, Any]:
    keys = ["loan_id", "as_of_month"]
    left = v1[keys + ["prepay_next_month"]].copy()
    right = artifact[keys + ["prepay_next_month"]].copy()
    for frame in (left, right):
        frame["loan_id"] = frame["loan_id"].astype(str)
        frame["as_of_month"] = pd.to_datetime(frame["as_of_month"]).dt.strftime("%Y-%m-%d")
    reconciliation = reconcile_labels(left, right)
    left_keys = list(left[keys].itertuples(index=False, name=None))
    right_keys = list(right[keys].itertuples(index=False, name=None))
    prohibited = {
        "estimated_current_ltv",
        "hpi",
        "origination_hpi",
        "estimated_property_value",
        "hpi_available",
        "current_balance_ratio",
    }
    splits = _split_assignments(artifact["as_of_month"])
    result = {
        "schema_version": "1.0",
        "decision": "OPTION_D",
        "dataset_contract_status": "QUALIFIED",
        "artifact": evidence[V2_ARTIFACT_NAME],
        "row_count": len(artifact),
        "unique_loan_count": int(artifact["loan_id"].nunique()),
        "date_range": [
            pd.to_datetime(artifact["as_of_month"]).min().strftime("%Y-%m"),
            pd.to_datetime(artifact["as_of_month"]).max().strftime("%Y-%m"),
        ],
        "key_columns": keys,
        "duplicate_key_count": int(artifact.duplicated(keys).sum()),
        "deterministic_order": "loan_id ascending, as_of_month ascending",
        "key_sequence_matches_v1": left_keys == right_keys,
        "key_set_matches_v1": set(left_keys) == set(right_keys),
        "label_reconciliation": reconciliation,
        "split_contract": "configs/demo.yaml",
        "split_counts": {str(k): int(v) for k, v in splits.value_counts().sort_index().items()},
        "schema": list(artifact.columns),
        "dtypes": {column: str(dtype) for column, dtype in artifact.dtypes.items()},
        "prohibited_columns_present": sorted(prohibited & set(artifact.columns)),
        "original_cltv_retained": "original_cltv" in artifact,
        "lineage_rows": len(lineage),
        "lineage_unique_row_ids": not lineage["row_id"].duplicated().any(),
        "lineage_hpi_feature_count": int(
            sum("hpi" in feature for row in lineage["features"] for feature in row)
        ),
        "provenance_source_kinds": sorted(set(provenance["source_kind"])),
        "source_qualification": {"pmms": True, "laus": True},
        "laus_point_in_time_qualification": laus_qualification,
        "inputs": {
            "canonical_observations": {
                "path": OBSERVATIONS.relative_to(ROOT).as_posix(),
                "bytes": OBSERVATIONS.stat().st_size,
                "sha256": _sha256(OBSERVATIONS),
            },
            "qualified_v1_verification_only": {
                "path": V1.relative_to(ROOT).as_posix(),
                "bytes": V1.stat().st_size,
                "sha256": _sha256(V1),
            },
            "laus_point_in_time": {
                "path": LAUS.relative_to(ROOT).as_posix(),
                "bytes": LAUS.stat().st_size,
                "sha256": _sha256(LAUS),
            },
            "pmms_history": {
                "path": PMMS_HISTORY.relative_to(ROOT).as_posix(),
                "bytes": PMMS_HISTORY.stat().st_size,
                "sha256": _sha256(PMMS_HISTORY),
            },
        },
    }
    failures = {
        "row_count": len(artifact) != 8822,
        "duplicate_keys": bool(artifact.duplicated(keys).any()),
        "key_set": set(left_keys) != set(right_keys),
        "labels": reconciliation["label_mismatches"] != 0,
        "prohibited_columns": bool(prohibited & set(artifact.columns)),
        "original_cltv": "original_cltv" not in artifact,
        "lineage": len(lineage) != len(artifact) or lineage["row_id"].duplicated().any(),
        "lineage_hpi": result["lineage_hpi_feature_count"] != 0,
        "source_kinds": result["provenance_source_kinds"] != ["bls_laus", "freddie_pmms"],
    }
    result["gates"] = {name: not failed for name, failed in failures.items()}
    if any(failures.values()):
        raise ValueError(f"Option D qualification gates failed: {failures}")
    qualification_path = output / QUALIFICATION_NAME
    qualification_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-directory", required=True, type=Path)
    args = parser.parse_args()
    output = args.output_directory.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Option D output directory is not empty: {output}")
    observations = pd.read_csv(OBSERVATIONS, dtype={"loan_id": str})
    v1 = pd.read_csv(V1, dtype={"loan_id": str})
    laus = pd.read_csv(LAUS, keep_default_na=False)
    provenance = validate_provenance(pd.concat([_pmms_provenance(), laus], ignore_index=True))
    laus_qualification = _validate_laus_provenance(
        provenance.loc[provenance["source_kind"].eq("bls_laus")].copy()
    )
    frames = build_v2_frames(
        observations,
        provenance,
        loan_source_sha256=_sha256(OBSERVATIONS),
    )
    evidence = write_v2_bundle(
        frames,
        output,
        source_qualification={"pmms": True, "laus": True},
        production=True,
    )
    result = _qualification(
        frames.artifact,
        frames.lineage,
        v1,
        output,
        evidence,
        provenance,
        laus_qualification,
    )
    print(
        f"rows={result['row_count']} labels={result['label_reconciliation']['label_matches']} "
        f"artifact_sha256={result['artifact']['sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
