# Canonical loan-month data contract

Each row is the state of one at-risk or terminating loan in one reporting month.

## Identity and time

| Field | Meaning |
|---|---|
| `loan_id` | Stable pseudonymous loan identifier |
| `report_month` | Observation month |
| `origination_month` | Origination month |
| `event_type` | `none`, `prepay`, `credit`, or administrative `censor` in this month |

## Loan state and origination attributes

`current_upb`, `original_upb`, `current_rate`, `original_rate`, `loan_age`, `remaining_term`,
`original_term`, `credit_score`, `original_cltv`, `original_dti`, `loan_purpose`, `state`,
`modification_flag`, and `delinquency_status`.

## Point-in-time macro and derived attributes

`market_rate`, `unemployment_rate`, `refi_incentive`, and `rate_regime`. The v2 Option D contract
retains `original_cltv` as an origination attribute but intentionally excludes HPI,
`estimated_property_value`, and `estimated_current_ltv`; CLTV is never converted into a property
value proxy.

Interest-rate fields use percentage points (`6.5`, not `0.065`); ratio fields carrying `ltv` or
`dti` also use percentage points. Official servicing gaps are preserved. Calendar features use true
month offsets, and an event-free landmark is retained only when every future month through its label
horizon is observed. A loan that has no terminal event must be observed through the dataset's common
cutoff month.

Dates are canonicalized before sorting and must represent timezone-naive month-start midnight.
Logically identical loan IDs and dates are checked for duplicates after canonicalization. Origination
month, original contract attributes, origination credit attributes, purpose, and property state must
remain constant within a loan; changes in `loan_age` must match elapsed calendar months.

For the Freddie adapter, `origination_month` is the stable original-loan age anchor derived as one
month before the disclosed First Payment Date. The adapter checks Freddie's reported Loan Age before
modification, then retains months since that original anchor after modification because Freddie resets
its reported Loan Age after a modification. `modification_flag` is one for both current (`Y`) and prior
(`P`) modifications.

The adapter converts the official numeric missing-value sentinels to true missing values before
validation: `9999` for credit score and `999` for original CLTV or DTI. Missing predictors remain
missing for train-fitted imputation; they are never treated as extreme measurements. Valid disclosed
CLTV values through `998` are accepted.
Known Freddie DTI values must be greater than zero and no more than `65`; values outside that
disclosed domain fail closed rather than being silently clipped.

The framework derives only backward-looking `positive_incentive_12m` and
`market_rate_change_12m`. Targets, future termination codes, future balances, and future macro data
are never model inputs.

## Event semantics

The target is the first event strictly after the landmark month and no later than the configured
horizon. A terminal-event row is not itself a prediction landmark. Event-free rows require complete
follow-up through the horizon; otherwise they are censored and excluded.

`censor` is a terminal observation boundary, not a target class. A landmark is excluded when an
administrative termination occurs before its horizon. The example Freddie mapping treats `01` as
voluntary prepayment, `02/03/09` as credit termination, and `15/16/96` as censoring; every private
mapping must still be reconciled with its exact official file release.

`credit` is a modeling category, not an assertion that all mapped liquidation outcomes have identical
economic meaning. Exact source-code mappings require documented independent review.
