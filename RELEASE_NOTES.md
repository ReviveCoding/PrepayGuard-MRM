# PrepayGuard-MRM 1.1.0.dev1 release notes

Version 1.1.0.dev1 starts the real-data validation track from the qualified v1.0.6 source. It is a
development candidate and does not inherit the v1.0.6 software-qualification decision.

This candidate adds a reviewed Freddie Mac SFLLD Release 47 mapping using the attribute names and
event-code taxonomy effective July 2026. It also adds `preflight-freddie`, a bounded input-contract
check that validates configured headers and records streaming SHA-256 fingerprints before the raw
files are loaded into the canonical adapter.

The fixed model specifications, promotion policy, thresholds, splits, and random seed remain
unchanged. Actual model-performance and promotion conclusions still require licensed mortgage data,
point-in-time macro inputs, a predeclared temporal protocol, and a protected real-data execution.
The unchanged synthetic data fingerprint maps to development run ID `8de58090d1dbcebb` because run
identity includes the package version.

## Preserved v1.0.6 baseline

Runtime dependency metadata is capped at the audited compatible releases: NumPy 2.2.6,
pandas 2.3.2, scikit-learn 1.7.2, and SciPy 1.16.3. The STANDARD qualification constraints use the
same direct-dependency releases so supported CPython 3.11 and 3.12 environments resolve to the
intended binary-wheel-compatible stack.

Run identity schema 2 includes the package version. Consequently, the unchanged deterministic
synthetic data fingerprint
`3b463ea22e3188e1fc47eada174dfc9d1adae7e1079e14d798554f0e2e2a3c4c` maps to the v1.0.6 run ID
`7b48d8612e737254`, rather than the v1.0.5 ID `94982f8f0d9fe897`.

Generated qualification evidence now records the pre- and post-run source fingerprint and file
count, resolved environment inventory, wheel and source-distribution sizes and SHA-256 hashes, and
the controlled observations from every installed demo. Qualification fails if the source identity
changes during the run.

The deterministic synthetic challenger remains a negative control. A software qualification PASS
does not imply model promotion or real-mortgage performance. Version-specific qualification claims
must refer to generated evidence for the final source fingerprint and required runtime matrix.
