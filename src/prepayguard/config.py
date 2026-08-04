"""Typed configuration with fail-fast validation."""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, TypeVar, cast

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode
from yaml.resolver import BaseResolver

T = TypeVar("T")


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate keys at every nesting level."""


def _construct_unique_mapping(
    loader: _UniqueKeySafeLoader, node: MappingNode, deep: bool = False
) -> dict[object, object]:
    loader.flatten_mapping(node)
    mapping: dict[object, object] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found an unhashable mapping key",
                key_node.start_mark,
            ) from exc
        if duplicate:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeySafeLoader.add_constructor(BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def _safe_load_unique(stream: Any) -> object:
    # The custom loader inherits SafeLoader and only replaces mapping construction
    # to reject duplicate keys; it does not enable arbitrary-object constructors.
    return yaml.load(stream, Loader=_UniqueKeySafeLoader)  # nosec B506


@dataclass(frozen=True)
class ExperimentConfig:
    name: str
    seed: int
    horizon_months: int
    bootstrap_replicates: int


@dataclass(frozen=True)
class SyntheticConfig:
    n_loans: int
    start_month: str
    end_month: str


@dataclass(frozen=True)
class SplitConfig:
    train_end: str
    calibration_start: str
    calibration_end: str
    hard_test_start: str
    hard_test_end: str
    final_test_start: str
    final_test_end: str


@dataclass(frozen=True)
class ChallengerConfig:
    learning_rate: float
    max_iter: int
    max_leaf_nodes: int
    min_samples_leaf: int
    l2_regularization: float


@dataclass(frozen=True)
class GateConfig:
    minimum_rows: int
    minimum_prepay_events: int
    minimum_credit_events: int
    minimum_brier_improvement: float
    bootstrap_noninferiority_margin: float
    maximum_ece_regression: float
    maximum_worst_slice_regression: float


@dataclass(frozen=True)
class ValuationConfig:
    pool_balance: float
    weighted_average_coupon: float
    remaining_term_months: int
    servicing_fee_bps: float
    loss_severity: float
    base_curve_rate: float
    market_price: float


@dataclass(frozen=True)
class AppConfig:
    experiment: ExperimentConfig
    synthetic: SyntheticConfig
    splits: SplitConfig
    challenger: ChallengerConfig
    gates: GateConfig
    valuation: ValuationConfig


def _construct(cls: type[T], raw: object, section: str) -> T:
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid config section {section!r}; expected a mapping")
    expected = {field.name for field in fields(cast(Any, cls))}
    missing = expected - raw.keys()
    extra = raw.keys() - expected
    if missing or extra:
        raise ValueError(
            f"Invalid config section {section!r}; missing={sorted(missing)}, extra={sorted(extra)}"
        )
    return cls(**raw)


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as handle:
        raw = _safe_load_unique(handle)
    if not isinstance(raw, dict):
        raise ValueError("Configuration root must be a mapping")
    expected_sections = {field.name for field in fields(AppConfig)}
    if set(raw) != expected_sections:
        raise ValueError(
            f"Invalid config sections; missing={sorted(expected_sections - set(raw))}, "
            f"extra={sorted(set(raw) - expected_sections)}"
        )
    config = AppConfig(
        experiment=_construct(ExperimentConfig, raw["experiment"], "experiment"),
        synthetic=_construct(SyntheticConfig, raw["synthetic"], "synthetic"),
        splits=_construct(SplitConfig, raw["splits"], "splits"),
        challenger=_construct(ChallengerConfig, raw["challenger"], "challenger"),
        gates=_construct(GateConfig, raw["gates"], "gates"),
        valuation=_construct(ValuationConfig, raw["valuation"], "valuation"),
    )
    validate_config(config)
    return config


def validate_config(config: AppConfig) -> None:
    import pandas as pd

    integer_fields: dict[str, int] = {
        "experiment.seed": config.experiment.seed,
        "experiment.horizon_months": config.experiment.horizon_months,
        "experiment.bootstrap_replicates": config.experiment.bootstrap_replicates,
        "synthetic.n_loans": config.synthetic.n_loans,
        "challenger.max_iter": config.challenger.max_iter,
        "challenger.max_leaf_nodes": config.challenger.max_leaf_nodes,
        "challenger.min_samples_leaf": config.challenger.min_samples_leaf,
        "gates.minimum_rows": config.gates.minimum_rows,
        "gates.minimum_prepay_events": config.gates.minimum_prepay_events,
        "gates.minimum_credit_events": config.gates.minimum_credit_events,
        "valuation.remaining_term_months": config.valuation.remaining_term_months,
    }
    for name, integer_value in integer_fields.items():
        if type(integer_value) is not int:
            raise ValueError(f"{name} must be an integer")
    numeric_fields: dict[str, int | float] = {
        "challenger.learning_rate": config.challenger.learning_rate,
        "challenger.l2_regularization": config.challenger.l2_regularization,
        "gates.minimum_brier_improvement": config.gates.minimum_brier_improvement,
        "gates.bootstrap_noninferiority_margin": config.gates.bootstrap_noninferiority_margin,
        "gates.maximum_ece_regression": config.gates.maximum_ece_regression,
        "gates.maximum_worst_slice_regression": config.gates.maximum_worst_slice_regression,
        "valuation.pool_balance": config.valuation.pool_balance,
        "valuation.weighted_average_coupon": config.valuation.weighted_average_coupon,
        "valuation.servicing_fee_bps": config.valuation.servicing_fee_bps,
        "valuation.loss_severity": config.valuation.loss_severity,
        "valuation.base_curve_rate": config.valuation.base_curve_rate,
        "valuation.market_price": config.valuation.market_price,
    }
    for name, numeric_value in numeric_fields.items():
        if isinstance(numeric_value, bool) or not isinstance(numeric_value, int | float):
            raise ValueError(f"{name} must be numeric")
        if not math.isfinite(float(numeric_value)):
            raise ValueError(f"{name} must be finite")
    if not isinstance(config.experiment.name, str) or not config.experiment.name.strip():
        raise ValueError("experiment.name must be a non-empty string")
    if len(config.experiment.name) > 200 or any(ord(char) < 32 for char in config.experiment.name):
        raise ValueError("experiment.name must be a single-line string of at most 200 characters")
    if config.synthetic.n_loans < 100:
        raise ValueError("synthetic.n_loans must be at least 100")
    if not 0 <= config.experiment.seed <= 2**32 - 1:
        raise ValueError("experiment.seed must be in [0, 2**32 - 1]")
    if config.experiment.horizon_months != 12:
        raise ValueError(
            "horizon_months must be exactly 12; the PSA benchmark and valuation engine "
            "are defined for 12-month event probabilities"
        )
    if config.experiment.bootstrap_replicates < 50:
        raise ValueError("bootstrap_replicates must be at least 50")
    if config.challenger.learning_rate <= 0:
        raise ValueError("challenger.learning_rate must be positive")
    if (
        min(
            config.challenger.max_iter,
            config.challenger.max_leaf_nodes,
            config.challenger.min_samples_leaf,
        )
        <= 0
    ):
        raise ValueError("Challenger iteration, leaf, and sample parameters must be positive")
    if config.challenger.l2_regularization < 0:
        raise ValueError("challenger.l2_regularization must be non-negative")
    if (
        min(
            config.gates.minimum_rows,
            config.gates.minimum_prepay_events,
            config.gates.minimum_credit_events,
        )
        <= 0
    ):
        raise ValueError("Gate minimum row and event counts must be positive")
    gate_tolerances = [
        config.gates.minimum_brier_improvement,
        config.gates.bootstrap_noninferiority_margin,
        config.gates.maximum_ece_regression,
        config.gates.maximum_worst_slice_regression,
    ]
    if any(value < 0 for value in gate_tolerances):
        raise ValueError("Gate improvement and regression tolerances must be non-negative")
    if config.gates.minimum_brier_improvement > 2:
        raise ValueError("minimum_brier_improvement cannot exceed the multiclass Brier range")
    if config.gates.bootstrap_noninferiority_margin > 2:
        raise ValueError("bootstrap_noninferiority_margin cannot exceed the Brier-difference range")
    if config.gates.maximum_ece_regression > 1:
        raise ValueError("maximum_ece_regression cannot exceed the ECE range")
    if config.gates.maximum_worst_slice_regression > 2:
        raise ValueError("maximum_worst_slice_regression cannot exceed the Brier-difference range")
    raw_dates = [
        ("synthetic.start_month", config.synthetic.start_month),
        ("splits.train_end", config.splits.train_end),
        ("splits.calibration_start", config.splits.calibration_start),
        ("splits.calibration_end", config.splits.calibration_end),
        ("splits.hard_test_start", config.splits.hard_test_start),
        ("splits.hard_test_end", config.splits.hard_test_end),
        ("splits.final_test_start", config.splits.final_test_start),
        ("splits.final_test_end", config.splits.final_test_end),
        ("synthetic.end_month", config.synthetic.end_month),
    ]
    dates: list[pd.Timestamp] = []
    for name, value in raw_dates:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a month-start date string")
        try:
            timestamp = pd.Timestamp(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a valid month-start date string") from exc
        if timestamp.tzinfo is not None or timestamp != timestamp.to_period("M").to_timestamp():
            raise ValueError(f"{name} must be a timezone-naive month-start date")
        dates.append(timestamp)
    if any(left >= right for left, right in zip(dates, dates[1:], strict=False)):
        raise ValueError("Synthetic and split dates must be strictly increasing")
    embargo_boundaries = [
        (
            "training/calibration",
            pd.Timestamp(config.splits.train_end),
            pd.Timestamp(config.splits.calibration_start),
        ),
        (
            "calibration/hard-test",
            pd.Timestamp(config.splits.calibration_end),
            pd.Timestamp(config.splits.hard_test_start),
        ),
        (
            "hard-test/final-test",
            pd.Timestamp(config.splits.hard_test_end),
            pd.Timestamp(config.splits.final_test_start),
        ),
    ]
    for name, previous_end, next_start in embargo_boundaries:
        gap = (next_start.to_period("M") - previous_end.to_period("M")).n
        if gap <= config.experiment.horizon_months:
            raise ValueError(f"{name} embargo must exceed the label horizon")
    final_followup = (
        pd.Timestamp(config.synthetic.end_month).to_period("M")
        - pd.Timestamp(config.splits.final_test_end).to_period("M")
    ).n
    if final_followup < config.experiment.horizon_months:
        raise ValueError("Synthetic end must cover the full final-test label horizon")
    if not 0.0 <= config.valuation.loss_severity <= 1.0:
        raise ValueError("loss_severity must be in [0, 1]")
    if config.valuation.pool_balance <= 0 or config.valuation.remaining_term_months <= 0:
        raise ValueError("Valuation balance and remaining term must be positive")
    if config.valuation.weighted_average_coupon < 0 or config.valuation.servicing_fee_bps < 0:
        raise ValueError("Valuation coupon and servicing fee must be non-negative")
    if config.valuation.weighted_average_coupon > 1.0:
        raise ValueError("valuation.weighted_average_coupon cannot exceed 100%")
    if config.valuation.servicing_fee_bps > 10_000:
        raise ValueError("valuation.servicing_fee_bps cannot exceed 10,000")
    if config.valuation.servicing_fee_bps / 10_000.0 > config.valuation.weighted_average_coupon:
        raise ValueError("valuation.servicing_fee_bps cannot exceed the weighted-average coupon")
    if config.valuation.market_price <= 0:
        raise ValueError("valuation.market_price must be positive")
    if config.valuation.base_curve_rate <= -0.99:
        raise ValueError("valuation.base_curve_rate must be greater than -99%")


_validate = validate_config
