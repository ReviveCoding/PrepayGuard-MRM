import unittest

import numpy as np
import pandas as pd

from prepayguard.evaluation.bootstrap import clustered_brier_difference
from prepayguard.evaluation.metrics import evaluate_probabilities, probability_coherence


class EvaluationTests(unittest.TestCase):
    def test_coherence_rejects_non_normalized_rows(self) -> None:
        result = probability_coherence(np.array([[0.5, 0.4, 0.4]]))
        self.assertFalse(result["passed"])

    def test_metrics_and_cluster_bootstrap(self) -> None:
        target = np.array([0, 1, 2, 0, 1, 2] * 20)
        frame = pd.DataFrame(
            {
                "target_class": target,
                "loan_id": [f"L{i // 3}" for i in range(len(target))],
                "rate_regime": "normal",
                "fico_band": "700-739",
                "incentive_band": "0-0.75",
                "state": "NJ",
            }
        )
        baseline = np.full((len(target), 3), 1 / 3)
        challenger = np.eye(3)[target] * 0.8 + 0.2 / 3
        metrics = evaluate_probabilities(frame, challenger)
        self.assertLess(metrics["multiclass_brier"], 0.1)
        bootstrap = clustered_brier_difference(frame, baseline, challenger, 50, 3)
        self.assertLess(bootstrap["ci_95_upper"], 0.0)

    def test_cluster_bootstrap_targets_the_loan_month_mean(self) -> None:
        frame = pd.DataFrame({"loan_id": ["LONG"] * 100 + ["SHORT"], "target_class": [0] * 101})
        baseline = np.zeros((101, 3))
        baseline[:, 0] = 1.0
        challenger = baseline.copy()
        challenger[:100] = [0.0, 1.0, 0.0]
        baseline[-1] = [0.0, 1.0, 0.0]
        challenger[-1] = [1.0, 0.0, 0.0]
        expected = (100 * 2.0 - 2.0) / 101
        result = clustered_brier_difference(frame, baseline, challenger, 100, 3)
        self.assertAlmostEqual(result["point_estimate"], expected)

    def test_fractional_targets_cannot_be_truncated_into_valid_classes(self) -> None:
        frame = pd.DataFrame({"loan_id": ["A", "B"], "target_class": [0.0, 1.5]})
        probabilities = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
        with self.assertRaisesRegex(ValueError, "integer values"):
            evaluate_probabilities(frame, probabilities, slice_columns=())
        with self.assertRaisesRegex(ValueError, "integer values"):
            clustered_brier_difference(frame, probabilities, probabilities, 10, 1)


if __name__ == "__main__":
    unittest.main()
