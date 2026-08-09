# Governance and independent validation

## Qualified v1 artifact

`governance/v1_artifact_manifest.json` is the deterministic, machine-readable identity record for
the immutable qualified v1 modeling artifact. The artifact itself remains excluded from Git. The
manifest records its row count, byte size, SHA-256, filesystem timestamp, verification method, and
immutability status without opening the CSV for writing.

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
