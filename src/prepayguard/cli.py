"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from prepayguard import __version__
from prepayguard.artifacts import verify_artifact_bundle
from prepayguard.config import load_config
from prepayguard.data.freddie import inspect_freddie_inputs, prepare_freddie_panel
from prepayguard.data.io import read_table, write_csv_atomic
from prepayguard.data.schema import validate_panel
from prepayguard.data.synthetic import generate_synthetic_panel
from prepayguard.pipeline import run_experiment


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prepayguard",
        description="Leakage-resistant mortgage prepayment model-risk framework",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser("demo", help="Run the deterministic synthetic experiment")
    demo.add_argument("--config", default=None)
    demo.add_argument("--output", default="outputs/demo")

    run = subparsers.add_parser("run", help="Run on an existing canonical CSV/Parquet panel")
    run.add_argument("--data", required=True)
    run.add_argument("--config", required=True)
    run.add_argument("--output", required=True)
    run.add_argument(
        "--data-mode",
        required=True,
        choices=("licensed_real_data", "public_proxy_data", "synthetic"),
        help="Explicit provenance label; no real-data claim is inferred by default",
    )

    validate = subparsers.add_parser("validate", help="Validate a canonical CSV/Parquet panel")
    validate.add_argument("--data", required=True)

    freddie = subparsers.add_parser(
        "prepare-freddie", help="Build a canonical CSV from user-downloaded SFLLD files"
    )
    freddie.add_argument("--origination", required=True)
    freddie.add_argument("--performance", required=True)
    freddie.add_argument("--mapping", required=True)
    freddie.add_argument("--macro", required=True)
    freddie.add_argument("--output", required=True)

    preflight = subparsers.add_parser(
        "preflight-freddie",
        help="Validate SFLLD headers and fingerprint raw inputs without loading the panel",
    )
    preflight.add_argument("--origination", required=True)
    preflight.add_argument("--performance", required=True)
    preflight.add_argument("--mapping", required=True)

    artifact = subparsers.add_parser(
        "verify-artifact", help="Verify a published experiment artifact bundle"
    )
    artifact.add_argument("--artifact", required=True)
    artifact.add_argument(
        "--load-models",
        action="store_true",
        help="Deserialize models only after checksums pass; use only for a trusted bundle",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "demo":
            config = _load_demo_config(args.config)
            panel = generate_synthetic_panel(
                config.synthetic.n_loans,
                config.synthetic.start_month,
                config.synthetic.end_month,
                config.experiment.seed,
            )
            results = run_experiment(panel, config, args.output, "synthetic")
            print(json.dumps(_summary(results), indent=2))
        elif args.command == "run":
            config = load_config(args.config)
            results = run_experiment(
                read_table(args.data), config, args.output, str(args.data_mode)
            )
            print(json.dumps(_summary(results), indent=2))
        elif args.command == "validate":
            result = validate_panel(read_table(args.data))
            print(json.dumps(result.__dict__, indent=2))
        elif args.command == "prepare-freddie":
            destination = Path(args.output)
            if destination.suffix.lower() != ".csv":
                raise ValueError("prepare-freddie output must use a .csv suffix")
            if destination.exists():
                raise ValueError(f"Output file already exists: {destination}")
            panel = prepare_freddie_panel(
                args.origination, args.performance, args.mapping, args.macro
            )
            validation = validate_panel(panel)
            write_csv_atomic(panel, destination)
            print(json.dumps(validation.__dict__, indent=2))
        elif args.command == "preflight-freddie":
            print(
                json.dumps(
                    inspect_freddie_inputs(
                        args.origination,
                        args.performance,
                        args.mapping,
                    ),
                    indent=2,
                )
            )
        elif args.command == "verify-artifact":
            print(
                json.dumps(
                    verify_artifact_bundle(args.artifact, load_models=bool(args.load_models)),
                    indent=2,
                )
            )
        else:
            raise AssertionError(args.command)
    except (ValueError, RuntimeError, OSError, UnicodeError, yaml.YAMLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


def _load_demo_config(value: str | None):
    if value is not None:
        return load_config(value)
    resource = resources.files("prepayguard").joinpath("resources/demo.yaml")
    with resources.as_file(resource) as path:
        return load_config(path)


def _summary(results: dict[str, Any]) -> dict[str, object]:
    hard = results["hard_test"]
    final = results["final_test"]
    return {
        "run_id": results["experiment"]["run_id"],
        "selected_baseline": results["selected_baseline"],
        "promotion_status": results["promotion_gate"]["status"],
        "hard_test_challenger_brier": hard["challenger"]["multiclass_brier"],
        "final_test_status": final["status"],
    }


if __name__ == "__main__":
    raise SystemExit(main())
