"""Transparent reference-pool cash-flow and OAS sensitivity engine."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.optimize import brentq

from prepayguard.config import ValuationConfig


def project_cashflows(
    config: ValuationConfig,
    annual_prepay_probability: float,
    annual_credit_probability: float,
) -> list[dict[str, float]]:
    if not math.isfinite(annual_prepay_probability) or not math.isfinite(annual_credit_probability):
        raise ValueError("Annual event probabilities must be finite")
    if annual_prepay_probability < 0 or annual_credit_probability < 0:
        raise ValueError("Annual event probabilities must be non-negative")
    if annual_prepay_probability + annual_credit_probability > 1:
        raise ValueError("Annual event probabilities must sum to no more than one")
    annual_total = annual_prepay_probability + annual_credit_probability
    if annual_total == 0.0:
        smm = 0.0
        mdp = 0.0
    else:
        monthly_total = 1.0 - (1.0 - annual_total) ** (1.0 / 12.0)
        smm = monthly_total * annual_prepay_probability / annual_total
        mdp = monthly_total * annual_credit_probability / annual_total
    balance = float(config.pool_balance)
    gross_monthly_rate = config.weighted_average_coupon / 12.0
    net_monthly_rate = (
        max(config.weighted_average_coupon - config.servicing_fee_bps / 10_000.0, 0.0) / 12.0
    )
    if gross_monthly_rate == 0.0:
        payment = balance / config.remaining_term_months
    else:
        payment = (
            balance
            * gross_monthly_rate
            / (1.0 - (1.0 + gross_monthly_rate) ** (-config.remaining_term_months))
        )
    cashflows: list[dict[str, float]] = []
    for month in range(1, config.remaining_term_months + 1):
        if balance <= 0.01:
            break
        interest = balance * net_monthly_rate
        scheduled_interest = balance * gross_monthly_rate
        scheduled_principal = min(max(payment - scheduled_interest, 0.0), balance)
        exposed = max(balance - scheduled_principal, 0.0)
        prepayment = exposed * smm
        default_balance = exposed * mdp
        recovery = default_balance * (1.0 - config.loss_severity)
        ending_balance = max(exposed - prepayment - default_balance, 0.0)
        total = interest + scheduled_principal + prepayment + recovery
        cashflows.append(
            {
                "month": float(month),
                "beginning_balance": float(balance),
                "interest": float(interest),
                "scheduled_principal": float(scheduled_principal),
                "prepayment_principal": float(prepayment),
                "default_balance": float(default_balance),
                "recovery": float(recovery),
                "total_cashflow": float(total),
                "ending_balance": float(ending_balance),
            }
        )
        balance = ending_balance
    return cashflows


def present_value(cashflows: list[dict[str, float]], annual_rate: float) -> float:
    if not math.isfinite(annual_rate):
        raise ValueError("annual_rate must be finite")
    if annual_rate <= -0.99:
        raise ValueError("annual_rate must be greater than -99%")
    monthly = (1.0 + annual_rate) ** (1.0 / 12.0) - 1.0
    return float(
        sum(row["total_cashflow"] / (1.0 + monthly) ** int(row["month"]) for row in cashflows)
    )


def solve_oas(cashflows: list[dict[str, float]], config: ValuationConfig) -> float:
    target_value = config.market_price / 100.0 * config.pool_balance

    def objective(spread: float) -> float:
        return present_value(cashflows, config.base_curve_rate + spread) - target_value

    # Search over absolute annual discount rates from -98% through 1,000%.
    # Express the bounds as spreads so valid low-rate configurations do not
    # accidentally cross present_value's -99% domain boundary.
    lower = -0.98 - config.base_curve_rate
    upper = 10.0 - config.base_curve_rate
    if objective(lower) * objective(upper) > 0:
        raise ValueError(
            "Market price does not bracket an OAS solution under configured assumptions"
        )
    return float(brentq(objective, lower, upper, xtol=1e-10))


def valuation_summary(
    probabilities: np.ndarray,
    config: ValuationConfig,
    weights: np.ndarray,
    *,
    probability_source: str,
) -> dict[str, Any]:
    probabilities = np.asarray(probabilities, dtype=float)
    weights = np.asarray(weights, dtype=float)
    if probabilities.ndim != 2 or probabilities.shape[1] != 3 or len(probabilities) == 0:
        raise ValueError("Valuation probabilities must be a non-empty n x 3 matrix")
    if weights.shape != (len(probabilities),):
        raise ValueError("Valuation weights must have one value per probability row")
    if not np.isfinite(probabilities).all() or (probabilities < 0).any():
        raise ValueError("Valuation probabilities must be finite and non-negative")
    if not np.allclose(probabilities.sum(axis=1), 1.0, atol=1e-8, rtol=0.0):
        raise ValueError("Valuation probabilities must sum to one")
    if not np.isfinite(weights).all() or (weights < 0).any() or weights.sum() <= 0:
        raise ValueError("Valuation weights must be finite, non-negative, and have positive total")
    if not isinstance(probability_source, str) or not probability_source.strip():
        raise ValueError("probability_source must be a non-empty string")
    annual_prepay = float(np.average(probabilities[:, 1], weights=weights))
    annual_credit = float(np.average(probabilities[:, 2], weights=weights))
    cashflows = project_cashflows(config, annual_prepay, annual_credit)
    oas = solve_oas(cashflows, config)
    return {
        "assumption_scope": "reference_pool_scenario_not_market_OAS_validation",
        "probability_source": probability_source,
        "weighting": "current_upb_exposure_weighted",
        "mean_12m_prepay_probability": annual_prepay,
        "mean_12m_credit_probability": annual_credit,
        "cashflow_months": len(cashflows),
        "present_value_at_base_curve": present_value(cashflows, config.base_curve_rate),
        "oas_bps": oas * 10_000.0,
        "total_projected_prepayment": float(sum(row["prepayment_principal"] for row in cashflows)),
        "total_projected_default": float(sum(row["default_balance"] for row in cashflows)),
        "ending_balance": float(cashflows[-1]["ending_balance"] if cashflows else 0.0),
    }
