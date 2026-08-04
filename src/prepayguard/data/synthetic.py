"""Deterministic mortgage panel generator for executable examples and CI."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from prepayguard.data.schema import EVENT_CREDIT, EVENT_NONE, EVENT_PREPAY


def _sigmoid(value: float) -> float:
    return 1.0 / (1.0 + math.exp(-float(np.clip(value, -30.0, 30.0))))


def _market_state(month: pd.Timestamp) -> tuple[float, float, str, float]:
    year = month.year + (month.month - 1) / 12.0
    if year < 2019.0:
        rate = 4.45 - 0.10 * (year - 2015.0)
        unemployment = 5.3 - 0.35 * (year - 2015.0)
        regime = "normal"
        annual_hpi = 0.045
    elif year < 2020.25:
        rate = 3.95 - 0.75 * (year - 2019.0)
        unemployment = 3.7
        regime = "falling_rate"
        annual_hpi = 0.04
    elif year < 2021.5:
        rate = 3.05 - 0.30 * (year - 2020.25)
        unemployment = max(5.0, 12.0 - 5.5 * (year - 2020.25))
        regime = "pandemic"
        annual_hpi = 0.105
    elif year < 2022.25:
        rate = 2.75 + 0.35 * (year - 2021.5)
        unemployment = 4.8 - 1.1 * (year - 2021.5)
        regime = "refi_boom"
        annual_hpi = 0.12
    elif year < 2023.25:
        rate = 3.1 + 3.2 * (year - 2022.25)
        unemployment = 3.7
        regime = "rate_shock"
        annual_hpi = 0.025
    else:
        rate = 6.35 + 0.25 * math.sin((year - 2023.25) * math.pi)
        unemployment = 3.8 + 0.20 * (year - 2023.25)
        regime = "higher_for_longer"
        annual_hpi = 0.03
    return float(rate), float(unemployment), regime, float(annual_hpi)


def _scheduled_balance(original: float, annual_rate: float, term: int, age: int) -> float:
    monthly_rate = annual_rate / 1200.0
    if age >= term:
        return 0.0
    if monthly_rate <= 0:
        return max(original * (1.0 - age / term), 0.0)
    payment = original * monthly_rate / (1.0 - (1.0 + monthly_rate) ** (-term))
    balance = original * (1.0 + monthly_rate) ** age - payment * (
        ((1.0 + monthly_rate) ** age - 1.0) / monthly_rate
    )
    return float(max(balance, 0.0))


def generate_synthetic_panel(
    n_loans: int,
    start_month: str,
    end_month: str,
    seed: int,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp(start_month).to_period("M").to_timestamp()
    end = pd.Timestamp(end_month).to_period("M").to_timestamp()
    origination_months = pd.date_range(start, min(end, pd.Timestamp("2023-06-01")), freq="MS")
    states = np.array(["CA", "TX", "FL", "NY", "NJ", "IL", "WA", "GA"])
    purposes = np.array(["P", "C", "N"])
    rows: list[dict[str, object]] = []

    for index in range(n_loans):
        origination = pd.Timestamp(rng.choice(origination_months))
        original_upb = float(
            round(
                float(
                    np.clip(
                        rng.lognormal(
                            np.log(275_000),
                            0.42,
                        ),
                        55_000,
                        1_200_000,
                    )
                ),
                2,
            )
        )
        original_term = int(rng.choice([180, 240, 360], p=[0.12, 0.08, 0.80]))
        credit_score = float(np.clip(rng.normal(735, 55), 500, 850))
        original_cltv = float(np.clip(rng.normal(76, 16), 20, 125))
        original_dti = float(np.clip(rng.normal(35, 9), 5, 65))
        state = str(rng.choice(states))
        purpose = str(rng.choice(purposes, p=[0.58, 0.27, 0.15]))
        orig_market, _, _, _ = _market_state(origination)
        risk_spread = (
            0.55 + max(700 - credit_score, 0) * 0.0025 + max(original_cltv - 80, 0) * 0.008
        )
        original_rate = float(np.clip(orig_market + risk_spread + rng.normal(0, 0.22), 2.0, 10.0))
        hpi_index = 100.0
        modification = 0
        previous_rate = original_rate

        for month in pd.date_range(origination, end, freq="MS"):
            age = (month.to_period("M") - origination.to_period("M")).n
            if age > original_term:
                break
            market_rate, unemployment, regime, annual_hpi = _market_state(month)
            hpi_index *= (1.0 + annual_hpi) ** (1.0 / 12.0)
            current_upb = float(
                round(
                    _scheduled_balance(
                        original_upb,
                        original_rate,
                        original_term,
                        age,
                    ),
                    2,
                )
            )
            estimated_ltv = float(
                round(
                    100.0
                    * current_upb
                    / (original_upb / (original_cltv / 100.0) * hpi_index / 100.0),
                    6,
                )
            )
            current_rate = previous_rate
            current_modification = modification
            refi_incentive = current_rate - market_rate
            delinquency_score = (
                -4.0
                + max(660 - credit_score, 0) / 55.0
                + max(estimated_ltv - 100, 0) / 35.0
                + max(unemployment - 5.0, 0) / 2.0
                + 0.7 * current_modification
                + rng.normal(0, 0.25)
            )
            delinquency = "0"
            if delinquency_score > -1.4:
                delinquency = "1"
            if delinquency_score > -0.2:
                delinquency = "2"
            if delinquency_score > 0.8:
                delinquency = "3+"

            burnout = math.log1p(max(age - 18, 0))
            seasonality = 0.30 if month.month in {4, 5, 6, 7, 8} else 0.0
            prepay_logit = (
                -5.35
                + 1.42 * refi_incentive
                + 0.30 * (purpose == "N")
                + 0.18 * (credit_score - 700) / 50.0
                - 0.24 * max(estimated_ltv - 90, 0) / 20.0
                + 0.32 * math.sin(max(refi_incentive, 0) * 1.7)
                + seasonality
                + 0.16 * burnout
            )
            credit_logit = (
                -7.1
                + 0.72 * max(680 - credit_score, 0) / 45.0
                + 0.70 * max(estimated_ltv - 95, 0) / 25.0
                + 0.42 * max(original_dti - 40, 0) / 10.0
                + 0.55 * max(unemployment - 4.5, 0)
                + 0.80 * (delinquency != "0")
            )
            prepay_hazard = min(_sigmoid(prepay_logit), 0.28)
            credit_hazard = min(_sigmoid(credit_logit), 0.12)
            draw = rng.random()
            event = EVENT_NONE
            if age >= 3 and draw < prepay_hazard:
                event = EVENT_PREPAY
            elif age >= 3 and draw < prepay_hazard + credit_hazard:
                event = EVENT_CREDIT

            rows.append(
                {
                    "loan_id": f"SYN{index:08d}",
                    "report_month": month,
                    "origination_month": origination,
                    "current_upb": current_upb,
                    "original_upb": original_upb,
                    "current_rate": current_rate,
                    "original_rate": original_rate,
                    "market_rate": market_rate,
                    "loan_age": age,
                    "remaining_term": max(original_term - age, 0),
                    "original_term": original_term,
                    "credit_score": credit_score,
                    "original_cltv": original_cltv,
                    "original_dti": original_dti,
                    "loan_purpose": purpose,
                    "state": state,
                    "modification_flag": current_modification,
                    "delinquency_status": delinquency,
                    "estimated_current_ltv": estimated_ltv,
                    "refi_incentive": refi_incentive,
                    "unemployment_rate": unemployment,
                    "rate_regime": regime,
                    "event_type": event,
                }
            )
            if event == EVENT_NONE and modification == 0 and delinquency in {"2", "3+"}:
                modification = int(rng.random() < 0.12)
                if modification:
                    previous_rate = max(previous_rate - 0.5, 2.0)
            if event != EVENT_NONE or current_upb <= 1.0:
                break

    frame = pd.DataFrame(rows).sort_values(["loan_id", "report_month"]).reset_index(drop=True)
    return frame
