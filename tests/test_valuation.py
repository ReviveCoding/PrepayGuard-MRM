import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

from prepayguard.config import load_config
from prepayguard.valuation import present_value, project_cashflows, solve_oas, valuation_summary


class ValuationTests(unittest.TestCase):
    def setUp(self) -> None:
        config = load_config(Path(__file__).parents[1] / "configs" / "demo.yaml")
        self.config = replace(config.valuation, market_price=95.0)

    def test_cashflows_amortize_and_pv_decreases_with_rate(self) -> None:
        flows = project_cashflows(self.config, 0.12, 0.01)
        self.assertGreater(len(flows), 12)
        self.assertLessEqual(flows[-1]["ending_balance"], flows[0]["beginning_balance"])
        self.assertGreater(present_value(flows, 0.03), present_value(flows, 0.08))

    def test_oas_reprices_target(self) -> None:
        flows = project_cashflows(self.config, 0.10, 0.01)
        oas = solve_oas(flows, self.config)
        target = self.config.market_price / 100 * self.config.pool_balance
        self.assertAlmostEqual(
            present_value(flows, self.config.base_curve_rate + oas), target, delta=10.0
        )

    def test_oas_search_handles_high_competing_risk_cashflows(self) -> None:
        flows = project_cashflows(self.config, 0.40, 0.20)
        oas = solve_oas(flows, self.config)
        target = self.config.market_price / 100 * self.config.pool_balance
        self.assertAlmostEqual(
            present_value(flows, self.config.base_curve_rate + oas), target, delta=10.0
        )

    def test_zero_coupon_pool_amortizes_without_division_by_zero(self) -> None:
        zero_coupon = replace(self.config, weighted_average_coupon=0.0, servicing_fee_bps=0.0)
        flows = project_cashflows(zero_coupon, 0.0, 0.0)
        self.assertEqual(len(flows), zero_coupon.remaining_term_months)
        self.assertAlmostEqual(flows[-1]["ending_balance"], 0.0, delta=0.01)
        self.assertAlmostEqual(
            sum(row["scheduled_principal"] for row in flows),
            zero_coupon.pool_balance,
            delta=0.01,
        )

    def test_nonfinite_valuation_inputs_fail_closed(self) -> None:
        with self.assertRaisesRegex(ValueError, "probabilities must be finite"):
            project_cashflows(self.config, float("nan"), 0.01)
        with self.assertRaisesRegex(ValueError, "annual_rate must be finite"):
            present_value([], float("inf"))

    def test_competing_risk_translation_preserves_twelve_month_incidence(self) -> None:
        flows = project_cashflows(self.config, 0.40, 0.20)
        exposed = flows[0]["beginning_balance"] - flows[0]["scheduled_principal"]
        monthly_prepay = flows[0]["prepayment_principal"] / exposed
        monthly_credit = flows[0]["default_balance"] / exposed
        implied_total = 1.0 - (1.0 - monthly_prepay - monthly_credit) ** 12
        self.assertAlmostEqual(implied_total, 0.60)
        self.assertAlmostEqual(monthly_prepay / (monthly_prepay + monthly_credit), 2.0 / 3.0)

    def test_certain_competing_event_probability_is_valid(self) -> None:
        flows = project_cashflows(self.config, 0.80, 0.20)
        exposed = flows[0]["beginning_balance"] - flows[0]["scheduled_principal"]
        self.assertAlmostEqual(
            flows[0]["prepayment_principal"] + flows[0]["default_balance"], exposed
        )

    def test_valuation_uses_current_balance_exposure_weights(self) -> None:
        probabilities = np.array([[0.9, 0.1, 0.0], [0.1, 0.8, 0.1]])
        result = valuation_summary(
            probabilities,
            self.config,
            np.array([9.0, 1.0]),
            probability_source="test",
        )
        self.assertAlmostEqual(result["mean_12m_prepay_probability"], 0.17)
        self.assertEqual(result["weighting"], "current_upb_exposure_weighted")


if __name__ == "__main__":
    unittest.main()
