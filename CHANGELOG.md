# Changelog

## 1.1.0.dev1 - 2026-08-02

- Start the licensed real-data validation track from the qualified v1.0.6 source without changing
  the fixed model, label horizon, promotion policy, thresholds, temporal split logic, or seed.
- Add a reviewed Freddie Mac SFLLD Release 47 mapping using the July 2026 attribute names and
  voluntary-prepayment, credit-event, and administrative-censor taxonomy.
- Add a header-only `preflight-freddie` command that fails on schema drift and records SHA-256,
  byte size, observed headers, and event-code configuration for the private run manifest.
- Add regression tests for successful fingerprinting, missing configured headers, and accidental
  reuse of one file as both origination and performance input.
- Mark the candidate as development-only; v1.0.6 remains the latest qualified software release.

## 1.0.6 - 2026-07-23

- Restore binary-wheel-only compatibility with CentOS 7 and glibc 2.17 for the
  supported CPython 3.11 and 3.12 environments.
- Cap the runtime dependency metadata at the audited compatible releases:
  NumPy 2.2.6, pandas 2.3.2, scikit-learn 1.7.2, and SciPy 1.16.3.
- Align the STANDARD qualification constraints with those releases.
- Preserve the v1.0.5 source snapshot and model behavior; this repair changes
  release and dependency metadata only.
- Update the version-bound deterministic synthetic reference run ID to
  `7b48d8612e737254`; the canonical data fingerprint remains
  `3b463ea22e3188e1fc47eada174dfc9d1adae7e1079e14d798554f0e2e2a3c4c`.
- Record pre/post source identity, the resolved environment, distribution hashes,
  and repeated installed-demo observations in generated qualification evidence.
- Align release metadata with v1.0.6 and mark qualification claims as pending until
  the required runtime matrix is executed against the final source fingerprint.

All notable release changes are documented here.

## 1.0.5 - 2026-07-21

### Fixed

- Quantize synthetic original and current balances to cents and estimated current LTV to six
  decimals so the deterministic reference panel is identical across supported platforms.
- Validate normalized sdist permissions in tar metadata and use platform-appropriate assertions for
  extracted filesystem modes.
- Exclude virtual environments detected by `pyvenv.cfg` from deterministic source fingerprints,
  regardless of environment directory name.
- Replace the version-coupled source qualification report with a stable qualification protocol;
  generated evidence now carries version-specific results.

### Qualification

- Add business-unit quantization and exact cross-platform synthetic identity regressions.
- Lock the reference data fingerprint to
  `3b463ea22e3188e1fc47eada174dfc9d1adae7e1079e14d798554f0e2e2a3c4c`
  and the v1.0.5 reference run ID to `94982f8f0d9fe897`.

## 1.0.4 - 2026-07-21

### Fixed

- Select PSA versus linear baseline on calibration data instead of reusing the hard test for model
  selection and promotion.
- Require credit as well as prepayment calibration non-regression, compare aligned eligible slices,
  and fail closed when slice evaluation is unavailable.
- Use promoted final-test challenger probabilities only after promotion; otherwise value the
  reference pool with the selected hard-test baseline and record the fallback provenance.
- Separate Freddie administrative censor codes from prepayment and credit targets and exclude
  affected pre-horizon landmarks.
- Preserve opaque CSV identifiers including leading zeros and the literal `NA`, and calculate macro
  regimes over exact calendar months.
- Accept coherent competing-risk totals equal to one, validate probability shape and target domains,
  and exposure-weight reference-pool results by outstanding balance.
- Reject hidden final metrics in locked artifacts, cross-check gate and calibration-baseline
  internals, require the complete promotion-check set and valid score ranges, and deserialize the
  exact bytes that passed checksum verification.
- Bind run identity to a versioned schema, package version, explicit data mode, configuration, and
  canonical data fingerprint.
- Build the wheel from a safely extracted, normalized sdist so wheel and sdist ignore source
  permission bits; reject duplicate sdist members.
- Require fresh qualification evidence directories and make PowerShell native-command failures
  terminate immediately.
- Pin the qualification SciPy release to a build available on both supported Python 3.11 and 3.12
  rather than a Python 3.12-only resolver choice.

### Qualification

- Add minimal regressions for every corrected defect, randomized calendar-gap oracle comparisons,
  artifact mutation tests, build-mode reproducibility checks, and clean installed-package runs.

## 1.0.3 - 2026-07-21

### Fixed

- Preserve official Freddie servicing gaps while computing rolling features by exact calendar month
  and censoring event-free landmarks without complete future monthly coverage.
- Parse official `YYYYMM` dates and First Payment Date semantics, including post-modification Loan
  Age behavior and both current/prior modification flags.
- Convert official FICO/CLTV/DTI missing sentinels to missing values, accept valid high-CLTV loans,
  and fail closed on invalid disclosed DTI and original-balance values.
- Preserve competing-risk totals during annual-to-monthly hazard translation and widen the valid OAS
  root search without crossing the discount-rate domain.
- Make the cluster bootstrap estimate the documented loan-month mean and vectorize label generation.
- Reject duplicate YAML/JSON keys and enforce artifact gate, result, fingerprint, runtime, and file
  consistency before optional trusted deserialization.

### Qualification

- Expand regression coverage to 74 tests plus three config subtests.
- Add Bandit and project dependency vulnerability audits to the canonical qualification runner.
- Pin the qualification installer to a non-vulnerable pip release.

## 1.0.2 - 2026-07-20

### Fixed

- Canonicalize dates and identifiers before duplicate detection, temporal sorting, features, and
  run fingerprinting; reject intraday/tz-aware months and changing origination attributes.
- Require a full label-horizon embargo before calibration, hard test, and final test, plus complete
  final-period follow-up.
- Reject negative fail-open promotion policies, invalid seeds, malformed config sections, unknown
  Freddie modification flags, malformed code mappings, and nonpositive macro HPI.
- Handle zero-coupon pools and reject non-finite valuation inputs.
- Cross-check artifact data identity and final lock state, reject unexpected directories/symlinks,
  and require exact runtime compatibility before trusted pickle-based model loading.
- Publish canonical CSV output with an atomic no-clobber hard link to close the preflight race.
- Restrict install metadata to the tested Python 3.11-3.12 contract and type-check against the
  minimum runtime.
- Normalize source-distribution metadata so unchanged-source release builds are byte reproducible.

### Qualification

- Expand regression coverage to 54 tests plus config subtests and add installed-output collision and
  repeated-result determinism gates to the canonical qualification runner.

## 1.0.1 - 2026-07-20

### Fixed

- Publish experiment bundles from a verified sibling staging directory so readers never observe a
  partial bundle.
- Refuse non-empty output collisions and preserve an existing known-good artifact on write failure.
- Detect output collisions before schema validation, feature construction, or model fitting begins.
- Bind run IDs to the full canonical panel content and dtype fingerprint.
- Correct synthetic modification timing so `current_rate`, `modification_flag`, and
  `refi_incentive` describe the same observation month.
- Reject invalid scalar types, non-month-start dates, blank loan IDs, incoherent refinance
  incentives, and malformed artifact manifests.
- Add checksum-before-deserialization artifact verification and a global CLI `--version` option.

### Operational

- Add canonical CORE/STANDARD qualification runners, pinned GitHub Actions, CodeQL configuration,
  clean wheel installation smoke tests, qualification manifests, and release documentation.

## 1.0.0 - 2026-07-20

- Initial executable mortgage prepayment and model-risk-management framework.
