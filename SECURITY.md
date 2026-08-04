# Security policy

Please do not open public issues for security vulnerabilities or suspected data disclosure.
Report them privately through GitHub Security Advisories.

This repository must never contain raw Freddie Mac or Fannie Mae files, credentials, API keys,
borrower-identifiable data, or signed download URLs. Generated artifacts contain only aggregate
metrics and synthetic identifiers.

`models.joblib` uses pickle semantics. Internal SHA-256 verification detects accidental mutation but
does not establish provenance. Deserialize only an externally trusted bundle and only when the
recorded package, Python, and dependency versions exactly match the current runtime.
