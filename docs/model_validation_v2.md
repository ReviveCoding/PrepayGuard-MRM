# Option D v2 non-production model validation

Dataset and model decisions are separate. The Option D dataset passed its point-in-time,
provenance, row-preservation, label-reconciliation, and reproducibility gates. That result does not
qualify a model.

## Intended use and protocol

The narrow evidence-supported use is monthly one-month-ahead prepayment probability ranking for
loans from the governed 2019 origination cohort. Evidence does not establish transportability to
new loans or cohorts, operational thresholds, deployment readiness, or independently validated
calibrated probabilities.

Before consulting 2024 outcomes, `governance/model_validation_protocol_v2.json` fixed the Option D
features, histogram-gradient-boosting specification, seed 1729, preprocessing, one-month embargoes,
separate calibration-fit and calibration-evaluation windows, 200-replicate loan-clustered bootstrap,
age and Census Division subgroups, and the fresh 2024-02 through 2024-12 holdout. No model, feature,
hyperparameter, calibration-method, or threshold selection used those results.

## Results

| Evidence partition | Rows | Loans | Events | Observed | Predicted | ROC-AUC | PR-AUC | Brier | Log loss |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Calibration fit (not independent) | 364 | 73 | 2 | 0.005495 | 0.004916 | 0.5242 | 0.0585 | 0.005443 | 0.033832 |
| Calibration evaluation | 347 | 70 | 1 | 0.002882 | 0.003973 | 0.7327 | 0.0106 | 0.002894 | 0.019578 |
| Fresh final holdout | 731 | 69 | 5 | 0.006840 | 0.004366 | 0.8752 | 0.3312 | 0.006506 | 0.031060 |

The fresh loan-clustered 95% intervals are wide: ROC-AUC 0.6292–1.0000, PR-AUC 0.0525–1.0000,
Brier 0.002497–0.012321, and log loss 0.012447–0.059300. Calibration-evaluation intercept and slope
are unsupported because that partition has only one event. The fresh calibration intercept and slope
(4.8502 and 1.9888) are descriptive only and too event-sparse for qualification.

Every calibration and fresh-holdout row is in the `37+` loan-age band. The fresh events occur only
in East North Central (3), Middle Atlantic (1), and West North Central (1); the other six represented
divisions have zero events, so their rank metrics are undefined. This evidence cannot validate
early-loan-age performance or separate calendar time from seasoning.

No precision, recall, false-positive rate, confusion matrix, or threshold claim is reported because
the repository has no governed operational threshold policy.

## Decision

Model-development execution completed, but model qualification and calibration remain limited.
Promotion and deployment were not performed. Required additional evidence is a genuinely new,
governed performance period or cohort with materially more positive events, age-0–12 coverage,
independent calibration evaluation, and an approved intended-use and threshold contract if an
operational classification decision is contemplated.
