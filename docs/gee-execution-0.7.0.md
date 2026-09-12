# Python GEE logistic execution — 0.7.0

Exact combination executed by `analysis_contract.validate_plan` / `execute_analysis`
with `engine=python`. Host documentation (`execution-support.md`) is not updated here.

## Combination

| Field | Allowed values |
|---|---|
| `primary_method` | `gee_logistic` |
| `engine` | `python` |
| `confounding_strategy` | `none`, `multivariable` |
| Exposure / outcome | binary (existing `binary_values` parser) |
| Covariates | numeric; required when `multivariable` |
| `cluster_var` | mandatory grouping column |
| `missing_data` | `error`, `complete_case` |
| `estimand.measure` | `OR` |
| `estimand.target` | `population_averaged` only (omitted is stored as this) |

Working correlation is fixed exchangeable. Variance is the robust empirical cluster
sandwich (`statsmodels` GEE, Binomial, Logit, `Exchangeable`, `cov_type='robust'`).
The reported interval is `exp(β ± z_{0.975} · robust SE)` on the exposure coefficient
— an asymptotic cluster Wald interval, not the model-based/naive covariance.

## Estimand

The fitted coefficient is a population-averaged logit parameter. The model integrates
within-cluster dependence and is conditional on the declared covariates. It is not a
standardized population RR or RD and not a causal ATE.

## Cluster identifiers

Cluster labels are categorical grouping IDs. Equality is preserved: non-numeric labels
are not numeric-coerced, and leading zeros in strings are not stripped. The rehearsal
and real CSV loaders apply a string dtype to the declared `cluster_var` for
`gee_logistic` only, so literals such as `01` and `1` stay distinct; other methods
keep default pandas inference. Missing cluster IDs fail even when
`missing_data=complete_case`; membership is identified before other row drops. At
least two independent clusters and within-cluster pairs are required. A declared
`id_var` must exist, be non-missing, and is recorded on `analysis_spec`. Equal
`id_var` and `cluster_var` allows repeated cluster membership. A distinct `id_var`
must be unique (nested repeated-person GEE is not in this path). The CSV loader
keeps string dtype for that identifier as well, so `01` and `1` stay distinct.

## Failures (no iid GLM fallback)

No cluster variable; one cluster; all clusters of size 1; empty exposure arm; no
outcome variation; rank-deficient design; nonconvergence; nonfinite or non-positive
sandwich variance; invalid exchangeable correlation; weights, MI, bootstrap, free
formula, sensitivity, time horizon, strata, or other Python methods with `cluster_var`.
Clustering does not bypass the existing rejection for logistic / Cox / Poisson / linear.
No silent ignored options.

## Diagnostics and limits

Results count `n_rows` and `n_clusters` separately, with cluster-size min/max,
exchangeable α, covariance type, convergence, estimating-equation / Pearson residual
summaries, exclusion counts, and analytic-row 2×2 events. Package versions are stored.

A conventional caution is flagged when `n_clusters < 30`. That cutoff is not a
guarantee at 30. Few-cluster sandwich inference is not calibrated in this release.
Do not treat a finite Wald interval as small-sample coverage.

## Files

- `skills/researchfellow/scripts/gee_backend.py` — numerical fit
- `skills/researchfellow/scripts/analysis_contract.py` — plan contract and envelope
- `tests/test_gee_backend.py` — independent sandwich / score-root oracles
