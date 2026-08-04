# Release qualification protocol

## 1. Purpose

This document defines the stable release-qualification protocol for PrepayGuard-MRM. It does not
represent a version-specific PASS result. Version-specific operating systems, Python versions,
source fingerprints, dependency resolutions, command outcomes, metrics, and distribution hashes
must be recorded in generated qualification evidence.

## 2. Qualification identity

Every qualification run must record:

- package version and exact source fingerprint;
- source file count immediately before and after qualification;
- operating system, architecture, Python version, and executable;
- qualification profile and complete command ledger;
- resolved environment inventory;
- sdist and wheel filenames, sizes, and SHA-256 hashes;
- installed-wheel version and command-line behavior;
- repeated demo observations and artifact-reload results;
- software qualification status and model-promotion status separately.

A source change creates a new release candidate and invalidates qualification evidence associated
with the prior source fingerprint.

## 3. Required STANDARD matrix

The release-candidate matrix consists of:

- Windows x86-64 on CPython 3.11;
- Linux x86-64 on CPython 3.11;
- Linux x86-64 on CPython 3.12.

Additional hosted exact-commit CI evidence may supplement this matrix but must not be represented as
executed unless its command ledger and artifacts are available.

## 4. Mandatory STANDARD controls

Each STANDARD run must include:

1. dependency consistency and vulnerability audit;
2. formatting, lint, type, and security checks;
3. test collection and two consecutive pytest executions;
4. unittest discovery;
5. clean sdist and wheel construction;
6. strict distribution-metadata validation;
7. installation of the built wheel into an isolated environment;
8. installed version and command-line help checks;
9. three installed end-to-end demo executions;
10. exact artifact reload after every demo;
11. expected refusal to overwrite an existing output;
12. validation of the generated command ledger and evidence.

Expected rejection tests pass only when they return their documented nonzero exit code. Other
mandatory commands must return zero.

## 5. Evidence isolation

A qualification output directory must be new or empty, real, and outside trusted input paths.
Previous evidence must never be reused as current evidence. Generated evidence under
`qualification/results` is not part of release source identity.

The source fingerprint and file count must remain identical before and after qualification. Virtual
environments, build products, raw data, outputs, and generated qualification evidence must not
contaminate that fingerprint.

## 6. Distribution verification

The sdist and wheel must be built using the configured PEP 517 build backend. Metadata must pass
strict validation. The wheel must be installed normally into a clean environment and tested without
relying on the source checkout.

Distribution hashes establish byte identity only. External provenance, signing, trusted publication,
and dependency hash locking are separate release controls.

## 7. Decision semantics

Software qualification and model promotion are independent decisions.

A qualification run may pass while the evaluated challenger receives `DO_NOT_PROMOTE` or
`LOCKED_GATE_FAILED`. Such a result demonstrates enforcement of the model-control gate and must not
be rewritten as model success.

No threshold, metric, model specification, label split, or random seed may be relaxed to obtain a
passing result.

## 8. Claims boundary

Synthetic or demonstration results do not establish real mortgage-performance, production,
financial, market-price, latency, or service-reliability claims. Such claims require their own
authorized data, validation design, and evidence.

Unrelated attached datasets must not be copied into the release or used to support model claims.

## 9. Version-specific reports

The authoritative result for a run is its generated evidence, including `command_results.json`,
environment inventory, artifact hashes, and any release manifest derived from those files. A
human-readable version-specific report may be generated alongside that evidence, but it must not
change the already-qualified source tree.
