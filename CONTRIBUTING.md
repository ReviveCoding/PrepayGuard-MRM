# Contributing

1. Create a feature branch.
2. Install with `python -m pip install -e ".[dev]"`.
3. Run `ruff check .`, `pytest`, and the deterministic smoke experiment.
4. Add tests for every behavior change.
5. Do not commit licensed raw data or generated model binaries.

Changes to labels, temporal splits, event-code mappings, promotion gates, or valuation assumptions
require a corresponding update to `docs/model_card.md` and an explicit reviewer sign-off.

