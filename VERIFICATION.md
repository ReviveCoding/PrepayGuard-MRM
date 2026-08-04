# Release verification

PrepayGuard-MRM 1.0.6 must not be represented as qualified solely from this source snapshot.
Authoritative version-specific results are the generated `command_results.json` files associated
with the exact final source fingerprint.

The required STANDARD matrix is:

- Windows x86-64 on CPython 3.11;
- Linux x86-64 on CPython 3.11;
- Linux x86-64 on CPython 3.12.

Each run must record the pre- and post-qualification source identity, resolved environment,
command ledger, distribution hashes, installed-wheel checks, repeated demo observations, artifact
reloads, and separate software-qualification and model-promotion outcomes. Missing platforms and
licensed-data validation remain unexecuted, not inferred.

See `docs/release_qualification.md` for the complete protocol. Generated evidence is intentionally
excluded from release source identity.
