# Governance and independent validation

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
