# PrepayGuard-MRM

PrepayGuard-MRM is a leakage-resistant mortgage prepayment modeling and model-risk-validation
framework. The repository is a development codebase; it does **not** contain a validated,
production-ready, promoted, calibrated, approved, or deployable model.

The pipeline checks which inputs were available at each forecast date. Option D kept all 8,822 candidate rows and the original combined loan-to-value ratio (`original_cltv`). PMMS and LAUS met the timing requirements. The design excluded the FHFA house price index and derived estimates of current loan-to-value because the index failed the availability check. Closeout covered data and software checks only.

The authoritative project record is [PREPAYGUARD_MRM_FINAL_REPORT.md](PREPAYGUARD_MRM_FINAL_REPORT.md).

## Verified local commands

Run from the repository root with the existing Python 3.11/3.12 environment:

```powershell
.\.venv\Scripts\python.exe -m prepayguard.cli --help
.\.venv\Scripts\python.exe -m prepayguard.cli --version
.\.venv\Scripts\python.exe -m pytest -q
```

The CLI help lists the bounded public entry points. Commands that ingest licensed data, train,
score, select thresholds, calibrate, promote, or deploy were intentionally not run during closeout.

Code is MIT-licensed. Source datasets retain their own terms and are not distributed here.
