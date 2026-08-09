# Governance and independent validation

## Qualified v1 artifact

`governance/v1_artifact_manifest.json` is the deterministic, machine-readable identity record for
the immutable qualified v1 modeling artifact. The artifact itself remains excluded from Git. The
manifest records its row count, byte size, SHA-256, filesystem timestamp, verification method, and
immutability status without opening the CSV for writing.

## Option D v2 dataset decision

`governance/option_d_decision_v2.json` records the approved dataset-only decision. Production v2
retains all 8,822 candidate rows, retains `original_cltv`, and removes `estimated_current_ltv` and
the active HPI dependency. The rejected HPI evidence remains historical governance evidence. It is
not an executable fallback and does not authorize Census Division, all-transactions,
not-seasonally-adjusted, or current-revised HPI.

`governance/option_d_dataset_qualification_v2.json` records deterministic two-build equivalence,
row/key/label preservation, the production artifact identity, and the explicit separation between
dataset qualification and model qualification.

## v2 model-validation boundary

The 2021, 2023, and 2025 results consulted during development are not untouched final evidence.
The frozen protocol in `governance/model_validation_protocol_v2.json` reserved the previously
unconsulted 2024-02 through 2024-12 period before opening its outcomes. The resulting evidence in
`governance/model_validation_results_v2.json` is non-production and does not approve promotion:
only five fresh-holdout positive events were observed, no protected age-0–12 observations exist,
independent calibration evaluation contains one event, only one origination cohort is governed, and
no operational threshold policy exists.

## Required reviews before a real-data claim

- Source license and redistribution review
- Official schema/header reconciliation
- Zero-balance and credit-event code review
- Point-in-time macro join and revision audit
- Label censoring and split-boundary audit
- Independent rerun from a clean environment
- Slice definitions and minimum-count review
- Model limitations and prohibited-claims review

## Change control

Treat these as material changes: package version, horizon, event taxonomy, split dates, macro release logic, current-LTV
construction, features, hyperparameters, calibration method, baseline set, gates, bootstrap unit,
valuation assumptions, or source release. Material changes require a new run ID and validation report.

## Monitoring blueprint

A deployed implementation would monitor population stability, missingness, event base rates,
calibration, refinance-incentive support, rate-regime coverage, subgroup errors, and cash-flow
sensitivity. This public repository implements offline validation only and makes no deployment claim.
