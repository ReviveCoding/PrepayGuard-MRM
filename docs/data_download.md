# Data acquisition and local layout

## Minimum empirical dataset

1. Register for Freddie Mac Clarity and download the current Standard SFLLD sample, July 2026 user
   guide, file layout, file headers, and release notes.
2. Validate the adapter on an official sample before downloading multiple vintages.
3. Begin with a deterministic loan-ID sample from several origination vintages rather than loading
   the entire historical panel into 32 GB of RAM.
4. Acquire Freddie PMMS and state-level monthly BLS LAUS unemployment with release-aware provenance,
   plus the Treasury curve when valuation is in scope. Option D does not acquire or consume HPI.
5. Retain Fannie data as a genuinely untouched external validation set.

Before parsing a cohort, validate its configured headers and record raw-file fingerprints:

```bash
prepayguard preflight-freddie \
  --origination data/raw/freddie/release_47/orig_2020Q1.txt \
  --performance data/raw/freddie/release_47/perf_2020Q1.txt \
  --mapping configs/freddie_release47.yaml \
  > data/raw/manifests/freddie_2020Q1_preflight.json
```

The preflight reads only the headers plus a streaming SHA-256 pass. It does not materialize the
loan-month panel in memory.

Recommended private layout:

```text
data/raw/
├── freddie/
│   ├── release_47/
│   ├── official_headers/
│   └── terms/
├── fannie/
├── macro/
│   ├── fred/
│   ├── bls/
│   └── treasury/
└── manifests/
```

`data/raw/*` is ignored by Git. Never override that exclusion for convenience.

## Point-in-time requirements

- Record the provider, URL, retrieval timestamp, release/vintage, license, and SHA-256.
- Do not join macro values released after a loan-month observation date in a real-time claim.
- Preserve revised and initially released macro vintages when the research question requires them.
- Fail closed when the contracted geography is unavailable; do not silently substitute another
  geography or methodology.
- Do not silently impute unknown liquidation codes; the Freddie adapter stops instead.

## Local compute

The tree model is CPU/RAM oriented; the RTX 4090 is not required. For large files, convert one source
file at a time to partitioned Parquet with DuckDB or Polars outside the reference package, then pass a
bounded canonical extract to the experiment. Avoid materializing the full historical loan-month table
in pandas.
