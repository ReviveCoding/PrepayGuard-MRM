# PrepayGuard v2 point-in-time framework

The v2 implementation is isolated in `prepayguard.temporal`. It does not read feature values from
the qualified v1 artifact and never writes a v1 filename. The qualified v1 CSV remains ignored and
is governed by `governance/v1_artifact_manifest.json`.

## Time model and provenance

`as_of_month` is stored as a month-start key. `scoring_at` is the last calendar day of that month at
23:59:59 in `America/New_York`; `outcome_month` is exactly one calendar month later. Every macro
selector rejects records whose explicit, timezone-aware `available_at` exceeds `scoring_at`.

The provenance schema keeps reference period, observation date, geography, value, release date,
availability timestamp, series, vintage/realtime interval, retrieval timestamp, and raw SHA-256 as
separate fields. Source adapters fail closed when release metadata is absent. In particular, the
Freddie history adapter requires an independently evidenced publication calendar, and the BLS and
Historical FHFA evidence adapters require explicit official release metadata. They are retained for
the audit record but are not imported by the Option D production builder. Retrieval time is never
promoted to release time.

PMMS is the arithmetic mean of individually eligible 30-year fixed observations published within
the scoring month. LAUS selects the latest eligible state, seasonally adjusted reference period and
then its latest eligible revision. Option D has no HPI selection or property-value transformation.

## Labels, features, and lineage

The label builder uses the repository-established `(loan_id, report_month)` observation identity,
requires an exact next calendar month, and excludes censor transitions. Its output key is
`(loan_id, as_of_month)`. Reconciliation against v1 is exact for identifiers and labels.

The builder recalculates `market_rate`, `unemployment_rate`, `refi_incentive`, `rate_regime`,
`market_rate_change_12m`, `positive_incentive_12m`, and `incentive_band`. Each output row has a
separate deterministic JSONL
lineage record containing the loan-source hash, macro record IDs, contributing raw hashes,
aggregation, and relevant loan fields.

## Production gate

Serialization is deterministic for identical qualified inputs. Under the approved Option D contract,
production writing requires `pmms` and `laus` to be explicitly qualified. HPI remains a rejected
historical candidate rather than a production input. The bounded source work reached these results:

- **PMMS — `QUALIFIED_POINT_IN_TIME`.** The 348 required history observations were aligned in
  weekly order to the independently dated 2019–2025 annual archive entries, with exact rate
  agreement. The enhanced methodology took effect on 2022-11-17. Official Thursday publication
  times are 10:00 Eastern before that date and 12:00 Eastern from that date. A dated Wednesday
  archive entry has no documented exact time, so its safe eligibility bound is the following local
  midnight. No such Wednesday is month-end. The history and publication dates are retained as
  distinct concepts; in particular, they differ for 2020-04-16/2020-04-15,
  2020-07-09/2020-07-08, and 2021-11-10/2021-11-11.
  `release_date` is always the dated archive publication date. Thursday `available_at` uses the
  official exact time and is tagged `OFFICIAL_EXACT_TIME`; Wednesday `available_at` uses the next
  local midnight and is tagged `CONSERVATIVE_UPPER_BOUND`. The latter is an eligibility upper
  bound, not a claim about actual publication time, and cannot introduce future information.
- **LAUS — `QUALIFIED_POINT_IN_TIME`.** The exact `<STATE>UR` series for all 38 states represented
  by qualified v1 are monthly, seasonally adjusted unemployment rates in official FRED release 112,
  sourced from BLS. Output-type 1 real-time observations preserve 10,478 vintage intervals across
  all 80 reference months from 2018-12 through 2025-07. Every state/reference initial
  `realtime_start` matches the official BLS archive date.
  ALFRED provides a calendar date rather than an intraday release time, so eligibility begins at
  the following New York midnight as a conservative upper bound. None of the initial releases is
  month-end, and all 80 candidate scoring months have an eligible observation for both states.
  The original BLS HTML/TXT/PDF HTTP 403 evidence remains preserved as acquisition evidence, not
  as evidence that the releases do not exist.
- **FHFA HPI — `BLOCKED` and removed by Option D.** `pdfplumber==0.11.10` deterministically extracted the visible
  current-quarter purchase-only, seasonally adjusted state table from all 28 reports and validated
  all 38 candidate states plus NJ. NJ/NY cells were visually checked in 2018Q3, 2022Q4, and 2025Q2.
  None of the reports contains a historical seasonally adjusted state index panel. Early reports'
  historical state appendices are explicitly not seasonally adjusted; later reports omit the panel.
  The authorized 735-row exclusion remains valid for quarters not yet released, but it is not the
  complete exclusion set. Another 7,357 rows lack their origination-quarter index in the applicable
  scoring-time report. Only 730 rows satisfy the report-content test, not 8,087. No absent value is
  backfilled or inferred from a later report.
  Metadata-only ALFRED discovery examined all 2,928 series in official FHFA release 171. Only the
  United States and nine Census Divisions have quarterly purchase-only seasonally adjusted series;
  no state series meets the contract. The 38 nearest state series are all-transactions and not
  seasonally adjusted, so they were rejected without retrieving observations. Proceeding with
  those series would require an explicit, material contract change authorizing that methodology.

Option D preserves all 8,822 candidate rows and removes the blocked feature rather than deleting 735
early-seasoning rows, adding an availability proxy, or substituting Division HPI. Exact historical
source evidence remains in `governance/macro_source_inventory_v2.json`; the 38-state LAUS acquisition
is recorded in `governance/laus_acquisition_v2.json`. Raw payloads remain excluded from Git.
