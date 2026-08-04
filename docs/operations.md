# Operations

## Supported runtime

- Python 3.11 and 3.12, x86-64
- Windows 11 and Linux are the declared targets
- CPU execution is required; GPU/CUDA is neither required nor used by the current estimators
- No database, cloud service, credential, or network connection is required for the synthetic demo

Python 3.10 and 3.13+, ARM, macOS, GPU execution, containers, and distributed execution are not in
the tested support contract.

## Public entrypoints

```text
prepayguard --version
prepayguard demo
prepayguard run
prepayguard validate
prepayguard prepare-freddie
prepayguard verify-artifact
```

The package import path is `prepayguard`. Configuration remains the strict six-section YAML schema
represented by `configs/demo.yaml`.

## Pipeline contract

```text
CSV/Parquet or synthetic panel
→ canonical schema validation
→ point-in-time features
→ 12-month first-event landmarks
→ temporal train/calibration/hard/final partitions
→ PSA/linear/challenger models
→ calibration and protected evaluation
→ promotion gate
→ staged artifact publication
→ checksum/schema verification
→ optional trusted model reload
```

All runtime writes are restricted to the user-selected output path. A bundle is built in a hidden
sibling staging directory, verified, and renamed into place only when complete. A non-empty output
directory is rejected. Choose a new run directory rather than deleting an artifact under review.
Non-demo runs require an explicit `--data-mode` from `licensed_real_data`, `public_proxy_data`, or
`synthetic`; the package never infers a real-data claim from a filename.

## Artifact contract

`manifest.json` contains schema version, package version, exact Python/dependency versions, run ID,
data fingerprint, final-test lock state, exact file set, sizes, and SHA-256 checksums. Verification
cross-checks these fields against `results.json` before the optional `joblib` model load. Model
loading additionally requires exact package/runtime version equality. Because joblib uses pickle
semantics, `--load-models` must never be used on an untrusted bundle even when its internally
supplied checksum matches; the manifest supplies integrity, not external provenance.
Verified model bytes are read once, hashed, and deserialized from those exact in-memory bytes so a
path replacement cannot create a checksum-to-load race.

Release builds use `python scripts/build_release.py`. It invokes the standard PEP 517 build and then
normalizes sdist tar/gzip metadata under `SOURCE_DATE_EPOCH`, safely extracts that normalized sdist,
and builds the wheel from it. Repeated wheel and sdist builds are byte reproducible for an unchanged
source tree, including when source permission bits differ.

## Dataset injection

Private mortgage inputs are supplied only through CLI paths. Copy and review
`configs/freddie_release47.example.yaml`, then run `prepare-freddie`. Raw data and local mappings
remain outside version control. There are no environment-variable or credential fallbacks.

## Restart and resume

Training checkpoints and mid-run resume are not supported. A failed staging run is removed and the
previous published artifact is preserved. Restart deterministically with the same input/config and
a new empty output path. The run identity includes an identity-schema version, package version,
explicit data mode, canonical data fingerprint, and configuration. Identical inputs within the same
software version reproduce the same ID; material software releases intentionally receive a new ID.

## Logs and cleanup

- Experiment outputs: the path passed to `--output`
- Qualification logs: `qualification/results/`
- Build outputs: `dist/` and `build/`
- Local cleanup: remove only generated `.venv*`, `dist`, `build`, `outputs/<run>`, and
  `qualification/results` paths after confirming they are not needed
