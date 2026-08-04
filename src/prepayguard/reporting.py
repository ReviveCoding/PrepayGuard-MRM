"""Human-readable and machine-readable experiment reporting."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any


def _metric(value: Any) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def _comparison_row(
    label: str, key: str, baseline: dict[str, Any], challenger: dict[str, Any]
) -> str:
    return f"| {label} | {_metric(baseline[key])} | {_metric(challenger[key])} |"


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    from prepayguard.data.io import write_json_atomic

    write_json_atomic(path, payload)


def write_text_atomic(path: str | Path, text: str) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{destination.name}.",
            suffix=".tmp",
            dir=destination.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_validation_report(path: str | Path, results: dict[str, Any]) -> None:
    hard = results["hard_test"]
    baseline_name = results["selected_baseline"]
    baseline = hard[baseline_name]
    challenger = hard["challenger"]
    gate = results["promotion_gate"]
    lines = [
        "# PrepayGuard-MRM validation report",
        "",
        f"- Experiment: `{results['experiment']['name']}`",
        f"- Run ID: `{results['experiment']['run_id']}`",
        f"- Data mode: `{results['experiment']['data_mode']}`",
        f"- Promotion status: **{gate['status']}**",
        f"- Selected baseline: `{baseline_name}`",
        "",
        "## Protected hard-test results",
        "",
        "| Metric | Baseline | Challenger |",
        "|---|---:|---:|",
        _comparison_row("Multiclass Brier", "multiclass_brier", baseline, challenger),
        _comparison_row("Log loss", "log_loss", baseline, challenger),
        _comparison_row("Prepay ROC-AUC", "prepay_roc_auc", baseline, challenger),
        _comparison_row(
            "Prepay average precision", "prepay_average_precision", baseline, challenger
        ),
        _comparison_row("Prepay ECE", "prepay_ece", baseline, challenger),
        _comparison_row("Worst-slice Brier", "worst_slice_brier", baseline, challenger),
        "",
        "## Cluster bootstrap",
        "",
        f"Challenger minus baseline Brier: `{_metric(hard['bootstrap']['point_estimate'])}` "
        f"(95% cluster CI `{_metric(hard['bootstrap']['ci_95_lower'])}`, "
        f"`{_metric(hard['bootstrap']['ci_95_upper'])}`).",
        "",
        "## Promotion checks",
        "",
    ]
    lines.extend(
        f"- {'PASS' if value else 'FAIL'} — `{name}`" for name, value in gate["checks"].items()
    )
    lines.extend(
        [
            "",
            "## Final-test handling",
            "",
            f"Final test status: **{results['final_test']['status']}**.",
        ]
    )
    if results["final_test"]["status"] == "UNLOCKED_AFTER_GATE":
        final = results["final_test"]
        final_baseline = final[baseline_name]
        final_challenger = final["challenger"]
        lines.extend(
            [
                "",
                "| Metric | Baseline | Challenger |",
                "|---|---:|---:|",
                _comparison_row(
                    "Multiclass Brier", "multiclass_brier", final_baseline, final_challenger
                ),
                _comparison_row(
                    "Prepay ROC-AUC", "prepay_roc_auc", final_baseline, final_challenger
                ),
                _comparison_row("Prepay ECE", "prepay_ece", final_baseline, final_challenger),
                "",
                "These results are descriptive until reproduced on licensed Freddie data and, "
                "preferably, an untouched Fannie external-validation cohort.",
            ]
        )
    lines.extend(
        [
            "",
            "## Valuation scope",
            "",
            "The cash-flow/OAS output is a transparent reference-pool sensitivity analysis. "
            "It is not evidence of market OAS accuracy because the experiment does not contain "
            "security-level disclosures and historical transaction prices.",
            "",
            "## Limitations",
            "",
            "- Synthetic results are executable tests, not empirical mortgage-performance claims.",
            "- Licensed Freddie/Fannie raw data are intentionally excluded from the repository.",
            "- Macro joins must be point-in-time and revision-aware in a production study.",
            "- Approval requires independent review of event-code mappings and model limitations.",
            "",
        ]
    )
    write_text_atomic(path, "\n".join(lines))


def write_model_card(path: str | Path, results: dict[str, Any]) -> None:
    calibration_range = (
        f"{results['splits']['calibration_start']} to {results['splits']['calibration_end']}"
    )
    hard_range = f"{results['splits']['hard_test_start']} to {results['splits']['hard_test_end']}"
    final_range = (
        f"{results['splits']['final_test_start']} to {results['splits']['final_test_end']}"
    )
    text = f"""# Model card: PrepayGuard challenger

## Intended use

Estimate mutually exclusive 12-month probabilities of voluntary prepayment, credit termination,
or neither event for at-risk fixed-rate single-family mortgage loan-months. The model supports
research, challenger benchmarking, stress analysis, and model-risk review. It does not make lending
or borrower-level treatment decisions.

## Training and validation

- Data mode: `{results["experiment"]["data_mode"]}`
- Label horizon: `{results["experiment"]["horizon_months"]}` months
- Training ends: `{results["splits"]["train_end"]}`
- Calibration: `{calibration_range}`
- Hard test: `{hard_range}`
- Final test: `{final_range}`
- Promotion decision: `{results["promotion_gate"]["status"]}`

## Model

Histogram gradient boosting with multinomial log loss, fixed hyperparameters, missing-value-safe
preprocessing, and temperature scaling fitted only on the calibration period. Comparators are a
PSA age-ramp benchmark and multinomial logistic regression.

## Principal risks

- Selection bias and incomplete population coverage in GSE historical datasets.
- Macro-data revisions, geographic aggregation, and imperfect current-LTV estimation.
- Event-code or liquidation timing errors.
- Rate-regime drift and extrapolation outside observed refinance incentives.
- Repeated loan-month dependence; uncertainty is therefore clustered by loan.

## Prohibited claims

Synthetic-demo metrics may not be represented as performance on real loans. Reference-pool OAS
sensitivities may not be represented as market price validation. No production deployment or bank
portfolio use is claimed.
"""
    write_text_atomic(path, text)
