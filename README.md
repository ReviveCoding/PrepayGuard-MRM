# PrepayGuard-MRM

PrepayGuard-MRM is an executable, leakage-resistant framework for mortgage prepayment modeling,
competing-risk evaluation, reference-pool cash-flow analysis, and model-risk-management (MRM)
promotion decisions.

It is designed to answer a narrower and more defensible question than a typical portfolio demo:

> Does a fixed nonlinear challenger improve properly scored, calibrated 12-month first-event
> probabilities over strong PSA and multinomial-logistic baselines on protected future periods,
> without unacceptable slice-level regressions?

The repository runs end to end without licensed data by using a deterministic synthetic mortgage
panel. Real-data claims require user-downloaded Freddie Mac files and an untouched external
validation set.

## What makes this repository different

- Mutually exclusive `none / voluntary prepay / credit termination` targets, with separately
  censored administrative terminations
- Point-in-time features and a horizon-exceeding embargo before every protected period
- Fixed baseline and challenger specifications; no tuning on final test
- Dedicated probability calibration period
- Loan-clustered bootstrap confidence intervals
- Rate-regime, FICO, incentive, and geography slice tests
- Fail-closed probability and data-contract checks
- Hard-test promotion gate that controls access to the sealed final test
- Transparent reference-pool cash flow and OAS sensitivity engine
- Machine-readable results, validation report, model card, and serialized models
- No licensed raw mortgage data committed to Git

## Quick start

### Windows 11 PowerShell

Python 3.11 or 3.12 is recommended.

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\bootstrap.ps1
.\scripts\run_demo.ps1
```

### Linux/macOS

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install .
prepayguard demo --config configs/demo.yaml --output outputs/demo
```

The deterministic demo creates:

```text
outputs/demo/
├── manifest.json
├── model_card.md
├── models.joblib
├── results.json
└── validation_report.md
```

`DO_NOT_PROMOTE` is a valid experiment result. The final test remains locked whenever any hard-test
gate fails; the framework does not manufacture a positive result.

## Commands

```bash
# Executable synthetic reference experiment
prepayguard demo --config configs/demo.yaml --output outputs/demo

# Validate a canonical panel
prepayguard validate --data data/processed/canonical_panel.csv

# Convert user-downloaded Freddie files to the canonical contract
prepayguard preflight-freddie \
  --origination data/raw/freddie/orig_2020Q1.txt \
  --performance data/raw/freddie/perf_2020Q1.txt \
  --mapping configs/freddie_release47.yaml

prepayguard prepare-freddie \
  --origination data/raw/freddie/orig_2020Q1.txt \
  --performance data/raw/freddie/perf_2020Q1.txt \
  --macro data/raw/macro/monthly_macro.csv \
  --mapping configs/freddie_release47.yaml \
  --output data/processed/freddie_canonical.csv

# Run the protected experiment on the canonical panel
prepayguard run \
  --data data/processed/freddie_canonical.csv \
  --config configs/demo.yaml \
  --output outputs/freddie_v1 \
  --data-mode licensed_real_data

# Verify checksums/schema without deserializing the model bundle
prepayguard verify-artifact --artifact outputs/freddie_v1

# Load models only for an artifact you trust after verification
prepayguard verify-artifact --artifact outputs/freddie_v1 --load-models
```

The reviewed mapping uses the Release 47 attribute names and event codes published in the July 2026
disclosure materials. Run `preflight-freddie` before ingestion and retain its file fingerprints with
the private experiment. Re-review the mapping whenever Freddie revises the release or headers.

## Data needed for an empirical study

| Source | Role | Public repository policy |
|---|---|---|
| [Freddie Mac SFLLD](https://www.freddiemac.com/research/datasets/sf-loanlevel-dataset) | Primary acquisition, monthly performance, and termination labels | Do not redistribute |
| [Fannie Mae Loan Performance](https://capitalmarkets.fanniemae.com/credit-risk-transfer/single-family-credit-risk-transfer/fannie-mae-single-family-loan-performance-data) | Optional cross-agency external validation | Do not redistribute |
| [FRED MORTGAGE30US](https://fred.stlouisfed.org/series/MORTGAGE30US) | Market mortgage rate and refinance incentive | Save retrieval/vintage metadata |
| [BLS LAUS](https://www.bls.gov/lau/data.htm) | State/local unemployment stress | Use point-in-time release rules |
| [Treasury yield curve](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed) | Rate scenarios and valuation | Aggregate deterministically |

The supplied HMDA NY/NJ file is useful only for origination-population and fairness diagnostics. It
does not contain monthly servicing outcomes and cannot replace Freddie/Fannie performance data.
FUNSD, DocVQA, EDGAR, CFPB complaint narratives, ISO 20022, M5, SEC statements, and Instacart are not
used in this mortgage prepayment framework.

See [docs/data_download.md](docs/data_download.md) and [docs/data_contract.md](docs/data_contract.md).

The Option D v2 dataset contract intentionally excludes FHFA HPI and
`estimated_current_ltv`. Historical HPI investigation evidence is retained under `governance/`, but
HPI is not an executable production dependency and no geographic or revised-history fallback is
permitted.

## Experiment protocol

```text
licensed/raw files
       │
       ▼
fail-closed adapter ──► canonical loan-month contract
       │
       ▼
point-in-time features + first-event labels
       │
       ├── train ─────────────► fit PSA / linear / challenger
       ├── >12-month embargo
       ├── calibration ───────► temperature scaling + baseline selection
       ├── >12-month embargo
       ├── hard test ─────────► MRM gate only
       ├── >12-month embargo
       └── final test ────────► read only after gate passes
```

The strongest of the predeclared PSA and linear models is selected on calibration data before the
hard test is read. Challenger promotion requires sample/event sufficiency, Brier improvement,
loan-cluster bootstrap non-inferiority, prepayment and credit calibration non-regression, aligned
per-slice non-regression, and coherent probabilities. If promotion fails, reference-pool valuation
uses the selected baseline rather than the rejected challenger.

Full details: [docs/experiment_protocol.md](docs/experiment_protocol.md).

## Scope of claims

Allowed after successful real-data execution:

- Out-of-time prepayment discrimination and probability-quality comparison
- Calibration and worst-slice robustness with loan-cluster uncertainty
- Cross-agency transportability if a separate Fannie cohort is retained
- Reference-pool cash-flow sensitivity to competing-risk probabilities

Not allowed from this repository alone:

- Production deployment or bank-portfolio performance
- Causal effects of borrower or servicing interventions
- Actual MBS market OAS accuracy
- Performance claims derived only from the synthetic demo

Actual OAS validation would additionally require security/pool mappings, contractual fee and delay
details, and point-in-time market prices. The included valuation engine is explicitly labeled a
reference-pool scenario analysis.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest --cov
python scripts/build_release.py
twine check --strict dist/*
```

Full local release qualification creates an isolated wheel-only environment, runs the full suite
twice, and executes/reloads the installed demo three times:

```powershell
.\scripts\qualify_local.ps1
```

```bash
./scripts/qualify_local.sh
```

Detailed operational behavior and troubleshooting are documented in
[docs/operations.md](docs/operations.md), [docs/troubleshooting.md](docs/troubleshooting.md), and
[docs/release_qualification.md](docs/release_qualification.md).

The dependency-light standard-library test fallback is:

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## Publish to GitHub

After replacing any repository description or ownership metadata you want to add:

```bash
git init -b main
git add .
git commit -m "Release PrepayGuard-MRM v1.0.6"
gh repo create prepayguard-mrm --public --source . --remote origin --push
```

Review `git status --ignored` before the first commit. Raw data, generated outputs, virtual
environments, model binaries, and local credentials must remain excluded.

## Reproducibility and governance

- A run ID is derived from a versioned identity schema, package version, explicit data mode,
  configuration, and the full type-stable canonical panel fingerprint.
- Random seeds are explicit.
- Early stopping and automatic hyperparameter search are disabled.
- Generated models and reports are excluded from Git by default.
- Data licenses, source release dates, mappings, and file checksums belong in the private run record.
- Any label, split, event-code, or gate change requires independent review.

See [docs/governance.md](docs/governance.md), [SECURITY.md](SECURITY.md), and
[CONTRIBUTING.md](CONTRIBUTING.md). Release test evidence is recorded in
[VERIFICATION.md](VERIFICATION.md).

## License

Code is released under the MIT License. Source datasets retain their own terms and are not covered by
this repository's license.
