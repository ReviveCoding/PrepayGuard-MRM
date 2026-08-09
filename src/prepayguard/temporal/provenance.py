"""Strict v2 provenance schema and official-source parsers."""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

PROVENANCE_SCHEMA_VERSION = "2.0"
SOURCE_PMMS = "freddie_pmms"
SOURCE_LAUS = "bls_laus"
SOURCE_HPI = "fhfa_hpi"
SOURCE_KINDS = {SOURCE_PMMS, SOURCE_LAUS, SOURCE_HPI}
AVAILABLE_AT_OFFICIAL_EXACT = "OFFICIAL_EXACT_TIME"
AVAILABLE_AT_CONSERVATIVE = "CONSERVATIVE_UPPER_BOUND"
PMMS_AVAILABILITY_BASES = {AVAILABLE_AT_OFFICIAL_EXACT, AVAILABLE_AT_CONSERVATIVE}

PROVENANCE_COLUMNS = (
    "source_kind",
    "reference_period",
    "observation_date",
    "geography",
    "value",
    "release_date",
    "available_at",
    "source_series",
    "vintage",
    "realtime_start",
    "realtime_end",
    "retrieval_timestamp",
    "raw_sha256",
)

_PERIOD = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2]|Q[1-4])$")
_SHA256 = re.compile(r"^[0-9A-Fa-f]{64}$")
_STATE = re.compile(r"^[A-Z]{2}$")
_PMMS_ENHANCED_EFFECTIVE = pd.Timestamp("2022-11-17")
_PMMS_ARCHIVE_ENTRY = re.compile(
    r"<strong[^>]*>\s*([A-Z][a-z]+ \d{2}, \d{4})\s*</strong>"
    r".*?<th>\s*Average Rates\s*</th>\s*<td[^>]*>\s*([0-9.]+)%\s*</td>",
    re.DOTALL,
)
_BLS_STATE_SERIES = {
    "New Jersey": ("NJ", "LASST340000000000003"),
    "New York": ("NY", "LASST360000000000003"),
}
_ALFRED_LAUS_SERIES = {"NJUR": "NJ", "NYUR": "NY"}
_FHFA_STATE_NAMES = {
    "AK": "Alaska",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "IA": "Iowa",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "KS": "Kansas",
    "KY": "Kentucky",
    "MA": "Massachusetts",
    "MD": "Maryland",
    "ME": "Maine",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MO": "Missouri",
    "MT": "Montana",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "NE": "Nebraska",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NY": "New York",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "TN": "Tennessee",
    "TX": "Texas",
    "VA": "Virginia",
    "WA": "Washington",
    "WI": "Wisconsin",
    "WV": "West Virginia",
    "WY": "Wyoming",
}


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest().upper()


def parse_pmms_archive_html(raw: bytes) -> pd.DataFrame:
    """Extract dated 30-year rates from one official Freddie annual archive page."""

    try:
        page = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("PMMS archive must be valid UTF-8 HTML") from exc
    rows = [
        {
            "publication_date": pd.Timestamp(date).strftime("%Y-%m-%d"),
            "pmms30": float(rate),
            "archive_raw_sha256": sha256_bytes(raw),
        }
        for date, rate in _PMMS_ARCHIVE_ENTRY.findall(page)
    ]
    if not rows:
        raise ValueError("PMMS archive contains no dated Average Rates entries")
    result = pd.DataFrame(rows)
    if result["publication_date"].duplicated().any():
        raise ValueError("PMMS archive contains duplicate publication dates")
    return result.sort_values("publication_date").reset_index(drop=True)


def build_pmms_publication_calendar(
    history_raw: bytes,
    archive_raw_by_year: Mapping[int, bytes],
) -> dict[str, tuple[str, str, str]]:
    """Validate history observations against dated archives and return safe availability bounds.

    Freddie documents exact Thursday publication times. For a holiday-shifted Wednesday archive
    entry, Freddie documents the publication date but not an exact time; midnight immediately after
    that date is used as a conservative eligibility bound, not represented as the publication time.
    """

    try:
        history = pd.read_csv(io.BytesIO(history_raw), dtype=str, keep_default_na=False)
    except (UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise ValueError("PMMS history must be valid UTF-8 CSV") from exc
    missing = {"date", "pmms30"} - set(history.columns)
    if missing:
        raise ValueError(f"PMMS history is missing columns: {sorted(missing)}")
    history = history.loc[history["pmms30"].str.strip().ne("")].copy()
    history["publication_date"] = pd.to_datetime(
        history["date"], format="mixed", errors="coerce"
    ).dt.strftime("%Y-%m-%d")
    history["pmms30"] = pd.to_numeric(history["pmms30"], errors="coerce")
    if history[["publication_date", "pmms30"]].isna().any().any():
        raise ValueError("PMMS history contains invalid dates or rates")

    aligned: list[pd.DataFrame] = []
    for year, archive_raw in sorted(archive_raw_by_year.items()):
        annual_history = history.loc[
            history["publication_date"].str[:4].astype(int).eq(year),
            ["publication_date", "pmms30"],
        ].sort_values("publication_date")
        annual_archive = parse_pmms_archive_html(archive_raw).sort_values("publication_date")
        if len(annual_history) != len(annual_archive):
            raise ValueError(
                f"PMMS {year} history/archive observation counts differ: "
                f"{len(annual_history)} != {len(annual_archive)}"
            )
        annual = pd.DataFrame(
            {
                "observation_date": annual_history["publication_date"].to_numpy(),
                "publication_date": annual_archive["publication_date"].to_numpy(),
                "pmms30_history": annual_history["pmms30"].to_numpy(),
                "pmms30_archive": annual_archive["pmms30"].to_numpy(),
            }
        )
        aligned.append(annual)
    checked = pd.concat(aligned, ignore_index=True)
    disagreement = checked.loc[
        ~np.isclose(checked["pmms30_history"], checked["pmms30_archive"], rtol=0, atol=1e-12),
        "observation_date",
    ].tolist()
    if disagreement:
        raise ValueError(f"PMMS history and archive rates disagree: {disagreement[:5]}")

    calendar: dict[str, tuple[str, str, str]] = {}
    for row in checked.itertuples(index=False):
        publication_date = str(row.publication_date)
        observation_date = str(row.observation_date)
        date = pd.Timestamp(publication_date)
        if date.dayofweek == 3:  # Thursday
            hour = 12 if date >= _PMMS_ENHANCED_EFFECTIVE else 10
            available = date.tz_localize("America/New_York") + pd.Timedelta(hours=hour)
            basis = AVAILABLE_AT_OFFICIAL_EXACT
        elif date.dayofweek == 2:  # documented holiday-shifted Wednesday
            available = (date + pd.Timedelta(days=1)).tz_localize("America/New_York")
            basis = AVAILABLE_AT_CONSERVATIVE
        else:
            raise ValueError(f"Unexpected PMMS archive publication weekday: {publication_date}")
        calendar[observation_date] = (publication_date, available.isoformat(), basis)
    return calendar


def assign_realtime_intervals(frame: pd.DataFrame) -> pd.DataFrame:
    """Build non-overlapping vintage intervals for successive official releases."""

    required = {"source_series", "geography", "reference_period", "release_date"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Vintage records are missing columns: {sorted(missing)}")
    result = frame.copy()
    result["release_date"] = pd.to_datetime(result["release_date"], errors="raise")
    keys = ["source_series", "geography", "reference_period"]
    result = result.sort_values(keys + ["release_date"]).reset_index(drop=True)
    if result.duplicated(keys + ["release_date"]).any():
        raise ValueError("A reference period cannot have two values in the same official release")
    next_release = result.groupby(keys, sort=False)["release_date"].shift(-1)
    result["realtime_start"] = result["release_date"].dt.strftime("%Y-%m-%d")
    result["realtime_end"] = (next_release - pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    result["realtime_end"] = result["realtime_end"].fillna("")
    result["release_date"] = result["release_date"].dt.strftime("%Y-%m-%d")
    return result


def parse_bls_laus_release_text(
    raw: bytes,
    *,
    reference_periods: list[str],
    release_date: str,
    available_at: str,
    retrieval_timestamp: str,
) -> pd.DataFrame:
    """Parse NJ/NY state rates from an official LAUS release HTML or text table.

    ``reference_periods`` must be transcribed from that release's Table 1 header in display order.
    Each period has labor force, employment, unemployment and unemployment-rate columns.
    """

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("LAUS release must be valid UTF-8") from exc
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"[\t\r ]+", " ", text)
    if "SEASONALLY ADJUSTED" not in text.upper():
        raise ValueError("LAUS release must identify Table 1 as seasonally adjusted")
    if not reference_periods or any(
        not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", p) for p in reference_periods
    ):
        raise ValueError("LAUS reference_periods must be non-empty YYYY-MM values")

    rows: list[dict[str, Any]] = []
    for state_name, (state, series_id) in _BLS_STATE_SERIES.items():
        match = re.search(rf"(?m)^\s*{re.escape(state_name)}\s+([^\n]+)$", text)
        if match is None:
            raise ValueError(f"LAUS release is missing {state_name}")
        numbers = re.findall(r"-?\d+(?:,\d{3})*(?:\.\d+)?", match.group(1))
        expected = len(reference_periods) * 4
        if len(numbers) != expected:
            raise ValueError(
                f"LAUS {state_name} row has {len(numbers)} numeric fields; expected {expected}"
            )
        for offset, reference_period in enumerate(reference_periods):
            rate = numbers[offset * 4 + 3].replace(",", "")
            rows.append(
                {
                    "source_kind": SOURCE_LAUS,
                    "reference_period": reference_period,
                    "observation_date": "",
                    "geography": state,
                    "value": rate,
                    "release_date": release_date,
                    "available_at": available_at,
                    "source_series": series_id,
                    "vintage": f"official_release_{release_date}",
                    "realtime_start": release_date,
                    "realtime_end": "",
                    "retrieval_timestamp": retrieval_timestamp,
                    "raw_sha256": sha256_bytes(raw),
                }
            )
    return validate_provenance(pd.DataFrame(rows))


def parse_alfred_laus_vintages(
    raw: bytes,
    *,
    source_series: str,
    retrieval_timestamp: str,
    geography: str | None = None,
) -> pd.DataFrame:
    """Parse ALFRED real-time LAUS intervals without promoting retrieval time to availability.

    ALFRED identifies availability by calendar date rather than an intraday timestamp. To remain
    fail-closed, each interval becomes eligible at the following midnight in New York. This is a
    conservative upper bound and is not a claim about the BLS publication time.
    """

    state = (
        _ALFRED_LAUS_SERIES.get(source_series) if geography is None else geography.strip().upper()
    )
    if state is None or not _STATE.fullmatch(state) or source_series != f"{state}UR":
        raise ValueError("ALFRED LAUS requires a two-letter state and its exact <STATE>UR series")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("ALFRED LAUS response must be valid JSON") from exc
    if payload.get("output_type") != 1:
        raise ValueError("ALFRED LAUS response must use output_type=1 real-time intervals")
    observations = payload.get("observations")
    if not isinstance(observations, list) or not observations:
        raise ValueError("ALFRED LAUS response has no observations")
    if payload.get("count") != len(observations):
        raise ValueError("ALFRED LAUS response count does not match its observations")

    rows: list[dict[str, Any]] = []
    for observation in observations:
        date = _date(observation.get("date"), "ALFRED observation date")
        realtime_start = _date(observation.get("realtime_start"), "ALFRED realtime_start")
        realtime_end = _date(observation.get("realtime_end"), "ALFRED realtime_end")
        if realtime_end < realtime_start:
            raise ValueError("ALFRED realtime_end precedes realtime_start")
        value = observation.get("value")
        if value in (None, ".", ""):
            raise ValueError("ALFRED LAUS response contains a missing value")
        release = pd.Timestamp(realtime_start)
        available = (release + pd.Timedelta(days=1)).tz_localize("America/New_York")
        rows.append(
            {
                "source_kind": SOURCE_LAUS,
                "reference_period": date[:7],
                "observation_date": "",
                "geography": state,
                "value": value,
                "release_date": realtime_start,
                "available_at": available.isoformat(),
                "source_series": source_series,
                "vintage": f"alfred_realtime_{realtime_start}",
                "realtime_start": realtime_start,
                "realtime_end": realtime_end,
                "retrieval_timestamp": retrieval_timestamp,
                "raw_sha256": sha256_bytes(raw),
                "available_at_basis": AVAILABLE_AT_CONSERVATIVE,
            }
        )
    result = validate_provenance(pd.DataFrame(rows))
    keys = ["source_series", "geography", "reference_period", "realtime_start"]
    if result.duplicated(keys).any():
        raise ValueError("ALFRED LAUS response contains duplicate real-time intervals")
    return result.sort_values(keys).reset_index(drop=True)


def _aware_utc(value: Any, field: str) -> pd.Timestamp:
    try:
        parsed = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must contain valid timestamps") from exc
    if pd.isna(parsed) or parsed.tzinfo is None:
        raise ValueError(f"{field} must contain timezone-aware timestamps")
    return parsed.tz_convert("UTC")


def _date(value: Any, field: str, *, optional: bool = False) -> str:
    if optional and (value is None or str(value).strip() == ""):
        return ""
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError(f"{field} must use YYYY-MM-DD")
    try:
        parsed = pd.Timestamp(text)
    except ValueError as exc:
        raise ValueError(f"{field} must contain valid dates") from exc
    if parsed.strftime("%Y-%m-%d") != text:
        raise ValueError(f"{field} must contain valid dates")
    return text


def _record_id(row: pd.Series) -> str:
    fields = {
        column: (
            row[column].isoformat()
            if isinstance(row[column], pd.Timestamp)
            else float(row[column])
            if column == "value"
            else str(row[column])
        )
        for column in PROVENANCE_COLUMNS
    }
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if "available_at_basis" in row:
        encoded += str(row["available_at_basis"]).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


def validate_provenance(frame: pd.DataFrame) -> pd.DataFrame:
    """Return canonical provenance records or fail closed.

    Availability and retrieval timestamps must be explicit and timezone-aware. Reference periods
    are never converted into availability timestamps.
    """

    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("Provenance records must be a non-empty DataFrame")
    missing = set(PROVENANCE_COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"Provenance records are missing columns: {sorted(missing)}")
    result = frame.copy()
    for column in (
        "source_kind",
        "reference_period",
        "geography",
        "source_series",
        "vintage",
        "realtime_start",
        "realtime_end",
        "raw_sha256",
    ):
        result[column] = result[column].fillna("").astype(str).str.strip()
    unknown = sorted(set(result["source_kind"]) - SOURCE_KINDS)
    if unknown:
        raise ValueError(f"Unknown provenance source_kind values: {unknown}")
    invalid_periods = sorted(
        {value for value in result["reference_period"] if not _PERIOD.fullmatch(value)}
    )
    if invalid_periods:
        raise ValueError(f"Invalid reference_period values: {invalid_periods}")
    if result["geography"].eq("").any() or result["source_series"].eq("").any():
        raise ValueError("geography and source_series must be non-empty")
    result["value"] = pd.to_numeric(result["value"], errors="coerce")
    if result["value"].isna().any() or not np.isfinite(result["value"]).all():
        raise ValueError("Provenance values must be finite numbers")
    result["observation_date"] = [
        _date(value, "observation_date", optional=True) for value in result["observation_date"]
    ]
    result["release_date"] = [_date(value, "release_date") for value in result["release_date"]]
    result["available_at"] = [_aware_utc(value, "available_at") for value in result["available_at"]]
    result["retrieval_timestamp"] = [
        _aware_utc(value, "retrieval_timestamp") for value in result["retrieval_timestamp"]
    ]
    release_dates = pd.to_datetime(result["release_date"])
    availability_dates = (
        pd.DatetimeIndex(result["available_at"])
        .tz_convert("America/New_York")
        .tz_localize(None)
        .normalize()
    )
    if (availability_dates < release_dates).any():
        raise ValueError("available_at cannot precede release_date")
    if (
        pd.DatetimeIndex(result["retrieval_timestamp"]) < pd.DatetimeIndex(result["available_at"])
    ).any():
        raise ValueError("retrieval_timestamp cannot precede available_at")
    missing_vintage = result["vintage"].eq("") & result["realtime_start"].eq("")
    if missing_vintage.any():
        raise ValueError("Each provenance row requires vintage or realtime_start")
    for column in ("realtime_start", "realtime_end"):
        result[column] = [_date(value, column, optional=True) for value in result[column]]
    invalid_hashes = sorted(
        {value for value in result["raw_sha256"] if not _SHA256.fullmatch(value)}
    )
    if invalid_hashes:
        raise ValueError("raw_sha256 must contain exactly 64 hexadecimal characters")
    result["raw_sha256"] = result["raw_sha256"].str.upper()
    if "available_at_basis" in result:
        result["available_at_basis"] = (
            result["available_at_basis"].fillna("").astype(str).str.strip()
        )
    else:
        result["available_at_basis"] = ""
    pmms_basis = result.loc[result["source_kind"].eq(SOURCE_PMMS), "available_at_basis"]
    if not pmms_basis.map(PMMS_AVAILABILITY_BASES.__contains__).all():
        raise ValueError(
            "PMMS provenance requires available_at_basis of OFFICIAL_EXACT_TIME or "
            "CONSERVATIVE_UPPER_BOUND"
        )
    if "record_id" not in result:
        result["record_id"] = result.apply(_record_id, axis=1)
    else:
        result["record_id"] = result["record_id"].astype(str).str.strip()
        if result["record_id"].eq("").any():
            raise ValueError("record_id must be non-empty")
    if result["record_id"].duplicated().any():
        raise ValueError("record_id values must be unique")
    return result.reset_index(drop=True)


def _parse_official_csv(
    raw: bytes,
    *,
    source_kind: str,
    columns: Mapping[str, str],
    retrieval_timestamp: str,
    source_series: str,
    vintage: str = "",
    realtime_start: str = "",
    realtime_end: str = "",
    available_at_basis: str = "",
) -> pd.DataFrame:
    required_inputs = {
        "reference_period",
        "observation_date",
        "geography",
        "value",
        "release_date",
        "available_at",
    }
    if set(columns) != required_inputs:
        raise ValueError(f"Parser column map must contain exactly {sorted(required_inputs)}")
    try:
        source = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    except (UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise ValueError("Official source must be valid UTF-8 CSV") from exc
    missing = set(columns.values()) - set(source.columns)
    if missing:
        raise ValueError(f"Official source is missing configured columns: {sorted(missing)}")
    result = pd.DataFrame({canonical: source[name] for canonical, name in columns.items()})
    result["source_kind"] = source_kind
    result["source_series"] = source_series
    result["vintage"] = vintage
    result["realtime_start"] = realtime_start
    result["realtime_end"] = realtime_end
    result["retrieval_timestamp"] = retrieval_timestamp
    result["raw_sha256"] = sha256_bytes(raw)
    result["available_at_basis"] = available_at_basis
    return validate_provenance(result)


def parse_pmms_csv(
    raw: bytes,
    *,
    columns: Mapping[str, str],
    retrieval_timestamp: str,
    source_series: str = "PMMS_30YR_FRM",
    vintage: str = "official_publication",
    available_at_basis: str,
) -> pd.DataFrame:
    result = _parse_official_csv(
        raw,
        source_kind=SOURCE_PMMS,
        columns=columns,
        retrieval_timestamp=retrieval_timestamp,
        source_series=source_series,
        vintage=vintage,
        available_at_basis=available_at_basis,
    )
    if result["observation_date"].eq("").any():
        raise ValueError("PMMS observations require observation_date")
    if not result["geography"].eq("US").all():
        raise ValueError("PMMS geography must be US")
    return result


def parse_laus_csv(
    raw: bytes,
    *,
    columns: Mapping[str, str],
    retrieval_timestamp: str,
    source_series: str,
    vintage: str = "",
    realtime_start: str = "",
    realtime_end: str = "",
    seasonally_adjusted: bool,
) -> pd.DataFrame:
    if not seasonally_adjusted:
        raise ValueError("v2 requires seasonally adjusted state LAUS unemployment rates")
    result = _parse_official_csv(
        raw,
        source_kind=SOURCE_LAUS,
        columns=columns,
        retrieval_timestamp=retrieval_timestamp,
        source_series=source_series,
        vintage=vintage,
        realtime_start=realtime_start,
        realtime_end=realtime_end,
    )
    if not result["geography"].map(lambda value: bool(_STATE.fullmatch(value))).all():
        raise ValueError("LAUS geography must contain two-letter state codes")
    if result["reference_period"].str.contains("Q").any():
        raise ValueError("LAUS reference_period must be monthly")
    return result


def parse_fhfa_hpi_csv(
    raw: bytes,
    *,
    columns: Mapping[str, str],
    retrieval_timestamp: str,
    source_series: str,
    vintage: str = "",
    realtime_start: str = "",
    realtime_end: str = "",
    methodology: str,
) -> pd.DataFrame:
    if methodology != "purchase_only_state_quarterly":
        raise ValueError("v2 HPI requires state-level quarterly FHFA purchase-only methodology")
    result = _parse_official_csv(
        raw,
        source_kind=SOURCE_HPI,
        columns=columns,
        retrieval_timestamp=retrieval_timestamp,
        source_series=source_series,
        vintage=vintage,
        realtime_start=realtime_start,
        realtime_end=realtime_end,
    )
    if not result["geography"].map(lambda value: bool(_STATE.fullmatch(value))).all():
        raise ValueError("FHFA HPI geography must contain two-letter state codes")
    if not result["reference_period"].str.contains("Q").all():
        raise ValueError("FHFA HPI reference_period must be quarterly")
    return result


def parse_pmms_history(
    raw: bytes,
    *,
    publication_calendar: Mapping[str, str | tuple[str, str, str]],
    retrieval_timestamp: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Parse Freddie's PMMS history only with an explicit publication calendar.

    The official history file calls its date the week rates were collected. This adapter therefore
    refuses to infer publication or availability from that date; callers must provide independent,
    official publication timestamps for every retained observation.
    """

    try:
        source = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    except (UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise ValueError("PMMS history must be valid UTF-8 CSV") from exc
    missing = {"date", "pmms30"} - set(source.columns)
    if missing:
        raise ValueError(f"PMMS history is missing columns: {sorted(missing)}")
    source = source.loc[source["pmms30"].str.strip().ne("")].copy()
    observed = pd.to_datetime(source["date"], format="mixed", errors="coerce")
    if observed.isna().any():
        raise ValueError("PMMS history contains invalid observation dates")
    if start_date is not None:
        source = source.loc[observed.ge(pd.Timestamp(start_date))].copy()
        observed = observed.loc[source.index]
    if end_date is not None:
        source = source.loc[observed.le(pd.Timestamp(end_date))].copy()
        observed = observed.loc[source.index]
    observed_text = observed.dt.strftime("%Y-%m-%d")
    unavailable = sorted(set(observed_text) - set(publication_calendar))
    if unavailable:
        raise ValueError(
            "Explicit official publication timestamps are required for every PMMS observation; "
            f"missing {unavailable[:5]}"
        )
    evidence = observed_text.map(publication_calendar)
    release_dates = evidence.map(lambda value: value[0] if isinstance(value, tuple) else "")
    available = evidence.map(lambda value: value[1] if isinstance(value, tuple) else value)
    bases = evidence.map(
        lambda value: value[2] if isinstance(value, tuple) else AVAILABLE_AT_OFFICIAL_EXACT
    )
    availability = [_aware_utc(value, "available_at") for value in available]
    fallback_releases = [
        value.tz_convert("America/New_York").strftime("%Y-%m-%d") for value in availability
    ]
    releases = [
        release or fallback
        for release, fallback in zip(release_dates, fallback_releases, strict=True)
    ]
    frame = pd.DataFrame(
        {
            "source_kind": SOURCE_PMMS,
            "reference_period": observed.dt.strftime("%Y-%m"),
            "observation_date": observed_text,
            "geography": "US",
            "value": source["pmms30"],
            "release_date": releases,
            "available_at": availability,
            "source_series": "PMMS_30YR_FRM",
            "vintage": "official_publication",
            "realtime_start": "",
            "realtime_end": "",
            "retrieval_timestamp": retrieval_timestamp,
            "raw_sha256": sha256_bytes(raw),
            "available_at_basis": bases,
        }
    )
    return validate_provenance(frame)


def parse_bls_public_api(
    raw: bytes,
    *,
    state: str,
    release_date: str,
    available_at: str,
    retrieval_timestamp: str,
    vintage: str,
) -> pd.DataFrame:
    """Parse one state LAUS API response with explicit official release metadata.

    BLS public API responses contain observations but no historical release timestamps. Requiring
    release metadata prevents a current revised response from masquerading as first-release data.
    """

    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("BLS API response must be valid UTF-8 JSON") from exc
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS API request did not succeed: {payload.get('message', [])}")
    series = payload.get("Results", {}).get("series", [])
    if len(series) != 1:
        raise ValueError("BLS API response must contain exactly one series")
    series_id = str(series[0].get("seriesID", "")).strip()
    if not series_id or not _STATE.fullmatch(state):
        raise ValueError("BLS API parser requires one series and a two-letter state")
    rows: list[dict[str, Any]] = []
    for observation in series[0].get("data", []):
        period = str(observation.get("period", ""))
        if not re.fullmatch(r"M(?:0[1-9]|1[0-2])", period):
            continue
        rows.append(
            {
                "source_kind": SOURCE_LAUS,
                "reference_period": f"{observation['year']}-{period[1:]}",
                "observation_date": "",
                "geography": state,
                "value": observation["value"],
                "release_date": release_date,
                "available_at": available_at,
                "source_series": series_id,
                "vintage": vintage,
                "realtime_start": "",
                "realtime_end": "",
                "retrieval_timestamp": retrieval_timestamp,
                "raw_sha256": sha256_bytes(raw),
            }
        )
    if not rows:
        raise ValueError("BLS API response contains no monthly observations")
    return validate_provenance(pd.DataFrame(rows))


def parse_fhfa_purchase_only_state_snapshot(
    raw: bytes,
    *,
    release_date: str,
    available_at: str,
    retrieval_timestamp: str,
    vintage: str,
) -> pd.DataFrame:
    """Parse an official FHFA state purchase-only snapshot with explicit snapshot metadata."""

    try:
        source = pd.read_csv(io.BytesIO(raw), sep="\t", dtype=str, keep_default_na=False)
    except (UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise ValueError("FHFA purchase-only snapshot must be valid UTF-8 tabular data") from exc
    required = {"state", "yr", "qtr", "index_sa"}
    missing = required - set(source.columns)
    if missing:
        raise ValueError(f"FHFA purchase-only snapshot is missing columns: {sorted(missing)}")
    frame = pd.DataFrame(
        {
            "source_kind": SOURCE_HPI,
            "reference_period": source["yr"] + "-Q" + source["qtr"],
            "observation_date": "",
            "geography": source["state"],
            "value": source["index_sa"],
            "release_date": release_date,
            "available_at": available_at,
            "source_series": source["state"].map(lambda state: f"FHFA_PO_STATE_{state}_SA"),
            "vintage": vintage,
            "realtime_start": "",
            "realtime_end": "",
            "retrieval_timestamp": retrieval_timestamp,
            "raw_sha256": sha256_bytes(raw),
        }
    )
    return validate_provenance(frame)


def extract_fhfa_report_current_state_hpi(
    raw: bytes,
    *,
    expected_quarter: str,
    release_date: str,
    available_at: str,
    retrieval_timestamp: str,
    required_states: set[str] | None = None,
    available_at_basis: str = AVAILABLE_AT_CONSERVATIVE,
) -> pd.DataFrame:
    """Extract the visible current-quarter NJ/NY SA purchase-only index from an FHFA report.

    The state table reports cumulative appreciation since the 1991Q1 base of 100. This function
    converts that visible percentage to the corresponding current-quarter index and preserves its
    page. It deliberately does not represent the report as a historical seasonally adjusted panel.
    """

    if not re.fullmatch(r"20\d{2}Q[1-4]", expected_quarter):
        raise ValueError("expected_quarter must use YYYYQ#")
    try:
        import pdfplumber
    except ImportError as exc:  # pragma: no cover - guarded by the locked runtime dependency
        raise RuntimeError("FHFA PDF extraction requires pdfplumber") from exc

    states = set(_FHFA_STATE_NAMES) if required_states is None else set(required_states)
    unknown = states - set(_FHFA_STATE_NAMES)
    if unknown:
        raise ValueError(f"Unsupported FHFA state codes: {sorted(unknown)}")
    findings: dict[str, tuple[float, int]] = {}
    with pdfplumber.open(io.BytesIO(raw)) as report:
        for page_number, page in enumerate(report.pages, start=1):
            text = page.extract_text() or ""
            upper = text.upper()
            if (
                "PERCENT CHANGE IN HOUSE PRICES" not in upper
                or "SEASONALLY ADJUSTED" not in upper
                or "NOT SEASONALLY ADJUSTED" in upper
            ):
                continue
            for state in sorted(states - set(findings)):
                state_name = _FHFA_STATE_NAMES[state]
                match = re.search(
                    rf"(?m)^{re.escape(state_name)} \({state}\).*?(-?[0-9]+\.[0-9]+)%\s*$",
                    text,
                )
                if match:
                    if state in findings:
                        raise ValueError(f"FHFA report contains duplicate {state} state rows")
                    findings[state] = (100.0 + float(match.group(1)), page_number)
    if set(findings) != states:
        missing = sorted(states - set(findings))
        raise ValueError(f"FHFA report did not expose required state rows: {missing}")

    rows = []
    for state, (value, page_number) in sorted(findings.items()):
        rows.append(
            {
                "source_kind": SOURCE_HPI,
                "reference_period": expected_quarter.replace("Q", "-Q"),
                "observation_date": "",
                "geography": state,
                "value": value,
                "release_date": release_date,
                "available_at": available_at,
                "source_series": f"FHFA_PO_STATE_{state}_SA",
                "vintage": f"official_report_{expected_quarter}",
                "realtime_start": release_date,
                "realtime_end": "",
                "retrieval_timestamp": retrieval_timestamp,
                "raw_sha256": sha256_bytes(raw),
                "available_at_basis": available_at_basis,
                "evidence_page": page_number,
                "historical_sa_panel_available": False,
            }
        )
    return validate_provenance(pd.DataFrame(rows))
