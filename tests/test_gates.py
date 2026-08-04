import unittest

from prepayguard.config import GateConfig
from prepayguard.validation.gates import promotion_gate


class GateTests(unittest.TestCase):
    def test_gate_passes_only_when_all_checks_pass(self) -> None:
        config = GateConfig(100, 10, 5, 0.001, 0.002, 0.02, 0.03)
        baseline = {
            "rows": 200,
            "events": {"prepay": 20, "credit": 8},
            "multiclass_brier": 0.20,
            "prepay_ece": 0.04,
            "credit_ece": 0.03,
            "worst_slice_brier": 0.30,
            "slices": [{"column": "state", "value": "NJ", "multiclass_brier": 0.30}],
        }
        challenger = {
            "rows": 200,
            "events": {"prepay": 20, "credit": 8},
            "multiclass_brier": 0.18,
            "prepay_ece": 0.04,
            "credit_ece": 0.03,
            "worst_slice_brier": 0.29,
            "slices": [{"column": "state", "value": "NJ", "multiclass_brier": 0.29}],
            "coherence": {"passed": True},
        }
        result = promotion_gate(baseline, challenger, {"ci_95_upper": -0.001}, config)
        self.assertTrue(result["passed"])
        challenger["coherence"] = {"passed": False}
        self.assertFalse(
            promotion_gate(baseline, challenger, {"ci_95_upper": -0.001}, config)["passed"]
        )

    def test_credit_calibration_and_aligned_slice_regression_are_gated(self) -> None:
        config = GateConfig(1, 1, 1, 0.0, 1.0, 0.01, 0.01)
        baseline = {
            "rows": 100,
            "events": {"prepay": 10, "credit": 10},
            "multiclass_brier": 0.30,
            "prepay_ece": 0.05,
            "credit_ece": 0.01,
            "worst_slice_brier": 0.50,
            "slices": [
                {"column": "state", "value": "NJ", "multiclass_brier": 0.10},
                {"column": "state", "value": "NY", "multiclass_brier": 0.50},
            ],
        }
        challenger = {
            "rows": 100,
            "events": {"prepay": 10, "credit": 10},
            "multiclass_brier": 0.29,
            "prepay_ece": 0.05,
            "credit_ece": 0.50,
            "worst_slice_brier": 0.49,
            "slices": [
                {"column": "state", "value": "NJ", "multiclass_brier": 0.49},
                {"column": "state", "value": "NY", "multiclass_brier": 0.40},
            ],
            "coherence": {"passed": True},
        }
        result = promotion_gate(baseline, challenger, {"ci_95_upper": 0.0}, config)
        self.assertFalse(result["passed"])
        self.assertFalse(result["checks"]["credit_calibration_nonregression"])
        self.assertFalse(result["checks"]["maximum_aligned_slice_nonregression"])
        self.assertAlmostEqual(result["maximum_aligned_slice_brier_regression"], 0.39)

    def test_missing_slice_evaluation_cannot_promote(self) -> None:
        config = GateConfig(1, 1, 1, 0.0, 1.0, 1.0, 2.0)
        baseline = {
            "rows": 10,
            "events": {"prepay": 2, "credit": 2},
            "multiclass_brier": 0.4,
            "prepay_ece": 0.1,
            "credit_ece": 0.1,
            "slices": [],
        }
        challenger = {
            **baseline,
            "multiclass_brier": 0.3,
            "coherence": {"passed": True},
        }
        result = promotion_gate(baseline, challenger, {"ci_95_upper": 0.0}, config)
        self.assertFalse(result["passed"])
        self.assertFalse(result["checks"]["slice_evaluation_available"])


if __name__ == "__main__":
    unittest.main()
