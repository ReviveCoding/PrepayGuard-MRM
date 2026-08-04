import unittest

import numpy as np
import pandas as pd

from prepayguard.data.schema import CATEGORICAL_FEATURES, MODEL_FEATURES
from prepayguard.models.calibration import TemperatureScaler
from prepayguard.models.competing import CompetingRiskModel


class ModelTests(unittest.TestCase):
    def test_temperature_scaler_returns_coherent_probabilities(self) -> None:
        probabilities = np.array([[0.75, 0.20, 0.05], [0.20, 0.70, 0.10], [0.15, 0.10, 0.75]] * 20)
        target = np.array([0, 1, 2] * 20)
        scaler = TemperatureScaler().fit(probabilities, target)
        calibrated = scaler.transform(probabilities)
        np.testing.assert_allclose(calibrated.sum(axis=1), 1.0)
        self.assertTrue(((calibrated >= 0) & (calibrated <= 1)).all())

    def test_fractional_calibration_target_is_rejected(self) -> None:
        probabilities = np.array([[0.7, 0.2, 0.1], [0.2, 0.7, 0.1]])
        with self.assertRaisesRegex(ValueError, "integer values"):
            TemperatureScaler().fit(probabilities, np.array([0.0, 1.5]))

    def test_all_missing_categorical_predictors_are_supported(self) -> None:
        frame = pd.DataFrame(
            {
                feature: ([None] * 6 if feature in CATEGORICAL_FEATURES else np.arange(1.0, 7.0))
                for feature in MODEL_FEATURES
            }
        )
        frame["target_class"] = [0, 1, 2, 0, 1, 2]
        model = CompetingRiskModel("linear", seed=1).fit(frame)
        probabilities = model.predict_proba(frame, calibrated=False)
        np.testing.assert_allclose(probabilities.sum(axis=1), 1.0)


if __name__ == "__main__":
    unittest.main()
