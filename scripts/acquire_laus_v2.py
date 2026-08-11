"""Acquire the minimum official ALFRED state-LAUS corpus required by Option D."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from prepayguard.temporal.macro import select_laus  # noqa: E402
from prepayguard.temporal.provenance import (  # noqa: E402
    parse_alfred_laus_vintages,
    validate_provenance,
)

API = "https://api.stlouisfed.org/fred"
FRED_SCHEME = "https"
FRED_HOST = "api.stlouisfed.org"
FRED_PATH_PREFIX = "/fred/"
V1 = ROOT / "data/processed/freddie/prepayguard_one_month_ahead_modeling_v1.csv"
DERIVED = ROOT / "data/processed/macro/laus_point_in_time_v2.csv"
LEDGER = ROOT / "governance/laus_acquisition_v2.json"
STATE_NAMES = {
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


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest().upper()


def _validate_fred_url(url: str) -> str:
    """Return a FRED URL only when it stays inside the approved HTTPS boundary."""
    parsed = urllib.parse.urlsplit(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("FRED URL contains an invalid port") from exc

    if parsed.scheme != FRED_SCHEME:
        raise ValueError("FRED URL must use HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("FRED URL must not contain embedded credentials")
    if parsed.hostname != FRED_HOST:
        raise ValueError("FRED URL must use the official API host")
    if port not in (None, 443):
        raise ValueError("FRED URL must use the standard HTTPS port")
    if not parsed.path.startswith(FRED_PATH_PREFIX):
        raise ValueError("FRED URL must stay under the official API path")
    if parsed.fragment:
        raise ValueError("FRED URL must not contain a fragment")
    return url


def _request(
    endpoint: str, parameters: dict[str, Any], api_key: str
) -> tuple[bytes, dict[str, Any]]:
    public_parameters = dict(parameters)
    request_parameters = {**parameters, "file_type": "json", "api_key": api_key}
    url = _validate_fred_url(
        f"{API}/{endpoint}?{urllib.parse.urlencode(request_parameters)}"
    )
    last_error = ""
    for attempt in range(1, 4):
        retrieved_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        try:
            with urllib.request.urlopen(url, timeout=45) as response:  # nosec B310
                raw = response.read()
                status = int(response.status)
            if status != 200:
                raise RuntimeError(f"unexpected HTTP status {status}")
            return raw, {
                "attempt": attempt,
                "bytes": len(raw),
                "endpoint": endpoint,
                "request_parameters": {**public_parameters, "file_type": "json"},
                "response_sha256": _sha256(raw),
                "response_status": status,
                "retrieval_timestamp": retrieved_at,
                "url_redacted": (
                    f"{API}/{endpoint}?"
                    + urllib.parse.urlencode(
                        {**public_parameters, "file_type": "json", "api_key": "[REDACTED]"}
                    )
                ),
            }
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP_{exc.code}"
        except Exception as exc:  # exact URL and credential must never enter diagnostics
            last_error = type(exc).__name__
        if attempt < 3:
            time.sleep(float(attempt))
    safe_parameters = {key: value for key, value in public_parameters.items() if key != "api_key"}
    raise RuntimeError(
        f"official FRED request failed after three attempts: {endpoint}: "
        f"{safe_parameters}: {last_error}"
    )


def main() -> int:
    api_key = os.environ.get("FRED_API_KEY", "")
    print(f"FRED_API_KEY_Configured={str(bool(api_key)).lower()}")
    if not api_key:
        return 3
    if DERIVED.exists() or LEDGER.exists():
        raise FileExistsError("LAUS derived artifact or acquisition ledger already exists")

    v1 = pd.read_csv(V1, usecols=["state", "as_of_month"])
    states = sorted(v1["state"].astype(str).str.strip().unique())
    unknown = sorted(set(states) - set(STATE_NAMES))
    if len(v1) != 8822 or len(states) != 38 or unknown:
        raise ValueError(
            f"authoritative v1 geography differs: rows={len(v1)}, states={len(states)}, "
            f"unknown={unknown}"
        )

    ledger: list[dict[str, Any]] = []
    catalog_raw, catalog_request = _request(
        "release/series",
        {"release_id": 112, "limit": 1000, "offset": 0, "order_by": "series_id"},
        api_key,
    )
    ledger.append(catalog_request)
    catalog_payload = json.loads(catalog_raw)
    catalog_count = int(catalog_payload.get("count", 0))
    catalog_rows = list(catalog_payload.get("seriess", []))
    for offset in range(1000, catalog_count, 1000):
        page_raw, page_request = _request(
            "release/series",
            {
                "release_id": 112,
                "limit": 1000,
                "offset": offset,
                "order_by": "series_id",
            },
            api_key,
        )
        ledger.append(page_request)
        catalog_rows.extend(json.loads(page_raw).get("seriess", []))
    if len(catalog_rows) != catalog_count:
        raise ValueError(
            f"FRED release 112 pagination is incomplete: {len(catalog_rows)} != {catalog_count}"
        )
    catalog = {row["id"]: row for row in catalog_rows}

    source_raw, source_request = _request("release/sources", {"release_id": 112}, api_key)
    ledger.append(source_request)
    sources = json.loads(source_raw).get("sources", [])
    if not any(
        int(source.get("id", -1)) == 22 and source.get("name") == "U.S. Bureau of Labor Statistics"
        for source in sources
    ):
        raise ValueError("FRED release 112 is not attributed to BLS source 22")

    metadata: dict[str, dict[str, Any]] = {}
    for state in states:
        series_id = f"{state}UR"
        row = catalog.get(series_id)
        if row is None:
            raise ValueError(f"release 112 is missing required state series {series_id}")
        expected_title = f"Unemployment Rate in {STATE_NAMES[state]}"
        checks = {
            "title": row.get("title") == expected_title,
            "frequency": row.get("frequency") == "Monthly",
            "seasonal_adjustment": row.get("seasonal_adjustment") == "Seasonally Adjusted",
            "units": row.get("units") == "Percent",
            "observation_start": str(row.get("observation_start", "")) <= "2018-12-01",
            "observation_end": str(row.get("observation_end", "")) >= "2025-07-01",
        }
        if not all(checks.values()):
            raise ValueError(f"state LAUS metadata failed for {series_id}: {checks}")
        metadata[state] = {
            "series_id": series_id,
            "title": row["title"],
            "frequency": row["frequency"],
            "seasonal_adjustment": row["seasonal_adjustment"],
            "units": row["units"],
            "observation_start": row["observation_start"],
            "observation_end": row["observation_end"],
        }

    def acquire(state: str) -> tuple[str, bytes, dict[str, Any]]:
        series_id = f"{state}UR"
        raw, evidence = _request(
            "series/observations",
            {
                "series_id": series_id,
                "observation_start": "2018-12-01",
                "observation_end": "2025-07-01",
                "realtime_start": "2018-12-01",
                "realtime_end": "2026-08-08",
                "output_type": 1,
                "sort_order": "asc",
                "limit": 100000,
            },
            api_key,
        )
        return state, raw, evidence

    acquired: list[tuple[str, bytes, dict[str, Any]]] = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        for result in executor.map(acquire, states):
            acquired.append(result)

    provenance_parts: list[pd.DataFrame] = []
    state_evidence: dict[str, Any] = {}
    for state, raw, evidence in sorted(acquired):
        ledger.append(evidence)
        parsed = parse_alfred_laus_vintages(
            raw,
            source_series=f"{state}UR",
            geography=state,
            retrieval_timestamp=evidence["retrieval_timestamp"],
        )
        references = set(parsed["reference_period"])
        required_references = set(pd.period_range("2018-12", "2025-07", freq="M").astype(str))
        if references != required_references:
            missing = sorted(required_references - references)
            raise ValueError(f"{state} LAUS reference coverage is incomplete: {missing}")
        provenance_parts.append(parsed)
        state_evidence[state] = {
            **metadata[state],
            "vintage_rows": len(parsed),
            "reference_months": len(references),
            "response_bytes": evidence["bytes"],
            "response_sha256": evidence["response_sha256"],
        }

    provenance = validate_provenance(pd.concat(provenance_parts, ignore_index=True))
    requests = v1.rename(columns={"as_of_month": "as_of_month"}).drop_duplicates()
    selected = select_laus(provenance, requests[["as_of_month", "state"]])
    if len(selected) != len(requests) or selected["unemployment_rate"].isna().any():
        raise ValueError("derived LAUS corpus does not cover every authoritative scoring request")

    DERIVED.parent.mkdir(parents=True, exist_ok=True)
    serialized = provenance.to_csv(index=False, lineterminator="\n", float_format="%.10g").encode()
    DERIVED.write_bytes(serialized)
    ledger_document = {
        "schema_version": "1.0",
        "source": {"agency": "U.S. Bureau of Labor Statistics", "fred_source_id": 22},
        "release": {"id": 112, "name": "State Employment and Unemployment"},
        "credential_handling": (
            "FRED_API_KEY was read only by the acquisition process and was not displayed, logged, "
            "hashed, persisted, staged, or committed."
        ),
        "represented_states": states,
        "state_count": len(states),
        "candidate_rows": len(v1),
        "point_in_time_request_coverage": len(requests),
        "derived_artifact": {
            "path": DERIVED.relative_to(ROOT).as_posix(),
            "rows": len(provenance),
            "bytes": len(serialized),
            "sha256": _sha256(serialized),
        },
        "series": state_evidence,
        "requests": ledger,
        "request_count": len(ledger),
        "qualification_status": "QUALIFIED_POINT_IN_TIME",
        "available_at_basis": "CONSERVATIVE_UPPER_BOUND_NEXT_NEW_YORK_MIDNIGHT",
    }
    LEDGER.write_text(
        json.dumps(ledger_document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"qualified_states={len(states)} provenance_rows={len(provenance)} "
        f"scoring_requests={len(requests)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
