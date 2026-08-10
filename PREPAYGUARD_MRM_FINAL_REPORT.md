# PrepayGuard-MRM 1.1.0.dev1 Final Report

## Executive summary

PrepayGuard-MRM 1.1.0.dev1 is a development codebase for leakage-resistant mortgage prepayment
modeling and model-risk validation. This closeout consolidates the repository's substantive
narrative into this report while retaining source, tests, configurations, machine-readable
governance evidence, and legal/repository metadata.

Only the **production-v2 dataset contract is QUALIFIED**. That status establishes its contracted
schema, point-in-time construction, provenance, row preservation, label reconciliation, and
deterministic reproducibility. It has no model-qualification implication. Current model-development
evidence is **LIMITED**; calibration evidence is **BLOCKED**; early-loan-age evidence is
**BLOCKED**; the threshold policy is **UNRESOLVED**; and promotion/deployment is **BLOCKED** and
was not executed. Nothing in this repository establishes a validated, production-ready,
deployable, promoted, calibrated, or approved model.

## Problem, scope, and intended use

The framework tests whether a fixed nonlinear challenger can improve properly scored mortgage
prepayment probabilities against predeclared baselines without temporal leakage. It supplies strict
canonical data validation, point-in-time features, first-event labels, temporal embargoes, model
evaluation, promotion gates, artifact integrity checks, and valuation utilities.

The narrow studied use is monthly one-month-ahead prepayment-probability ranking for loans in the
governed 2019 origination cohort. Evidence does not establish transportability to newly originated
loans or unseen cohorts, independently validated calibrated probabilities, threshold-based
decisions, bank-portfolio performance, security pricing, production service behavior, promotion,
or deployment. Synthetic demonstrations are negative controls and software tests, not mortgage
performance evidence.

## Repository and version provenance

- Project/version: `PrepayGuard-MRM 1.1.0.dev1`
- Closeout branch: `prepayguard-option-d-v2`
- Original main HEAD: `57d154dc9e09c3bbe44b16ac64a343524699f699`
- Audited temporal-v2 baseline: `b517a9086930a866391d5f3a7de3b218f0eeaf71`
- Audited production-v2 dataset-contract commit: `fcdd55f4bb2eaf375974a4cc03b6926da7c32ec6`
- Final closeout content commit: `984a0c3912795f5ebd39aee61999dc617db58a97`
- A narrow follow-up commit may record the content-commit SHA without amending or rewriting either
  audited commit; its identity is the Git commit containing that metadata update.

Release-history highlights retained from the former changelog are: the initial executable
framework; fail-closed artifact publication and collision checks; strict identity, schema,
temporal-embargo and data-adapter controls; protected baseline selection and promotion gating;
cross-platform deterministic synthetic identity; reproducible distribution construction; pinned
supported dependency bounds; and the 1.1.0.dev1 Release 47 Freddie input-contract preflight. These
are implementation-history statements, not current model-validation claims.

## Data sources and licensing/access boundaries

The code describes adapters or provenance for Freddie Mac Single-Family Loan-Level Dataset data,
optional Fannie Mae external validation data, Freddie Mac PMMS rates, BLS LAUS unemployment, FHFA
HPI evidence considered and rejected from Option D, Treasury inputs when valuation is in scope, and
an HMDA origination reference use. Provider terms remain controlling. Licensed/raw mortgage data,
derived panels, predictions, weights, checkpoints, and model bundles are not distributed in Git.

Freddie and Fannie loan data must be obtained by an authorized user and must not be redistributed.
Private run records should preserve provider, URL, retrieval time, release/vintage, applicable
license, reviewed field/event mappings, and raw-file checksums. HMDA lacks post-origination monthly
performance outcomes and cannot replace a servicing-performance dataset. Public HMDA fields may be
modified for privacy, and dynamic releases can change after resubmission.

No raw HMDA, Freddie Mac, CFPB, SEC/EDGAR, document-understanding, retail, advertising, payments, or
other unrelated dataset was accessed, copied, analyzed, or published in this closeout.

## Production-v2 dataset contract and QUALIFIED status

Each canonical source row represents one at-risk or terminating loan in one reporting month. Stable
identity and time fields are joined with loan state, fixed origination attributes, point-in-time
PMMS and LAUS inputs, backward-looking features, and first-event labels. Dates are canonical
timezone-naive month starts. Loan attributes must be stable, official servicing gaps are preserved,
and event-free landmarks require complete future observation through the label horizon. Targets,
future balances, future termination codes, and future macro observations are prohibited as inputs.

Option D retains all 8,822 governed candidate rows and `original_cltv`, while excluding HPI,
estimated property value, `estimated_current_ltv`, an HPI-availability indicator, and unapproved
property-value proxies. PMMS and LAUS were assessed as `QUALIFIED_POINT_IN_TIME`. FHFA HPI remained
`BLOCKED_AND_REMOVED_FROM_PRODUCTION`; no later or methodologically different HPI series was silently
substituted.

The retained qualification record, `governance/option_d_dataset_qualification_v2.json`, traces the
qualified artifact identity to 8,822 rows, a 2019-01 through 2025-08 range, SHA-256
`A539750660A82DE5F7316445FD966A8F8A40EFE21281C6FF31A9A6D0D7D9EA28`, exact row/key/label
reconciliation, absence of prohibited Option D fields, and two byte-identical deterministic
rebuilds. These facts support **only** the dataset-contract conclusion. The record explicitly gives
the model-qualification implication as `NONE`.

## Methods and system architecture

The package accepts a validated canonical CSV/Parquet panel or deterministic synthetic panel,
constructs point-in-time features and first-event landmarks, applies embargoed temporal partitions,
fits predeclared PSA/linear baselines and a histogram-gradient-boosting challenger, evaluates
probability quality, applies fail-closed gates, and publishes staged artifacts with manifests and
checksums. Untrusted pickle/joblib bundles must never be loaded merely because an internal checksum
matches; integrity is not provenance.

The v2 path is isolated under `prepayguard.temporal`. `as_of_month` is a month-start key;
`scoring_at` is the final local instant of that month; and macro records with `available_at` later
than scoring are rejected. Provenance preserves reference period, release/availability, vintage,
retrieval, series/geography and source hashes separately. Option D rebuilds market rate,
unemployment, refinance incentive, rate regime and backward-looking incentive features, plus a
deterministic JSONL lineage record.

The historical experiment design uses temporal training, calibration-fit, independent
calibration-evaluation and fresh-holdout partitions with one-month embargoes; fixed preprocessing
and seed 1729; temperature scaling; and a 200-replicate loan-clustered bootstrap. That design is
retained for auditability. Closeout did not execute training, calibration, scoring, threshold
selection, promotion, deployment, or new scientific analysis.

## Validation performed and reproducibility commands

Closeout validation is software/repository validation only. It includes parsing every retained
Python file, offline unit/synthetic tests, formatting/lint/type checks where supported, import and
CLI-help checks, secret/privacy scans, final-tree checksums, and complete reachable-Git-history
object/size and text-pattern review. Exact commands and exit codes are stored in the external
closeout audit package.

Verified user-facing commands from the repository root are:

```powershell
.\.venv\Scripts\python.exe -m prepayguard.cli --help
.\.venv\Scripts\python.exe -m prepayguard.cli --version
.\.venv\Scripts\python.exe -m pytest -q
```

The source contract also supports `demo`, `run`, `validate`, `prepare-freddie`,
`preflight-freddie`, and `verify-artifact`; those commands can write outputs or consume data, so
closeout verification is limited to help/argument discovery. Reproducing the already-audited
production-v2 artifact requires authorized private inputs and the retained temporal builders and
governance records; it was intentionally not rerun.

## Evidence matrix

| Question | Current status | Evidence and boundary |
|---|---|---|
| Production-v2 dataset contract | **QUALIFIED** | Exact Option D schema, point-in-time provenance, row/label reconciliation and deterministic rebuild evidence; no model implication. |
| Model-development evidence | **LIMITED** | Existing audited development/holdout results are event-sparse and cohort-limited; no new execution in closeout. |
| Calibration evidence | **BLOCKED** | Independent evaluation is too event-sparse to establish calibrated probabilities. |
| Early-loan-age evidence | **BLOCKED** | Calibration and fresh-holdout observations cover only the `37+` age band; age 0-12 is not validated. |
| Operational threshold policy | **UNRESOLVED** | No governed intended-use/cost/threshold contract; no precision/recall/confusion-matrix claim. |
| Promotion and deployment | **BLOCKED** | Not executed; task and evidence boundaries prohibit promotion/deployment. |

Existing development numbers remain traceable to
`governance/model_validation_protocol_v2.json`,
`governance/model_validation_results_v2.json`, and audited commit `fcdd55f...`. They are not
reproduced here as headline performance because the more important conclusion is evidentiary
insufficiency: calibration evaluation has only one event; the fresh holdout has five events; all
evaluated rows are seasoned `37+` loans; multiple geographic slices have no events; and the
threshold contract does not exist.

## Current decisions, limitations, and conditions before future promotion

The exact closeout decisions are: model evidence **LIMITED**; calibration evidence **BLOCKED**;
early-loan-age evidence **BLOCKED**; threshold policy **UNRESOLVED**; and promotion/deployment
**BLOCKED** and not executed. A software test pass, dataset-contract qualification, deterministic
build, artifact checksum, or synthetic demo must never be restated as model validation or production
readiness.

Any future promotion consideration requires authorized and licensed data; a genuinely new governed
period and/or cohort with materially more outcome events; explicit age 0-12 coverage; independent
calibration evaluation; transportability and subgroup analysis; an approved intended-use,
cost/threshold and monitoring contract; complete source/vintage provenance; reproducible locked
execution; independent review; and separate operational, security, change-management and deployment
approval. Gates, labels, features, splits, seed, thresholds, or model specifications must not be
relaxed after protected results are seen merely to obtain a pass.

## Repository contents and file-role map

| Retained area | Role |
|---|---|
| `src/prepayguard/` | Runtime library and CLI implementation. |
| `tests/` | Offline unit, synthetic and contract regressions. |
| `configs/`, `constraints/` | Minimal demo/data-source/Release 47 mappings and bounded dependency specifications. |
| `scripts/` | Release, qualification, fingerprint and deterministic v2 construction/validation tooling; real-data/model-validation scripts are retained but were not run. |
| `governance/` | Machine-readable audited provenance, dataset decisions, protocols and results that support claims and numeric traceability. |
| `.github/`, package metadata, `Makefile` | Repository automation and packaging metadata. |
| `README.md`, this report | Landing page and the sole substantive narrative report. |
| `LICENSE`, `CITATION.cff`, `SECURITY.md`, `CONTRIBUTING.md` | Legal, attribution, security and contribution metadata. |
| `configs/freddie_release47.yaml` | Reviewed Release 47 reproducibility mapping, retained because the report and adapter workflow reference it. |
| `hmda_reference_build.py` | Conservatively retained untracked as `BLOCKED_UNKNOWN`; it is a separate HMDA reference builder, not production-v2 qualification evidence. |

Generated environments, caches, coverage, builds, logs and user-selected outputs are ignored and
are not part of the retained Git tree. Raw/derived data, archives, predictions, serialized models,
weights and credentials are excluded. The obsolete untracked Release 47 `.bak` file is recorded in
the removal manifest and quarantined outside the repository with a restoration path.

## Audit trail and checksums for the final retained tree

The external closeout package contains the fail-closed preflight, before-inventory,
`classification.json`, `removal_manifest.json`, exact validation command ledger, reachable-history
hygiene findings, diff summary, publication decision, and `retained_tree_checksums.txt`. It remains
outside Git in the explicitly named sibling quarantine directory. `CHECKSUMS.sha256` authenticates
each audit artifact.

The retained-tree checksum list covers every final tracked file except this report, plus the two
explicitly retained non-ignored files; no protected/raw dataset is opened or hashed. The report's
own SHA-256 is intentionally not embedded in itself; it is recorded separately in the external
audit package and the Git commit. Final retained-tree manifest SHA-256:
`b14832eec4b948a244fcf118701a925e16212d01556d4f9947128acda28a6b83`.

Tracked removals remain recoverable from audited commit `fcdd55f4bb2eaf375974a4cc03b6926da7c32ec6`.
The quarantined backup remains recoverable from the external `files/configs/` path. No history was
amended, squashed, rebased, filtered, or force-pushed.
