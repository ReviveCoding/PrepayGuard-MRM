# Locked experiment protocol

## Estimand

Difference in mean multiclass Brier loss between the challenger and the strongest predeclared
baseline on future loan-month landmarks. Negative values favor the challenger. Uncertainty is
estimated by resampling loans, not individual rows.

## Partitions

- Training: estimator fitting only
- Training/calibration embargo: longer than the target horizon
- Calibration: temperature fitting and selection of the predeclared PSA or linear baseline
- Calibration/hard-test embargo: longer than the target horizon
- Hard test: one promotion decision against the already selected baseline
- Hard-test/final-test embargo: longer than the target horizon
- Final test: inaccessible unless every hard-test promotion check passes and backed by a full label
  horizon of follow-up

Hyperparameters are configuration, not output from protected periods. The reference challenger uses
multinomial histogram gradient boosting with early stopping disabled.

## Primary metrics

1. Multiclass Brier score
2. Multiclass log loss
3. Prepayment ROC-AUC and average precision
4. Prepayment and credit expected calibration error
5. Every aligned eligible slice Brier, plus the worst eligible slice for reporting
6. Loan-clustered 95% bootstrap interval for Brier difference

Brier loss jointly reflects reliability and resolution; ECE and reliability slices are therefore
reported separately rather than treating Brier as a pure calibration statistic.

Baseline selection never reads the hard test. The calibration-period multiclass Brier score chooses
between PSA and the predeclared linear model, and the hard test is then used once for the promotion
gate. Missing eligible slice evaluation fails closed. Promotion also requires both prepayment and
credit ECE non-regression and a bounded maximum regression over aligned baseline/challenger slices.

## Negative results

Failure to promote is retained. The final test remains locked, and the failed checks are written to
the validation report. Changing gates, labels, features, or splits after a failed hard test creates a
new experiment and requires a new untouched final period.

Reference-pool valuation uses final-test challenger probabilities only after promotion. Otherwise it
uses the selected baseline on the hard test and identifies that fallback in the result artifact.
