"""Fail-closed adapter for user-downloaded Freddie Mac SFLLD files."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from prepayguard.config import _safe_load_unique
from prepayguard.data.schema import (
    EVENT_CENSOR,
    EVENT_CREDIT,
    EVENT_NONE,
    EVENT_PREPAY,
    validate_and_canonicalize_panel,
)

ORIGINATION_REQUIRED = {
    "loan_id",
    "origination_month",
    "original_upb",
    "original_rate",
    "original_term",
    "credit_score",
    "original_cltv",
    "original_dti",
    "loan_purpose",
    "state",
}
PERFORMANCE_REQUIRED = {
    "loan_id",
    "report_month",
    "current_upb",
    "current_rate",
    "loan_age",
    "remaining_term",
    "delinquency_status",
    "modification_flag",
    "zero_balance_code",
}


def _sha256(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a source file without loading it into memory."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_month(values: pd.Series, name: str) -> pd.Series:
    """Parse official YYYYMM fields and explicit date strings to month starts."""

    text = values.astype("string").str.strip()
    compact = text.str.fullmatch(r"\d{6}", na=False)
    parsed = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    if compact.any():
        parsed.loc[compact] = pd.to_datetime(text.loc[compact], format="%Y%m", errors="coerce")
    other = ~compact & text.notna() & text.ne("")
    if other.any():
        parsed.loc[other] = pd.to_datetime(text.loc[other], format="mixed", errors="coerce")
    if parsed.isna().any():
        raise ValueError(f"{name} contains missing or invalid month values")
    normalized = parsed.dt.to_period("M").dt.to_timestamp()
    if not parsed.eq(normalized).all():
        raise ValueError(f"{name} must contain month-level dates")
    return normalized


def _load_mapping(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        mapping = _safe_load_unique(handle)
    if not isinstance(mapping, dict):
        raise ValueError("Freddie mapping must be a YAML mapping")
    expected_sections = {
        "delimiter",
        "has_header",
        "origination_columns",
        "performance_columns",
        "event_codes",
    }
    if set(mapping) != expected_sections:
        raise ValueError(
            "Freddie mapping sections are incomplete or unexpected; "
            f"missing={sorted(expected_sections - set(mapping))}, "
            f"extra={sorted(set(mapping) - expected_sections)}"
        )
    for section, required in [
        ("origination_columns", ORIGINATION_REQUIRED),
        ("performance_columns", PERFORMANCE_REQUIRED),
    ]:
        values = mapping.get(section)
        if not isinstance(values, dict) or set(values) != required:
            present = set(values) if isinstance(values, dict) else set()
            raise ValueError(
                f"{section} must map exactly the canonical fields; "
                f"missing={sorted(required - present)}, extra={sorted(present - required)}"
            )
        if any(not isinstance(value, str) or not value.strip() for value in values.values()):
            raise ValueError(f"{section} source column names must be non-empty strings")
        if len(set(values.values())) != len(values):
            raise ValueError(f"{section} cannot map multiple fields to the same source column")
    event_codes = mapping.get("event_codes")
    expected_event_categories = {"prepay", "credit", "censor"}
    if not isinstance(event_codes, dict) or set(event_codes) != expected_event_categories:
        present = set(event_codes) if isinstance(event_codes, dict) else set()
        raise ValueError(
            "event_codes must contain exactly prepay, credit, and censor; "
            f"missing={sorted(expected_event_categories - present)}, "
            f"extra={sorted(present - expected_event_categories)}"
        )
    normalized_codes: dict[str, list[str]] = {}
    for category in ("prepay", "credit", "censor"):
        codes = event_codes.get(category)
        if not isinstance(codes, list) or not codes:
            raise ValueError(f"event_codes.{category} must be a non-empty list")
        normalized: list[str] = []
        for code in codes:
            if isinstance(code, bool) or not isinstance(code, str | int):
                raise ValueError(f"event_codes.{category} values must be strings or integers")
            text = str(code).strip()
            if not text or not text.isascii() or not text.isdigit() or len(text) > 2:
                raise ValueError(
                    f"event_codes.{category} values must be one- or two-digit numeric codes"
                )
            normalized.append(text.zfill(2))
        if len(set(normalized)) != len(normalized):
            raise ValueError(f"event_codes.{category} contains duplicate normalized codes")
        normalized_codes[category] = normalized
    all_codes = [code for category in normalized_codes.values() for code in category]
    duplicates = sorted({code for code in all_codes if all_codes.count(code) > 1})
    if duplicates:
        raise ValueError(f"Event-code lists overlap: {duplicates}")
    mapping["event_codes"] = normalized_codes
    return mapping


def _read_source(path: str | Path, mapping: dict[str, Any]) -> pd.DataFrame:
    if mapping.get("has_header", True) is not True:
        raise ValueError(
            "Headerless files are not accepted directly. Apply the official Release 47 headers "
            "first so schema drift remains observable."
        )
    delimiter = mapping.get("delimiter", "|")
    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in {"\r", "\n", "\0"}:
        raise ValueError("delimiter must be exactly one non-control character")
    return pd.read_csv(path, sep=delimiter, dtype=str, low_memory=False)


def inspect_freddie_inputs(
    origination_path: str | Path,
    performance_path: str | Path,
    mapping_path: str | Path,
) -> dict[str, Any]:
    """Validate configured headers and fingerprint raw inputs before ingestion."""

    mapping = _load_mapping(mapping_path)
    paths = {
        "origination": Path(origination_path),
        "performance": Path(performance_path),
        "mapping": Path(mapping_path),
    }
    resolved = {name: path.resolve(strict=True) for name, path in paths.items()}
    if resolved["origination"] == resolved["performance"]:
        raise ValueError("Origination and performance inputs must be different files")

    delimiter = mapping["delimiter"]
    headers: dict[str, list[str]] = {}
    for name in ("origination", "performance"):
        if resolved[name].stat().st_size == 0:
            raise ValueError(f"{name} file is empty")
        columns = pd.read_csv(
            resolved[name], sep=delimiter, dtype=str, nrows=0, low_memory=False
        ).columns.tolist()
        if len(columns) != len(set(columns)):
            raise ValueError(f"{name} file contains duplicate header names")
        configured = set(mapping[f"{name}_columns"].values())
        missing = configured - set(columns)
        if missing:
            raise ValueError(
                f"{name} file does not contain configured source columns: {sorted(missing)}"
            )
        headers[name] = columns

    files = {
        name: {
            "path": str(path),
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
        for name, path in resolved.items()
    }
    return {
        "status": "PASS",
        "files": files,
        "headers": headers,
        "event_codes": mapping["event_codes"],
    }


def _rename_exact(
    frame: pd.DataFrame, canonical_to_source: dict[str, str], name: str
) -> pd.DataFrame:
    missing = set(canonical_to_source.values()) - set(frame.columns)
    if missing:
        raise ValueError(
            f"{name} file does not contain configured source columns: {sorted(missing)}"
        )
    inverse = {source: canonical for canonical, source in canonical_to_source.items()}
    result = frame[list(inverse)].rename(columns=inverse).copy()
    return result


def prepare_freddie_panel(
    origination_path: str | Path,
    performance_path: str | Path,
    mapping_path: str | Path,
    macro_path: str | Path | None = None,
) -> pd.DataFrame:
    mapping = _load_mapping(mapping_path)
    origination = _rename_exact(
        _read_source(origination_path, mapping), mapping["origination_columns"], "origination"
    )
    performance = _rename_exact(
        _read_source(performance_path, mapping), mapping["performance_columns"], "performance"
    )
    if origination["loan_id"].duplicated().any():
        raise ValueError("Origination file must have one row per loan_id")
    if performance[["loan_id", "report_month"]].duplicated().any():
        raise ValueError("Performance file contains duplicate loan-month rows")

    frame = performance.merge(origination, on="loan_id", how="left", validate="many_to_one")
    if frame["origination_month"].isna().any():
        raise ValueError("Performance loans without origination records were detected")
    frame["report_month"] = _parse_month(frame["report_month"], "report_month")
    first_payment_month = _parse_month(frame["origination_month"], "first_payment_month")
    frame["origination_month"] = first_payment_month - pd.offsets.MonthBegin(1)

    numeric_columns = [
        "current_upb",
        "current_rate",
        "loan_age",
        "remaining_term",
        "original_upb",
        "original_rate",
        "original_term",
        "credit_score",
        "original_cltv",
        "original_dti",
    ]
    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    official_missing_values = {
        "credit_score": 9999.0,
        "original_cltv": 999.0,
        "original_dti": 999.0,
    }
    for column, sentinel in official_missing_values.items():
        frame.loc[frame[column].eq(sentinel), column] = np.nan
    if frame[["current_upb", "original_upb", "loan_age", "remaining_term"]].isna().any().any():
        raise ValueError("Required non-null numeric fields failed coercion")
    if (frame["original_upb"] <= 0).any():
        raise ValueError("original_upb must be positive")
    known_dti = frame["original_dti"].dropna()
    if not known_dti.gt(0).all() or not known_dti.le(65).all():
        raise ValueError("Known original_dti values must be in (0, 65]")

    raw_codes = frame["zero_balance_code"].fillna("").astype(str).str.strip()
    codes = raw_codes.where(raw_codes.eq(""), raw_codes.str.zfill(2))
    prepay_codes = set(mapping["event_codes"]["prepay"])
    credit_codes = set(mapping["event_codes"]["credit"])
    censor_codes = set(mapping["event_codes"]["censor"])
    configured = prepay_codes | credit_codes | censor_codes
    unknown = sorted(set(codes[codes.ne("")]) - configured)
    if unknown:
        raise ValueError(
            "Unknown non-empty zero-balance codes detected. Classify them explicitly before use: "
            f"{unknown}"
        )
    frame["event_type"] = np.select(
        [codes.isin(prepay_codes), codes.isin(credit_codes), codes.isin(censor_codes)],
        [EVENT_PREPAY, EVENT_CREDIT, EVENT_CENSOR],
        default=EVENT_NONE,
    )
    modification = frame["modification_flag"].fillna("").astype(str).str.strip().str.upper()
    valid_modification = {"", "N", "0", "FALSE", "Y", "P", "1", "TRUE"}
    unknown_modification = sorted(set(modification) - valid_modification)
    if unknown_modification:
        raise ValueError(f"Unknown modification flag values: {unknown_modification}")
    reported_loan_age = frame["loan_age"].copy()
    derived_loan_age = (
        (frame["report_month"].dt.year - frame["origination_month"].dt.year) * 12
        + frame["report_month"].dt.month
        - frame["origination_month"].dt.month
    )
    unmodified = modification.isin({"", "N", "0", "FALSE"})
    if not reported_loan_age.loc[unmodified].eq(derived_loan_age.loc[unmodified]).all():
        raise ValueError(
            "Reported loan_age is inconsistent with First Payment Date before modification"
        )
    frame["loan_age"] = derived_loan_age
    frame["modification_flag"] = modification.isin({"Y", "P", "1", "TRUE"}).astype(int)
    frame["delinquency_status"] = frame["delinquency_status"].fillna("unknown").astype(str)

    if macro_path is None:
        raise ValueError(
            "A point-in-time macro file is required. It must contain report_month, market_rate, "
            "unemployment_rate, and hpi."
        )
    macro = pd.read_csv(macro_path)
    macro_required = ["report_month", "market_rate", "unemployment_rate", "hpi"]
    missing_macro = set(macro_required) - set(macro)
    if missing_macro:
        raise ValueError(f"Macro file is missing columns: {sorted(missing_macro)}")
    macro["report_month"] = _parse_month(macro["report_month"], "Macro report_month")
    rate_by_month = (
        macro[["report_month", "market_rate"]]
        .drop_duplicates()
        .sort_values("report_month")
        .reset_index(drop=True)
    )
    if rate_by_month["report_month"].duplicated().any():
        raise ValueError("market_rate must have one value per report_month")
    rate_by_month["rate_regime"] = _rate_regime(
        rate_by_month["report_month"],
        pd.to_numeric(rate_by_month["market_rate"], errors="raise"),
    )
    macro = macro.merge(
        rate_by_month[["report_month", "rate_regime"]], on="report_month", how="left"
    )
    join_columns = ["report_month"]
    if "state" in macro.columns:
        macro["state"] = macro["state"].astype(str)
        join_columns.append("state")
    if macro[join_columns].duplicated().any():
        raise ValueError(f"Macro keys must be unique: {join_columns}")
    macro_keep = join_columns + ["market_rate", "unemployment_rate", "hpi", "rate_regime"]
    frame = frame.merge(macro[macro_keep], on=join_columns, how="left", validate="many_to_one")
    if frame[["market_rate", "unemployment_rate", "hpi"]].isna().any().any():
        raise ValueError("Macro coverage is incomplete for one or more loan months")
    frame["market_rate"] = pd.to_numeric(frame["market_rate"], errors="raise")
    frame["unemployment_rate"] = pd.to_numeric(frame["unemployment_rate"], errors="raise")
    frame["hpi"] = pd.to_numeric(frame["hpi"], errors="raise")
    if not np.isfinite(frame[["market_rate", "unemployment_rate", "hpi"]]).all().all():
        raise ValueError("Macro values must be finite")
    if (frame["hpi"] <= 0).any():
        raise ValueError("HPI values must be positive")
    frame = frame.sort_values(["loan_id", "report_month"]).reset_index(drop=True)
    if "state" in join_columns:
        hpi_lookup = macro.set_index(["state", "report_month"])["hpi"]
        orig_keys = pd.MultiIndex.from_arrays([frame["state"], frame["origination_month"]])
        orig_hpi = pd.Series(hpi_lookup.reindex(orig_keys).to_numpy(), index=frame.index)
    else:
        hpi_lookup = macro.set_index("report_month")["hpi"]
        orig_hpi = frame["origination_month"].map(hpi_lookup)
    if orig_hpi.isna().any():
        raise ValueError("HPI does not cover one or more origination months")
    invalid_cltv = frame["original_cltv"].notna() & frame["original_cltv"].le(0)
    if invalid_cltv.any():
        raise ValueError("Known original_cltv values must be positive to estimate current LTV")
    original_property_value = frame["original_upb"] / (frame["original_cltv"] / 100.0)
    estimated_property_value = original_property_value * frame["hpi"] / orig_hpi
    frame["estimated_current_ltv"] = 100.0 * frame["current_upb"] / estimated_property_value
    frame["refi_incentive"] = frame["current_rate"] - frame["market_rate"]
    canonical, _ = validate_and_canonicalize_panel(frame.drop(columns=["zero_balance_code", "hpi"]))
    return canonical


def _rate_regime(months: pd.Series, rates: pd.Series) -> pd.Series:
    """Classify rates using an exact calendar-month lag, never a row-count lag."""

    normalized_months = pd.to_datetime(months).dt.to_period("M").dt.to_timestamp()
    numeric_rates = pd.to_numeric(rates, errors="raise").astype(float)
    if len(normalized_months) != len(numeric_rates):
        raise ValueError("Rate months and values must have equal lengths")
    lookup = dict(zip(normalized_months.tolist(), numeric_rates.tolist(), strict=True))
    change = pd.Series(
        [
            rate - lookup.get(month - pd.DateOffset(months=12), rate)
            for month, rate in zip(normalized_months, numeric_rates, strict=True)
        ],
        index=rates.index,
        dtype=float,
    )
    return pd.Series(
        np.select(
            [change <= -0.75, change >= 1.5, numeric_rates >= 6.0],
            ["falling_rate", "rate_shock", "higher_for_longer"],
            default="normal",
        ),
        index=rates.index,
    )
