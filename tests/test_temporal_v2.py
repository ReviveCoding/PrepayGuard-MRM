import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from prepayguard.temporal.build import (
    HPI_NOT_IN_SCORING_REPORT,
    HPI_UNAVAILABLE_AT_SCORING,
    V2_ARTIFACT_COLUMNS,
    V2_ARTIFACT_NAME,
    V2_MANIFEST_NAME,
    build_v2_frames,
    classify_hpi_report_eligibility,
    serialize_v2_bundle,
    write_v2_bundle,
)
from prepayguard.temporal.labels import build_one_month_labels, reconcile_labels
from prepayguard.temporal.macro import monthly_pmms, scoring_at, select_hpi, select_laus
from prepayguard.temporal.provenance import (
    AVAILABLE_AT_CONSERVATIVE,
    AVAILABLE_AT_OFFICIAL_EXACT,
    assign_realtime_intervals,
    build_pmms_publication_calendar,
    extract_fhfa_report_current_state_hpi,
    parse_alfred_laus_vintages,
    parse_bls_laus_release_text,
    parse_bls_public_api,
    parse_fhfa_hpi_csv,
    parse_fhfa_purchase_only_state_snapshot,
    parse_laus_csv,
    parse_pmms_csv,
    parse_pmms_history,
    sha256_bytes,
    validate_provenance,
)

ROOT = Path(__file__).parents[1]
V1_ARTIFACT = ROOT / "data/processed/freddie/prepayguard_one_month_ahead_modeling_v1.csv"
V2_ARTIFACT = ROOT / "data/processed/freddie/prepayguard_one_month_ahead_modeling_v2.csv"
CANONICAL_OBSERVATIONS = ROOT / "data/processed/freddie/release47_2019Q1_matched_250_canonical.csv"
V2_QUALIFICATION = (
    ROOT / "data/processed/freddie/prepayguard_one_month_ahead_modeling_v2_qualification.json"
)
LOCAL_DATA_REQUIRED = "requires qualified local data artifacts omitted from the source repository"
RETRIEVED = "2026-08-04T12:00:00Z"
LOAN_SOURCE_HASH = "D" * 64


def _record(
    source_kind: str,
    reference_period: str,
    value: float,
    available_at: str,
    *,
    geography: str,
    source_series: str,
    observation_date: str = "",
    vintage: str = "first_release",
    raw_sha256: str = "A" * 64,
) -> dict[str, object]:
    return {
        "source_kind": source_kind,
        "reference_period": reference_period,
        "observation_date": observation_date,
        "geography": geography,
        "value": value,
        "release_date": available_at[:10],
        "available_at": available_at,
        "source_series": source_series,
        "vintage": vintage,
        "realtime_start": "",
        "realtime_end": "",
        "retrieval_timestamp": RETRIEVED,
        "raw_sha256": raw_sha256,
        "available_at_basis": (
            AVAILABLE_AT_OFFICIAL_EXACT if source_kind == "freddie_pmms" else ""
        ),
    }


def _provenance() -> pd.DataFrame:
    rows = [
        _record(
            "freddie_pmms",
            "2020-01",
            3.0,
            "2020-01-09T10:00:00-05:00",
            geography="US",
            source_series="PMMS_30YR_FRM",
            observation_date="2020-01-09",
        ),
        _record(
            "freddie_pmms",
            "2020-01",
            4.0,
            "2020-01-23T10:00:00-05:00",
            geography="US",
            source_series="PMMS_30YR_FRM",
            observation_date="2020-01-23",
            raw_sha256="B" * 64,
        ),
        _record(
            "freddie_pmms",
            "2020-02",
            3.25,
            "2020-02-13T10:00:00-05:00",
            geography="US",
            source_series="PMMS_30YR_FRM",
            observation_date="2020-02-13",
        ),
        _record(
            "freddie_pmms",
            "2020-03",
            3.5,
            "2020-03-12T10:00:00-04:00",
            geography="US",
            source_series="PMMS_30YR_FRM",
            observation_date="2020-03-12",
        ),
        _record(
            "bls_laus",
            "2019-12",
            4.0,
            "2020-01-20T10:00:00-05:00",
            geography="NJ",
            source_series="LASST340000000000003",
        ),
        _record(
            "bls_laus",
            "2019-12",
            4.1,
            "2020-01-30T10:00:00-05:00",
            geography="NJ",
            source_series="LASST340000000000003",
            vintage="revision_1",
            raw_sha256="B" * 64,
        ),
        _record(
            "bls_laus",
            "2020-01",
            4.2,
            "2020-02-28T10:00:00-05:00",
            geography="NJ",
            source_series="LASST340000000000003",
        ),
        _record(
            "fhfa_hpi",
            "2019-Q3",
            100.0,
            "2019-11-26T09:00:00-05:00",
            geography="NJ",
            source_series="FHFA_PO_STATE_NJ",
            raw_sha256="C" * 64,
        ),
        _record(
            "fhfa_hpi",
            "2019-Q3",
            101.0,
            "2020-01-15T09:00:00-05:00",
            geography="NJ",
            source_series="FHFA_PO_STATE_NJ",
            vintage="revision_1",
            raw_sha256="C" * 64,
        ),
        _record(
            "fhfa_hpi",
            "2019-Q4",
            105.0,
            "2020-02-25T09:00:00-05:00",
            geography="NJ",
            source_series="FHFA_PO_STATE_NJ",
            raw_sha256="C" * 64,
        ),
    ]
    return validate_provenance(pd.DataFrame(rows))


def _observations() -> pd.DataFrame:
    rows = []
    months = pd.date_range("2020-01-01", periods=4, freq="MS")
    for offset, month in enumerate(months):
        rows.append(
            {
                "loan_id": "L001",
                "report_month": month,
                "current_upb": 200000 - offset * 1000,
                "current_rate": 4.0,
                "loan_age": 6 + offset,
                "remaining_term": 354 - offset,
                "delinquency_status": "0",
                "modification_flag": 0,
                "origination_month": pd.Timestamp("2019-07-01"),
                "original_upb": 200000,
                "original_rate": 4.0,
                "original_term": 360,
                "credit_score": 740,
                "original_cltv": 80.0,
                "original_dti": 35.0,
                "loan_purpose": "P",
                "state": "NJ",
                "event_type": "prepay" if offset == 3 else "none",
                "market_rate": 999.0,
                "unemployment_rate": 999.0,
                "rate_regime": "future_leak",
                "estimated_current_ltv": 999.0,
                "refi_incentive": -995.0,
            }
        )
    return pd.DataFrame(rows)


class TemporalBoundaryTests(unittest.TestCase):
    def test_month_end_scoring_cutoff_and_new_york_timezone(self) -> None:
        cutoff = scoring_at("2020-01-01")
        self.assertEqual(cutoff.isoformat(), "2020-01-31T23:59:59-05:00")
        with self.assertRaisesRegex(ValueError, "month start"):
            scoring_at("2020-01-31")

    def test_release_boundary_included_and_post_cutoff_rejected(self) -> None:
        records = pd.DataFrame(
            [
                _record(
                    "freddie_pmms",
                    "2020-01",
                    3.0,
                    "2020-01-31T23:59:59-05:00",
                    geography="US",
                    source_series="PMMS_30YR_FRM",
                    observation_date="2020-01-31",
                ),
                _record(
                    "freddie_pmms",
                    "2020-01",
                    99.0,
                    "2020-01-31T23:59:59.500000-05:00",
                    geography="US",
                    source_series="PMMS_30YR_FRM",
                    observation_date="2020-01-31",
                ),
            ]
        )
        selected = monthly_pmms(records, [pd.Timestamp("2020-01-01")])
        self.assertEqual(float(selected.iloc[0]["market_rate"]), 3.0)
        self.assertEqual(len(selected.iloc[0]["market_rate_record_ids"]), 1)

    def test_pmms_monthly_mean_uses_individually_eligible_observations(self) -> None:
        selected = monthly_pmms(_provenance(), [pd.Timestamp("2020-01-01")])
        self.assertEqual(float(selected.iloc[0]["market_rate"]), 3.5)
        self.assertEqual(len(selected.iloc[0]["market_rate_record_ids"]), 2)

    def test_laus_selects_latest_eligible_reference_and_revision(self) -> None:
        requests = pd.DataFrame({"as_of_month": [pd.Timestamp("2020-01-01")], "state": ["NJ"]})
        selected = select_laus(_provenance(), requests)
        self.assertEqual(float(selected.iloc[0]["unemployment_rate"]), 4.1)
        self.assertEqual(selected.iloc[0]["unemployment_reference_period"], "2019-12")

    def test_state_join_and_missing_geography(self) -> None:
        records = pd.concat(
            [
                _provenance(),
                validate_provenance(
                    pd.DataFrame(
                        [
                            _record(
                                "bls_laus",
                                "2019-12",
                                8.0,
                                "2020-01-20T10:00:00-05:00",
                                geography="NY",
                                source_series="LASST360000000000003",
                                raw_sha256="E" * 64,
                            )
                        ]
                    )
                ),
            ],
            ignore_index=True,
        )
        requests = pd.DataFrame(
            {
                "as_of_month": [pd.Timestamp("2020-01-01")] * 2,
                "state": ["NJ", "NY"],
            }
        )
        selected = select_laus(records, requests)
        self.assertListEqual(selected["unemployment_rate"].tolist(), [4.1, 8.0])
        with self.assertRaisesRegex(ValueError, "Missing geography"):
            select_laus(records, requests.assign(state=["", "NY"]))

    def test_hpi_carry_forward_waits_for_release_and_uses_scoring_time_origination_hpi(
        self,
    ) -> None:
        requests = pd.DataFrame(
            {
                "as_of_month": [pd.Timestamp("2020-01-01"), pd.Timestamp("2020-02-01")],
                "origination_month": [pd.Timestamp("2019-07-01")] * 2,
                "state": ["NJ", "NJ"],
            }
        )
        selected = select_hpi(_provenance(), requests)
        self.assertListEqual(selected["hpi"].tolist(), [101.0, 105.0])
        self.assertListEqual(selected["hpi_reference_period"].tolist(), ["2019-Q3", "2019-Q4"])
        self.assertListEqual(selected["origination_hpi"].tolist(), [101.0, 101.0])


class ProvenanceTests(unittest.TestCase):
    def test_official_pmms_archive_calendar_handles_method_change_and_month_end(
        self,
    ) -> None:
        history = b"date,pmms30\n1/31/2019,4.46\n11/17/2022,6.61\n6/18/2025,6.81\n"
        archives = {
            2019: b"<strong>January 31, 2019</strong><th>Average Rates</th><td>4.46%</td>",
            2022: b"<strong>November 17, 2022</strong><th>Average Rates</th><td>6.61%</td>",
            2025: b"<strong>June 18, 2025</strong><th>Average Rates</th><td>6.81%</td>",
        }
        calendar = build_pmms_publication_calendar(history, archives)
        self.assertEqual(
            calendar["2019-01-31"],
            ("2019-01-31", "2019-01-31T10:00:00-05:00", AVAILABLE_AT_OFFICIAL_EXACT),
        )
        self.assertEqual(
            calendar["2022-11-17"],
            ("2022-11-17", "2022-11-17T12:00:00-05:00", AVAILABLE_AT_OFFICIAL_EXACT),
        )
        self.assertEqual(
            calendar["2025-06-18"],
            ("2025-06-18", "2025-06-19T00:00:00-04:00", AVAILABLE_AT_CONSERVATIVE),
        )

        hypothetical_month_end = b"date,pmms30\n4/30/2025,6.75\n"
        hypothetical_archive = b"""
        <strong>April 30, 2025</strong><table><tr><th>Average Rates</th>
        <td>6.75%</td></tr></table>
        """
        shifted = build_pmms_publication_calendar(
            hypothetical_month_end, {2025: hypothetical_archive}
        )
        self.assertGreater(
            pd.Timestamp(shifted["2025-04-30"][1]),
            scoring_at(pd.Timestamp("2025-04-01")),
        )

        parsed = parse_pmms_history(
            hypothetical_month_end,
            publication_calendar=shifted,
            retrieval_timestamp=RETRIEVED,
        )
        self.assertEqual(parsed.iloc[0]["release_date"], "2025-04-30")
        self.assertEqual(parsed.iloc[0]["available_at_basis"], AVAILABLE_AT_CONSERVATIVE)
        self.assertEqual(parsed.iloc[0]["available_at"], pd.Timestamp("2025-05-01T04:00:00Z"))

    def test_pmms_archive_and_history_must_agree(self) -> None:
        history = b"date,pmms30\n1/31/2019,4.46\n"
        archive = b"<strong>January 31, 2019</strong><th>Average Rates</th><td>4.47%</td>"
        with self.assertRaisesRegex(ValueError, "disagree"):
            build_pmms_publication_calendar(history, {2019: archive})

    def test_bls_release_parser_and_revision_intervals(self) -> None:
        ordinary = b"""Table 1. LABOR FORCE DATA SEASONALLY ADJUSTED
New Jersey 100 95 5 5.0 101 96 5 4.9
New York 200 190 10 5.0 202 193 9 4.5
"""
        first = parse_bls_laus_release_text(
            ordinary,
            reference_periods=["2019-11", "2019-12"],
            release_date="2020-01-24",
            available_at="2020-01-24T10:00:00-05:00",
            retrieval_timestamp=RETRIEVED,
        )
        self.assertEqual(
            float(first.query("geography == 'NJ' and reference_period == '2019-12'").iloc[0].value),
            4.9,
        )
        revised_raw = ordinary.replace(b"101 96 5 4.9", b"101 96 5 4.8")
        revised = parse_bls_laus_release_text(
            revised_raw,
            reference_periods=["2019-11", "2019-12"],
            release_date="2020-03-01",
            available_at="2020-03-01T10:00:00-05:00",
            retrieval_timestamp=RETRIEVED,
        )
        intervals = assign_realtime_intervals(pd.concat([first, revised], ignore_index=True))
        nj = intervals.query("geography == 'NJ' and reference_period == '2019-12'")
        self.assertEqual(nj.iloc[0]["realtime_end"], "2020-02-29")
        self.assertEqual(nj.iloc[1]["realtime_start"], "2020-03-01")

    def test_schema_requires_explicit_timezone_aware_availability(self) -> None:
        row = _record(
            "freddie_pmms",
            "2020-01",
            3.0,
            "2020-01-09T10:00:00-05:00",
            geography="US",
            source_series="PMMS_30YR_FRM",
            observation_date="2020-01-09",
        )
        row["available_at"] = "2020-01-09 10:00:00"
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            validate_provenance(pd.DataFrame([row]))

    def test_schema_requires_vintage_and_valid_raw_hash(self) -> None:
        row = _record(
            "bls_laus",
            "2019-12",
            4.0,
            "2020-01-20T10:00:00-05:00",
            geography="NJ",
            source_series="LASST340000000000003",
        )
        row["vintage"] = ""
        with self.assertRaisesRegex(ValueError, "vintage or realtime_start"):
            validate_provenance(pd.DataFrame([row]))
        row["vintage"] = "first"
        row["raw_sha256"] = "bad"
        with self.assertRaisesRegex(ValueError, "64 hexadecimal"):
            validate_provenance(pd.DataFrame([row]))

    def test_official_parsers_propagate_raw_sha256_and_enforce_methodology(
        self,
    ) -> None:
        raw = (
            b"period,observed,geo,value,released,available\n"
            b"2020-01,2020-01-09,US,3.5,2020-01-09,2020-01-09T10:00:00-05:00\n"
        )
        columns = {
            "reference_period": "period",
            "observation_date": "observed",
            "geography": "geo",
            "value": "value",
            "release_date": "released",
            "available_at": "available",
        }
        parsed = parse_pmms_csv(
            raw,
            columns=columns,
            retrieval_timestamp=RETRIEVED,
            available_at_basis=AVAILABLE_AT_OFFICIAL_EXACT,
        )
        self.assertEqual(parsed.iloc[0]["raw_sha256"], sha256_bytes(raw))

        laus_raw = raw.replace(b"US", b"NJ")
        laus = parse_laus_csv(
            laus_raw,
            columns=columns,
            retrieval_timestamp=RETRIEVED,
            source_series="LASST340000000000003",
            vintage="first",
            seasonally_adjusted=True,
        )
        self.assertEqual(laus.iloc[0]["geography"], "NJ")

        hpi_raw = raw.replace(b"2020-01,2020-01-09,US", b"2019-Q4,,NJ")
        hpi = parse_fhfa_hpi_csv(
            hpi_raw,
            columns=columns,
            retrieval_timestamp=RETRIEVED,
            source_series="FHFA_PO_STATE_NJ",
            vintage="first",
            methodology="purchase_only_state_quarterly",
        )
        self.assertEqual(hpi.iloc[0]["reference_period"], "2019-Q4")
        with self.assertRaisesRegex(ValueError, "purchase-only"):
            parse_fhfa_hpi_csv(
                hpi_raw,
                columns=columns,
                retrieval_timestamp=RETRIEVED,
                source_series="wrong",
                vintage="first",
                methodology="all_transactions",
            )

    def test_raw_official_adapters_require_explicit_release_metadata(self) -> None:
        pmms = b"date,pmms30\n1/9/2020,3.5\n"
        with self.assertRaisesRegex(ValueError, "publication timestamps"):
            parse_pmms_history(pmms, publication_calendar={}, retrieval_timestamp=RETRIEVED)
        parsed_pmms = parse_pmms_history(
            pmms,
            publication_calendar={"2020-01-09": "2020-01-09T10:00:00-05:00"},
            retrieval_timestamp=RETRIEVED,
        )
        self.assertEqual(parsed_pmms.iloc[0]["observation_date"], "2020-01-09")

        bls = json.dumps(
            {
                "status": "REQUEST_SUCCEEDED",
                "Results": {
                    "series": [
                        {
                            "seriesID": "LASST340000000000003",
                            "data": [{"year": "2019", "period": "M12", "value": "4.0"}],
                        }
                    ]
                },
            }
        ).encode()
        parsed_bls = parse_bls_public_api(
            bls,
            state="NJ",
            release_date="2020-01-24",
            available_at="2020-01-24T10:00:00-05:00",
            retrieval_timestamp=RETRIEVED,
            vintage="official_release_2020-01-24",
        )
        self.assertEqual(parsed_bls.iloc[0]["reference_period"], "2019-12")

        fhfa = b"state\tyr\tqtr\tindex_nsa\tindex_sa\tWarning\nNJ\t2019\t4\t100\t101\t\n"
        parsed_fhfa = parse_fhfa_purchase_only_state_snapshot(
            fhfa,
            release_date="2020-02-25",
            available_at="2020-02-25T09:00:00-05:00",
            retrieval_timestamp=RETRIEVED,
            vintage="official_snapshot_2020-02-25",
        )
        self.assertEqual(parsed_fhfa.iloc[0]["source_series"], "FHFA_PO_STATE_NJ_SA")
        self.assertEqual(parsed_fhfa.iloc[0]["raw_sha256"], sha256_bytes(fhfa))

    def test_alfred_laus_vintage_intervals_are_conservative_and_revision_aware(
        self,
    ) -> None:
        raw = json.dumps(
            {
                "output_type": 1,
                "count": 2,
                "observations": [
                    {
                        "realtime_start": "2019-01-18",
                        "realtime_end": "2019-03-10",
                        "date": "2018-12-01",
                        "value": "4.0",
                    },
                    {
                        "realtime_start": "2019-03-11",
                        "realtime_end": "2020-03-15",
                        "date": "2018-12-01",
                        "value": "3.9",
                    },
                ],
            }
        ).encode()
        parsed = parse_alfred_laus_vintages(
            raw, source_series="NJUR", retrieval_timestamp=RETRIEVED
        )
        self.assertEqual(parsed["geography"].tolist(), ["NJ", "NJ"])
        self.assertEqual(parsed["value"].tolist(), [4.0, 3.9])
        self.assertEqual(parsed.iloc[0]["release_date"], "2019-01-18")
        self.assertEqual(parsed.iloc[0]["available_at"].isoformat(), "2019-01-19T05:00:00+00:00")
        self.assertEqual(parsed.iloc[0]["available_at_basis"], AVAILABLE_AT_CONSERVATIVE)
        self.assertEqual(parsed.iloc[0]["realtime_end"], "2019-03-10")
        self.assertEqual(parsed.iloc[0]["raw_sha256"], sha256_bytes(raw))

        selected_before_revision = select_laus(
            parsed,
            pd.DataFrame({"as_of_month": ["2019-02"], "state": ["NJ"]}),
        )
        selected_after_revision = select_laus(
            parsed,
            pd.DataFrame({"as_of_month": ["2019-03"], "state": ["NJ"]}),
        )
        self.assertEqual(float(selected_before_revision.iloc[0]["unemployment_rate"]), 4.0)
        self.assertEqual(float(selected_after_revision.iloc[0]["unemployment_rate"]), 3.9)

    def test_alfred_laus_rejects_wrong_series_and_non_interval_output(self) -> None:
        raw = json.dumps({"output_type": 4, "count": 1, "observations": [{}]}).encode()
        with self.assertRaisesRegex(ValueError, "exact <STATE>UR series"):
            parse_alfred_laus_vintages(
                raw, source_series="LASST340000000000003", retrieval_timestamp=RETRIEVED
            )
        with self.assertRaisesRegex(ValueError, "output_type=1"):
            parse_alfred_laus_vintages(raw, source_series="NYUR", retrieval_timestamp=RETRIEVED)

    def test_alfred_laus_supports_verified_state_series(self) -> None:
        raw = json.dumps(
            {
                "output_type": 1,
                "count": 1,
                "observations": [
                    {
                        "realtime_start": "2019-01-18",
                        "realtime_end": "2020-03-15",
                        "date": "2018-12-01",
                        "value": "4.1",
                    }
                ],
            }
        ).encode()
        parsed = parse_alfred_laus_vintages(
            raw,
            source_series="IAUR",
            geography="IA",
            retrieval_timestamp=RETRIEVED,
        )
        self.assertEqual(parsed.iloc[0]["geography"], "IA")
        self.assertEqual(parsed.iloc[0]["source_series"], "IAUR")

    def test_fhfa_pdf_current_state_extraction_is_explicitly_not_historical_panel(
        self,
    ) -> None:
        class Page:
            def __init__(self, text: str) -> None:
                self.text = text

            def extract_text(self) -> str:
                return self.text

        class Report:
            pages = [
                Page(
                    "FHFA HPI by State\nPercent Change in House Prices\n"
                    "Purchase-Only FHFA HPI (Seasonally Adjusted, Nominal)\n"
                    "Period ended 2022Q4\n"
                    "New York (NY) 26 8.78% 0.74% 51.57% 249.90%\n"
                    "New Jersey (NJ) 29 8.27% -0.15% 52.44% 245.35%\n"
                )
            ]

            def __enter__(self) -> "Report":
                return self

            def __exit__(self, *_: object) -> None:
                return None

        raw = b"synthetic official report fixture"
        fake_pdfplumber = Mock()
        fake_pdfplumber.open.return_value = Report()
        with patch.dict("sys.modules", {"pdfplumber": fake_pdfplumber}):
            parsed = extract_fhfa_report_current_state_hpi(
                raw,
                expected_quarter="2022Q4",
                release_date="2023-02-28",
                available_at="2023-02-28T09:00:00-05:00",
                retrieval_timestamp=RETRIEVED,
                required_states={"NJ", "NY"},
            )
        self.assertEqual(parsed.set_index("geography").loc["NJ", "value"], 345.35)
        self.assertEqual(parsed.set_index("geography").loc["NY", "value"], 349.90)
        self.assertEqual(set(parsed["reference_period"]), {"2022-Q4"})
        self.assertFalse(parsed["historical_sa_panel_available"].any())
        self.assertEqual(set(parsed["evidence_page"]), {1})
        self.assertEqual(set(parsed["raw_sha256"]), {sha256_bytes(raw)})


class LabelTests(unittest.TestCase):
    def test_missing_ids_cannot_link_observations_or_labels(self) -> None:
        rows = _observations().iloc[:2].copy()
        rows.loc[rows.index[1], "event_type"] = "credit"
        valid = build_one_month_labels(rows)
        for missing in (None, pd.NA, float("nan"), "  "):
            with self.subTest(missing=missing):
                with self.assertRaisesRegex(ValueError, "loan_id"):
                    build_one_month_labels(rows.assign(loan_id=missing))
                invalid = valid.assign(loan_id=missing)
                with self.assertRaisesRegex(ValueError, "loan_id"):
                    reconcile_labels(invalid, valid)
                with self.assertRaisesRegex(ValueError, "loan_id"):
                    reconcile_labels(valid, invalid)

    def test_ids_are_normalized_before_reconciliation(self) -> None:
        valid = build_one_month_labels(_observations().iloc[:2])
        left = valid.assign(loan_id="  001 ")
        right = valid.assign(loan_id="001")
        self.assertEqual(reconcile_labels(left, right)["matched_rows"], 1)
        with self.assertRaisesRegex(ValueError, "row keys"):
            reconcile_labels(pd.concat([left, right]), right)

    def test_consecutive_month_labels_and_missing_next_month_filter(self) -> None:
        observations = _observations().iloc[[0, 1, 3]].copy()
        labels = build_one_month_labels(observations)
        self.assertEqual(len(labels), 1)
        self.assertEqual(labels.iloc[0]["as_of_month"], pd.Timestamp("2020-01-01"))
        self.assertEqual(int(labels.iloc[0]["prepay_next_month"]), 0)

    def test_censor_transition_is_excluded(self) -> None:
        observations = _observations().iloc[:2].copy()
        observations.loc[observations.index[1], "event_type"] = "censor"
        self.assertTrue(build_one_month_labels(observations).empty)

    def test_stable_row_key_must_be_unique(self) -> None:
        observations = pd.concat([_observations(), _observations().iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "row keys must be unique"):
            build_one_month_labels(observations)

    @unittest.skipUnless(
        V1_ARTIFACT.is_file() and CANONICAL_OBSERVATIONS.is_file(), LOCAL_DATA_REQUIRED
    )
    def test_v1_label_reconciliation_is_exact_on_evidenced_key(self) -> None:
        v1 = pd.read_csv(V1_ARTIFACT, dtype={"loan_id": str})
        observations = pd.read_csv(CANONICAL_OBSERVATIONS, dtype={"loan_id": str})
        v2 = build_one_month_labels(observations)
        result = reconcile_labels(v1, v2)
        self.assertEqual(result["matched_rows"], 8822)
        self.assertEqual(result["v1_only_rows"], 0)
        self.assertEqual(result["v2_only_rows"], 0)
        self.assertEqual(result["label_mismatches"], 0)
        self.assertEqual(result["mismatch_rate"], 0.0)


class V2BuildTests(unittest.TestCase):
    @unittest.skipUnless(CANONICAL_OBSERVATIONS.is_file(), LOCAL_DATA_REQUIRED)
    def test_report_only_hpi_eligibility_recalculates_exclusions(self) -> None:
        observations = pd.read_csv(CANONICAL_OBSERVATIONS, dtype={"loan_id": str})
        candidates = build_one_month_labels(observations)
        inventory = json.loads((ROOT / "governance/macro_source_inventory_v2.json").read_bytes())
        releases = {snapshot[0]: snapshot[1] for snapshot in inventory["fhfa_hpi"]["snapshots"]}
        eligibility = classify_hpi_report_eligibility(
            candidates,
            releases,
            historical_sa_panel_available=False,
        )
        self.assertEqual(len(eligibility), 8822)
        self.assertEqual(int(eligibility["hpi_eligible"].sum()), 730)
        self.assertEqual(
            int(eligibility["exclusion_reason"].eq(HPI_UNAVAILABLE_AT_SCORING).sum()),
            735,
        )
        self.assertEqual(
            int(eligibility["exclusion_reason"].eq(HPI_NOT_IN_SCORING_REPORT).sum()),
            7357,
        )

    def test_required_features_are_recalculated_and_fully_lineaged(self) -> None:
        frames = build_v2_frames(
            _observations(), _provenance(), loan_source_sha256=LOAN_SOURCE_HASH
        )
        artifact = frames.artifact
        self.assertTupleEqual(tuple(artifact.columns), V2_ARTIFACT_COLUMNS)
        self.assertEqual(len(artifact), 3)
        self.assertEqual(float(artifact.iloc[0]["market_rate"]), 3.5)
        self.assertNotEqual(float(artifact.iloc[0]["market_rate"]), 999.0)
        self.assertNotIn("hpi", artifact)
        self.assertNotIn("estimated_property_value", artifact)
        self.assertNotIn("estimated_current_ltv", artifact)
        self.assertAlmostEqual(float(artifact.iloc[1]["positive_incentive_12m"]), 0.5)
        self.assertEqual(artifact.iloc[0]["incentive_band"], "0-0.75")
        self.assertEqual(len(frames.lineage), len(artifact))
        first = frames.lineage.iloc[0]
        self.assertEqual(first["loan_observation_raw_sha256"], LOAN_SOURCE_HASH)
        self.assertEqual(len(first["features"]["market_rate"]["record_ids"]), 2)
        self.assertEqual(first["features"]["positive_incentive_12m"]["record_ids"], [])
        self.assertIn("A" * 64, first["macro_raw_sha256s"])
        second = frames.lineage.iloc[1]
        self.assertEqual(
            second["features"]["positive_incentive_12m"]["loan_row_ids"],
            [frames.artifact.iloc[0]["row_id"]],
        )
        self.assertEqual(
            set(second["features"]["positive_incentive_12m"]["record_ids"]),
            set(first["features"]["market_rate"]["record_ids"]),
        )

    def test_deterministic_build_bytes_and_production_guard(self) -> None:
        frames = build_v2_frames(
            _observations(), _provenance(), loan_source_sha256=LOAN_SOURCE_HASH
        )
        qualification = {"pmms": True, "laus": False}
        first = serialize_v2_bundle(frames, source_qualification=qualification)
        second = serialize_v2_bundle(frames, source_qualification=qualification)
        self.assertEqual(first, second)
        manifest = json.loads(first[V2_MANIFEST_NAME])
        self.assertFalse(manifest["production_qualified"])
        self.assertEqual(manifest["row_count"], 3)
        with (
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(ValueError, "qualified PMMS and LAUS"),
        ):
            write_v2_bundle(
                frames,
                Path(directory) / "v2",
                source_qualification=qualification,
                production=True,
            )

    def test_v2_output_uses_new_filename(self) -> None:
        frames = build_v2_frames(
            _observations(), _provenance(), loan_source_sha256=LOAN_SOURCE_HASH
        )
        bundle = serialize_v2_bundle(frames, source_qualification={"pmms": True, "laus": True})
        self.assertIn(V2_ARTIFACT_NAME, bundle)
        self.assertNotIn("prepayguard_one_month_ahead_modeling_v1.csv", bundle)
        manifest = json.loads(bundle[V2_MANIFEST_NAME])
        self.assertTrue(manifest["production_qualified"])
        self.assertFalse(manifest["option_d"]["hpi_production_dependency"])


class QualifiedV1ImmutabilityTests(unittest.TestCase):
    @unittest.skipUnless(V1_ARTIFACT.is_file(), LOCAL_DATA_REQUIRED)
    def test_qualified_v1_identity_is_immutable(self) -> None:
        path = V1_ARTIFACT
        stat = path.stat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = sum(1 for _ in handle) - 1
        self.assertEqual(rows, 8822)
        self.assertEqual(stat.st_size, 1883664)
        self.assertEqual(digest, "11E1DE23F6C489F0E5358959DA3B7AE36F228335C73C3C99DC110CAA4D34A8F8")
        self.assertEqual(stat.st_mtime_ns, pd.Timestamp("2026-08-04T07:27:13.9851321Z").value)

        manifest = json.loads((ROOT / "governance/v1_artifact_manifest.json").read_bytes())
        self.assertEqual(manifest["data_row_count"], rows)
        self.assertEqual(manifest["byte_size"], stat.st_size)
        self.assertEqual(manifest["sha256"], digest)
        self.assertEqual(manifest["last_write_time_utc"], "2026-08-04T07:27:13.9851321Z")

    def test_source_assessment_fails_closed_and_records_every_response(self) -> None:
        assessment = json.loads((ROOT / "governance/macro_source_assessment_v2.json").read_bytes())
        self.assertTrue(assessment["production_v2_authorized"])
        self.assertEqual(assessment["production_contract"], "OPTION_D_NO_HPI")
        self.assertEqual(set(assessment["build_input_status"]), {"pmms", "laus"})
        self.assertEqual(assessment["build_input_status"]["pmms"], "QUALIFIED_POINT_IN_TIME")
        self.assertEqual(assessment["build_input_status"]["laus"], "QUALIFIED_POINT_IN_TIME")
        self.assertEqual(
            assessment["rejected_component_status"]["fhfa_hpi"],
            "BLOCKED_AND_REMOVED_FROM_PRODUCTION",
        )
        self.assertGreaterEqual(len(assessment["requests"]), 1)
        for request in assessment["requests"]:
            self.assertIn("response_status", request)
            self.assertRegex(request["response_sha256"], r"^[0-9A-F]{64}$")
            self.assertTrue(request["url"].startswith("https://"))

        inventory = json.loads((ROOT / assessment["second_pass_inventory"]).read_bytes())
        self.assertEqual(len(inventory["pmms"]["annual_archives"]), 7)
        self.assertEqual(len(inventory["laus"]["required_reference_month_to_archive_stem"]), 80)
        self.assertEqual(len(inventory["fhfa_hpi"]["snapshots"]), 28)
        self.assertTrue(inventory["laus"]["alfred"]["attempted"])
        self.assertEqual(inventory["laus"]["alfred"]["status"], "QUALIFIED_POINT_IN_TIME")
        self.assertEqual(inventory["fhfa_hpi"]["alfred_discovery"]["exact_state_series_count"], 0)
        for snapshot in inventory["fhfa_hpi"]["snapshots"]:
            self.assertRegex(snapshot[-1], r"^[0-9A-F]{64}$")

        extraction = json.loads(
            (ROOT / "governance/fhfa_extraction_validation_v2.json").read_bytes()
        )
        self.assertEqual(len(extraction["reports"]), 28)
        self.assertTrue(all(report[1] == 39 for report in extraction["reports"]))
        self.assertTrue(all(report[6] is False for report in extraction["reports"]))

        discovery = json.loads(
            (ROOT / "governance/fhfa_alfred_series_discovery_v2.json").read_bytes()
        )
        self.assertEqual(discovery["candidate_state_count"], 38)
        self.assertEqual(discovery["exact_state_purchase_only_quarterly_sa_count"], 0)
        self.assertTrue(
            all(row["qualification_status"] == "REJECTED" for row in discovery["series"])
        )
        self.assertTrue(all(row["frequency"] == "Quarterly" for row in discovery["series"]))
        self.assertTrue(
            all(
                row["seasonal_adjustment"] == "Not Seasonally Adjusted"
                for row in discovery["series"]
            )
        )

        alfred_ledger = json.loads(
            (ROOT / "governance/alfred_retrieval_ledger_v2.json").read_bytes()
        )
        self.assertEqual(alfred_ledger["request_count"], len(alfred_ledger["requests"]))
        self.assertGreaterEqual(alfred_ledger["request_count"], 65)
        for request in alfred_ledger["requests"]:
            self.assertNotIn("api_key", request["request_parameters"])
            self.assertIn("api_key=%5BREDACTED%5D", request["url_redacted"])
            self.assertRegex(request["response_sha256"], r"^[0-9A-F]{64}$")

        exclusions = json.loads((ROOT / "governance/hpi_exclusion_manifest_v2.json").read_bytes())
        self.assertEqual(exclusions["candidate_rows"], 8822)
        self.assertEqual(exclusions["eligible_rows"], 730)
        self.assertEqual(exclusions["reasons"][HPI_UNAVAILABLE_AT_SCORING]["rows"], 735)
        self.assertEqual(exclusions["reasons"][HPI_NOT_IN_SCORING_REPORT]["rows"], 7357)

        laus = json.loads((ROOT / "governance/laus_acquisition_v2.json").read_bytes())
        self.assertEqual(laus["qualification_status"], "QUALIFIED_POINT_IN_TIME")
        self.assertEqual(laus["state_count"], 38)
        self.assertEqual(laus["candidate_rows"], 8822)
        self.assertEqual(laus["point_in_time_request_coverage"], 2076)
        self.assertEqual(laus["request_count"], len(laus["requests"]))
        for request in laus["requests"]:
            self.assertNotIn("api_key", request["request_parameters"])
            self.assertIn("api_key=%5BREDACTED%5D", request["url_redacted"])
            self.assertRegex(request["response_sha256"], r"^[0-9A-F]{64}$")

        decision = json.loads((ROOT / "governance/option_d_decision_v2.json").read_bytes())
        self.assertEqual(decision["decision"], "OPTION_D")
        self.assertEqual(decision["candidate_rows"], 8822)
        self.assertTrue(decision["selected_contract"]["retain_all_rows"])
        self.assertEqual(decision["predictive_conclusion"], "NO_PREDICTIVE_WINNER_ESTABLISHED")


class OptionDProductionEvidenceTests(unittest.TestCase):
    @unittest.skipUnless(V2_ARTIFACT.is_file() and V2_QUALIFICATION.is_file(), LOCAL_DATA_REQUIRED)
    def test_option_d_production_artifact_and_model_boundary(self) -> None:
        artifact_path = V2_ARTIFACT
        artifact = pd.read_csv(artifact_path, dtype={"loan_id": str})
        self.assertEqual(len(artifact), 8822)
        self.assertEqual(artifact.duplicated(["loan_id", "as_of_month"]).sum(), 0)
        self.assertEqual(artifact_path.stat().st_size, 1821487)
        self.assertEqual(
            hashlib.sha256(artifact_path.read_bytes()).hexdigest().upper(),
            "A539750660A82DE5F7316445FD966A8F8A40EFE21281C6FF31A9A6D0D7D9EA28",
        )
        prohibited = {
            "estimated_current_ltv",
            "hpi",
            "origination_hpi",
            "estimated_property_value",
            "hpi_available",
            "current_balance_ratio",
        }
        self.assertFalse(prohibited & set(artifact))
        self.assertIn("original_cltv", artifact)

        qualification = json.loads(V2_QUALIFICATION.read_bytes())
        self.assertEqual(qualification["dataset_contract_status"], "QUALIFIED")
        self.assertTrue(all(qualification["gates"].values()))
        self.assertEqual(qualification["label_reconciliation"]["label_matches"], 8822)

        model = json.loads((ROOT / "governance/model_validation_results_v2.json").read_bytes())
        self.assertEqual(model["promotion_status"], "NOT_EXECUTED_BLOCKED")
        self.assertEqual(model["fresh_holdout_status"], "LIMITED")
        self.assertEqual(model["partition_counts"]["fresh_final_holdout"]["events"], 5)
        self.assertEqual(model["threshold_metrics"]["status"], "UNSUPPORTED")


if __name__ == "__main__":
    unittest.main()
