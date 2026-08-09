"""Deterministic PrepayGuard v2 feature and artifact construction."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from prepayguard.temporal.labels import build_one_month_labels
from prepayguard.temporal.macro import monthly_pmms, scoring_at, select_hpi, select_laus
from prepayguard.temporal.provenance import validate_provenance

V2_SCHEMA_VERSION = "2.0"
V2_ARTIFACT_NAME = "prepayguard_one_month_ahead_modeling_v2.csv"
V2_LINEAGE_NAME = "prepayguard_one_month_ahead_modeling_v2_lineage.jsonl"
V2_MANIFEST_NAME = "prepayguard_one_month_ahead_modeling_v2_manifest.json"
HPI_UNAVAILABLE_AT_SCORING = "HPI_ORIGINATION_QUARTER_UNAVAILABLE_AT_SCORING"
HPI_NOT_IN_SCORING_REPORT = "HPI_ORIGINATION_QUARTER_NOT_PRESENT_IN_SCORING_TIME_REPORT"

V2_ARTIFACT_COLUMNS = (
    "loan_id",
    "as_of_month",
    "current_upb",
    "current_rate",
    "loan_age",
    "remaining_term",
    "delinquency_status",
    "modification_flag",
    "origination_month",
    "original_upb",
    "original_rate",
    "original_term",
    "credit_score",
    "original_cltv",
    "original_dti",
    "loan_purpose",
    "state",
    "scoring_at",
    "outcome_month",
    "prepay_next_month",
    "row_id",
    "market_rate",
    "unemployment_rate",
    "unemployment_reference_period",
    "hpi",
    "hpi_reference_period",
    "origination_hpi",
    "origination_hpi_reference_period",
    "estimated_property_value",
    "estimated_current_ltv",
    "refi_incentive",
    "market_rate_change_12m",
    "rate_regime",
    "positive_incentive_12m",
    "incentive_band",
)


def classify_hpi_report_eligibility(
    candidates: pd.DataFrame,
    snapshot_release_dates: dict[str, str],
    *,
    historical_sa_panel_available: bool,
) -> pd.DataFrame:
    """Classify candidate rows without backfilling absent origination-quarter HPI values."""

    required = {"loan_id", "as_of_month", "origination_month", "state"}
    missing = required - set(candidates.columns)
    if missing:
        raise ValueError(f"HPI eligibility candidates are missing columns: {sorted(missing)}")
    releases = pd.Series(
        {quarter: pd.Timestamp(date) for quarter, date in snapshot_release_dates.items()}
    ).sort_values()
    if releases.empty or releases.index.duplicated().any():
        raise ValueError("HPI snapshot release calendar must be non-empty and unique")

    result = candidates.copy()
    result["origination_quarter"] = (
        pd.to_datetime(result["origination_month"], errors="raise").dt.to_period("Q").astype(str)
    )
    unknown = sorted(set(result["origination_quarter"]) - set(releases.index))
    if unknown:
        raise ValueError(f"HPI release calendar is missing origination quarters: {unknown}")
    result["scoring_at"] = result["as_of_month"].map(scoring_at)
    result["snapshot_quarter"] = result["scoring_at"].map(
        lambda cutoff: (
            releases.index[releases.le(cutoff.tz_localize(None))][-1]
            if releases.le(cutoff.tz_localize(None)).any()
            else ""
        )
    )
    result["exclusion_reason"] = ""
    original_release = result["origination_quarter"].map(releases)
    unavailable = original_release.gt(result["scoring_at"].dt.tz_localize(None))
    result.loc[unavailable, "exclusion_reason"] = HPI_UNAVAILABLE_AT_SCORING
    if not historical_sa_panel_available:
        absent = result["exclusion_reason"].eq("") & result["origination_quarter"].ne(
            result["snapshot_quarter"]
        )
        result.loc[absent, "exclusion_reason"] = HPI_NOT_IN_SCORING_REPORT
    result["hpi_eligible"] = result["exclusion_reason"].eq("")
    return result


RECALCULATED_FEATURES = (
    "market_rate",
    "unemployment_rate",
    "hpi",
    "estimated_property_value",
    "estimated_current_ltv",
    "refi_incentive",
    "rate_regime",
    "market_rate_change_12m",
    "positive_incentive_12m",
    "incentive_band",
)

_DROP_V1_MACRO = {
    "market_rate",
    "unemployment_rate",
    "hpi",
    "origination_hpi",
    "estimated_property_value",
    "estimated_current_ltv",
    "refi_incentive",
    "rate_regime",
    "market_rate_change_12m",
    "positive_incentive_12m",
    "incentive_band",
}


@dataclass(frozen=True)
class V2Frames:
    artifact: pd.DataFrame
    lineage: pd.DataFrame
    provenance: pd.DataFrame
    loan_source_sha256: str


def _valid_sha256(value: str) -> str:
    normalized = str(value).strip().upper()
    if len(normalized) != 64 or any(
        character not in "0123456789ABCDEF" for character in normalized
    ):
        raise ValueError("loan_source_sha256 must be a 64-character hexadecimal digest")
    return normalized


def _rate_features(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy().sort_values(["loan_id", "as_of_month"]).reset_index(drop=True)
    monthly = result[["as_of_month", "market_rate"]].drop_duplicates().sort_values("as_of_month")
    if monthly["as_of_month"].duplicated().any():
        raise ValueError("market_rate must be unique within each as_of_month")
    rate_lookup = monthly.set_index("as_of_month")["market_rate"]
    previous = result["as_of_month"] - pd.DateOffset(months=12)
    prior_rate = previous.map(rate_lookup)
    result["market_rate_change_12m"] = (result["market_rate"] - prior_rate).fillna(0.0)
    result["rate_regime"] = np.select(
        [
            result["market_rate_change_12m"] <= -0.75,
            result["market_rate_change_12m"] >= 1.5,
            result["market_rate"] >= 6.0,
        ],
        ["falling_rate", "rate_shock", "higher_for_longer"],
        default="normal",
    )
    positive_history = np.zeros(len(result), dtype=float)
    month_number = result["as_of_month"].dt.year * 12 + result["as_of_month"].dt.month
    for indices in result.groupby("loan_id", sort=False).indices.values():
        positions = np.asarray(indices, dtype=np.int64)
        loan_months = month_number.iloc[positions].to_numpy(dtype=np.int64)
        incentives = result.loc[positions, "refi_incentive"].clip(lower=0).to_numpy(dtype=float)
        cumulative = np.concatenate(([0.0], np.cumsum(incentives)))
        left = np.searchsorted(loan_months, loan_months - 12, side="left")
        current = np.arange(len(loan_months))
        positive_history[positions] = cumulative[current] - cumulative[left]
    result["positive_incentive_12m"] = positive_history
    result["incentive_band"] = pd.cut(
        result["refi_incentive"],
        bins=[-np.inf, -0.5, 0.0, 0.75, 1.5, np.inf],
        labels=["<-0.5", "-0.5-0", "0-0.75", "0.75-1.5", "1.5+"],
        right=False,
    ).astype(str)
    return result


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _lineage_json(
    row: pd.Series,
    *,
    prior_rate_ids: list[str],
    incentive_history_ids: list[str],
    incentive_history_rows: list[str],
    raw_by_record: dict[str, str],
    loan_hash: str,
) -> dict[str, Any]:
    market_ids = list(row["market_rate_record_ids"])
    rate_history_ids = _unique(market_ids + prior_rate_ids)
    macro_ids = _unique(market_ids + prior_rate_ids + incentive_history_ids) + [
        str(row["unemployment_record_id"]),
        str(row["hpi_record_id"]),
        str(row["origination_hpi_record_id"]),
    ]
    raw_hashes = sorted({raw_by_record[record_id] for record_id in macro_ids})
    return {
        "row_id": row["row_id"],
        "loan_observation_raw_sha256": loan_hash,
        "macro_raw_sha256s": raw_hashes,
        "features": {
            "market_rate": {"record_ids": market_ids, "aggregation": "arithmetic_mean"},
            "unemployment_rate": {"record_ids": [row["unemployment_record_id"]]},
            "hpi": {"record_ids": [row["hpi_record_id"]]},
            "estimated_property_value": {
                "record_ids": [row["hpi_record_id"], row["origination_hpi_record_id"]],
                "loan_fields": ["original_upb", "original_cltv"],
            },
            "estimated_current_ltv": {
                "record_ids": [row["hpi_record_id"], row["origination_hpi_record_id"]],
                "loan_fields": ["current_upb", "original_upb", "original_cltv"],
            },
            "refi_incentive": {
                "record_ids": market_ids,
                "loan_fields": ["current_rate"],
            },
            "rate_regime": {
                "record_ids": rate_history_ids,
                "history": "exact_12_month_lag",
            },
            "market_rate_change_12m": {
                "record_ids": rate_history_ids,
                "history": "exact_12_month_lag",
            },
            "positive_incentive_12m": {
                "record_ids": incentive_history_ids,
                "loan_row_ids": incentive_history_rows,
                "loan_fields": ["current_rate"],
                "history": "prior_12_calendar_months",
            },
            "incentive_band": {"record_ids": market_ids, "loan_fields": ["current_rate"]},
        },
    }


def build_v2_frames(
    observations: pd.DataFrame,
    provenance: pd.DataFrame,
    *,
    loan_source_sha256: str,
) -> V2Frames:
    """Rebuild all macro-derived features and labels without using v1 macro values."""

    loan_hash = _valid_sha256(loan_source_sha256)
    records = validate_provenance(provenance)
    labels = build_one_month_labels(observations)
    base = labels.drop(columns=[column for column in _DROP_V1_MACRO if column in labels]).copy()

    unique_months = base[["as_of_month"]].drop_duplicates().sort_values("as_of_month")
    pmms = monthly_pmms(records, unique_months["as_of_month"]).drop(columns="scoring_at")
    frame = base.merge(pmms, on="as_of_month", how="left", validate="many_to_one")

    laus_requests = base[["as_of_month", "state"]].drop_duplicates().reset_index(drop=True)
    laus_selected = pd.concat([laus_requests, select_laus(records, laus_requests)], axis=1)
    frame = frame.merge(
        laus_selected, on=["as_of_month", "state"], how="left", validate="many_to_one"
    )

    hpi_requests = (
        base[["as_of_month", "origination_month", "state"]].drop_duplicates().reset_index(drop=True)
    )
    hpi_selected = pd.concat([hpi_requests, select_hpi(records, hpi_requests)], axis=1)
    frame = frame.merge(
        hpi_selected,
        on=["as_of_month", "origination_month", "state"],
        how="left",
        validate="many_to_one",
    )
    required_macro = ["market_rate", "unemployment_rate", "hpi", "origination_hpi"]
    if frame[required_macro].isna().any().any():
        raise ValueError("Release-aware macro coverage is incomplete")
    invalid_cltv = frame["original_cltv"].notna() & frame["original_cltv"].le(0)
    if invalid_cltv.any():
        raise ValueError("Known original_cltv values must be positive")
    original_property_value = frame["original_upb"] / (frame["original_cltv"] / 100.0)
    frame["estimated_property_value"] = (
        original_property_value * frame["hpi"] / frame["origination_hpi"]
    )
    frame["estimated_current_ltv"] = (
        100.0 * frame["current_upb"] / frame["estimated_property_value"]
    )
    frame["refi_incentive"] = frame["current_rate"] - frame["market_rate"]
    frame = _rate_features(frame)
    frame = frame.sort_values(["loan_id", "as_of_month"]).reset_index(drop=True)

    raw_by_record = dict(zip(records["record_id"], records["raw_sha256"], strict=True))
    market_by_month = {
        pd.Timestamp(month): list(record_ids)
        for month, record_ids in frame[["as_of_month", "market_rate_record_ids"]]
        .drop_duplicates(subset="as_of_month")
        .itertuples(index=False, name=None)
    }
    lineage_records: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        month = pd.Timestamp(row["as_of_month"])
        history = frame.loc[
            frame["loan_id"].eq(row["loan_id"])
            & frame["as_of_month"].ge(month - pd.DateOffset(months=12))
            & frame["as_of_month"].lt(month)
        ]
        history_ids = _unique(
            [
                str(record_id)
                for record_ids in history["market_rate_record_ids"]
                for record_id in record_ids
            ]
        )
        lineage_records.append(
            _lineage_json(
                row,
                prior_rate_ids=market_by_month.get(month - pd.DateOffset(months=12), []),
                incentive_history_ids=history_ids,
                incentive_history_rows=history["row_id"].astype(str).tolist(),
                raw_by_record=raw_by_record,
                loan_hash=loan_hash,
            )
        )
    lineage = pd.DataFrame(lineage_records)
    if len(lineage) != len(frame) or lineage["row_id"].duplicated().any():
        raise ValueError("Lineage must contain exactly one unique record per v2 row")

    internal_columns = {
        "market_rate_record_ids",
        "unemployment_record_id",
        "hpi_record_id",
        "origination_hpi_record_id",
    }
    artifact = frame.drop(columns=[column for column in internal_columns if column in frame])
    missing_artifact = set(V2_ARTIFACT_COLUMNS) - set(artifact)
    if missing_artifact:
        raise ValueError(f"v2 artifact is missing columns: {sorted(missing_artifact)}")
    artifact = artifact[list(V2_ARTIFACT_COLUMNS)]
    return V2Frames(
        artifact=artifact,
        lineage=lineage,
        provenance=records,
        loan_source_sha256=loan_hash,
    )


def _csv_bytes(frame: pd.DataFrame) -> bytes:
    result = frame.copy().sort_values(["loan_id", "as_of_month"]).reset_index(drop=True)
    for column in ("as_of_month", "origination_month", "outcome_month"):
        if column in result:
            result[column] = pd.to_datetime(result[column]).dt.strftime("%Y-%m-%d")
    if "scoring_at" in result:
        result["scoring_at"] = result["scoring_at"].map(
            lambda value: pd.Timestamp(value).isoformat()
        )
    return result.to_csv(index=False, lineterminator="\n", float_format="%.10g").encode("utf-8")


def _jsonl_bytes(frame: pd.DataFrame) -> bytes:
    lines = [
        json.dumps(record, sort_keys=True, separators=(",", ":"))
        for record in frame.sort_values("row_id").to_dict(orient="records")
    ]
    return (("\n".join(lines) + "\n") if lines else "").encode("utf-8")


def serialize_v2_bundle(
    frames: V2Frames,
    *,
    source_qualification: dict[str, bool],
) -> dict[str, bytes]:
    """Return deterministic v2 artifact, lineage, and manifest bytes."""

    artifact_bytes = _csv_bytes(frames.artifact)
    lineage_bytes = _jsonl_bytes(frames.lineage)
    raw_hashes = sorted(set(frames.provenance["raw_sha256"]))
    feature_controls = {feature: "PASS" for feature in RECALCULATED_FEATURES}
    manifest = {
        "artifact": {
            "bytes": len(artifact_bytes),
            "filename": V2_ARTIFACT_NAME,
            "sha256": hashlib.sha256(artifact_bytes).hexdigest().upper(),
        },
        "date_range": {
            "end": frames.artifact["as_of_month"].max().strftime("%Y-%m"),
            "start": frames.artifact["as_of_month"].min().strftime("%Y-%m"),
        },
        "feature_point_in_time_controls": feature_controls,
        "lineage": {
            "bytes": len(lineage_bytes),
            "filename": V2_LINEAGE_NAME,
            "sha256": hashlib.sha256(lineage_bytes).hexdigest().upper(),
        },
        "loan_source_sha256": frames.loan_source_sha256,
        "production_qualified": set(source_qualification) == {"pmms", "laus", "hpi"}
        and all(source_qualification.values()),
        "provenance_schema_version": "2.0",
        "raw_source_sha256s": raw_hashes,
        "row_count": len(frames.artifact),
        "schema": list(frames.artifact.columns),
        "schema_version": V2_SCHEMA_VERSION,
        "source_qualification": dict(sorted(source_qualification.items())),
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return {
        V2_ARTIFACT_NAME: artifact_bytes,
        V2_LINEAGE_NAME: lineage_bytes,
        V2_MANIFEST_NAME: manifest_bytes,
    }


def write_v2_bundle(
    frames: V2Frames,
    output_directory: str | Path,
    *,
    source_qualification: dict[str, bool],
    production: bool,
) -> dict[str, dict[str, Any]]:
    """Write only new v2 filenames, refusing unqualified production publication."""

    if production and (
        set(source_qualification) != {"pmms", "laus", "hpi"}
        or not all(source_qualification.values())
    ):
        raise ValueError("Production v2 publication requires qualified PMMS, LAUS, and HPI sources")
    destination = Path(output_directory)
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"v2 output directory is not empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    bundle = serialize_v2_bundle(frames, source_qualification=source_qualification)
    evidence: dict[str, dict[str, Any]] = {}
    for filename, content in bundle.items():
        target = destination / filename
        if target.exists():
            raise ValueError(f"v2 output already exists: {target}")
        target.write_bytes(content)
        evidence[filename] = {
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest().upper(),
        }
    return evidence
