# Troubleshooting

| Symptom | Cause | Resolution |
|---|---|---|
| `Output directory is not empty` | Fail-closed collision protection | Select a new `--output` directory or archive the previous run first. |
| `Parquet input requires...` | Optional parquet engine is absent | Install `.[parquet]`, then retry. |
| `Artifact checksum mismatch` | Bundle is corrupted, incomplete, or modified | Do not load it. Restore the original artifact or rerun the experiment. |
| `Unsupported artifact schema_version` | Artifact/package contract mismatch | Install the package version that created the artifact or migrate it explicitly. |
| `Artifact runtime versions do not match` | Pickle-based model was produced by a different Python/dependency environment | Recreate the original environment exactly or rerun training; do not force deserialization. |
| `Unknown non-empty zero-balance codes` | Freddie mapping is incomplete | Review the applicable official guide and classify every code; never suppress it. |
| Missing macro coverage | Point-in-time market/HPI/unemployment rows are incomplete | Extend the reviewed macro file through all origination and performance months. |
| Promotion status is `DO_NOT_PROMOTE` | One or more predeclared statistical gates failed | Inspect the report; do not weaken gates after viewing protected results. |
| `No module named pyarrow` | Parquet optional extra is missing | Run `python -m pip install ".[parquet]"`. |
| PowerShell cannot run scripts | Process execution policy blocks local scripts | Use `Set-ExecutionPolicy -Scope Process Bypass`; do not change system-wide policy. |

For debug tracebacks, invoke the relevant Python function from a debugger. The public CLI emits a
concise error and exit code 2 for expected user/data failures; it does not hide unexpected defects.
