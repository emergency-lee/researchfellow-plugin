# MICE logistic conditional OR (0.7.0)

Exact supported combination: `primary_method=logistic`, `engine=r`, `confounding_strategy=multivariable`, `missing_data=mice`, binary exposure and outcome fully observed, numeric covariates only, conditional OR, uncertainty `rubin_barnard_rubin`.

At least one covariate is required. Optional top-level `imputation` object: `{method: "pmm", m: 20, maxit: 10, seed: 20260912}`. Unknown fields are rejected. `m` is an integer 2–100, `maxit` 1–100, seed a nonnegative integer. Those ranges are execution bounds, not statistical adequacy of the imputation or of pooling.

## What this route does

Only declared analytic columns enter `mice::mice` (outcome, exposure, covariates). ID and undeclared data columns are excluded. Fully observed columns use imputation method `""`; incomplete numeric covariates use `pmm`. The predictor matrix is the declared analytic set; observed outcome and exposure may predict covariates. Outcome, exposure, and ID are never imputed.

Each of the `m` completed datasets is fit with ordinary logistic regression. Convergence, full rank, separation, and finite estimates are required. Any failed imputation or model fails the run; remaining imputations are not pooled.

Pooling is on the log odds ratio and its model variance: \(\bar Q=\mathrm{mean}(\beta)\), \(\bar U=\mathrm{mean}(\mathrm{var})\), \(B=\mathrm{sample\,var}(\beta)\), \(T=\bar U+(1+1/m)B\). Interval uses Barnard–Rubin small-sample degrees of freedom with complete-data df \(N-K\) (\(K\) includes the intercept) and a \(t\) cutoff, then exponentiates the bounds. Odds ratios and CI endpoints are not averaged. A normal cutoff is not used. Bootstrap is not substituted.

If every analytic covariate is complete, the route may repeat the complete dataset `m` times, report `no_missing_to_impute`, and keep between-imputation variance at the actual value (zero when fits are identical). It does not invent between-imputation variation.

MICE logged events that alter the predictor specification (collinear, constant, method or predictor-matrix change) fail closed. Other logged events are not silently accepted.

## Diagnostics

Results keep the public contract: primary estimate, CI, effect measure OR, `n`, events, diagnostics, `result_cells`, `software`. Additional fields report requested/attempted/successful `m`, method, seed, `maxit`, analytic \(N\) and events, covariate missing counts, pooled log OR, within/between/total variance, df, FMI when defined, per-imputation coefficient and variance, package versions, and model convergence. Completed patient rows are not returned.

Aggregate chain summaries may be present. Algorithmic completion is not MAR justification and is not proof that the imputation chains converged. Users must review.

## Rejected here

Firth+MI; `missing_data=mice` on other R methods; imputation config on a non-mice route; categorical covariates; clusters; weights; g-computation; time; competing risks; sensitivity; bootstrap or Wald/sandwich variance overrides; incomplete exposure or outcome.

This is not general multiple imputation, not clustered pooling, and not automatic missingness validation.

## Host integration

`analysis_contract.py` was not edited. Live B key sets pick up the new top-level `imputation` key. The fallback copy `_B_TOP_FALLBACK` in that module still omits it; if r_backend is not importable, the host fallback needs `imputation` added.

`skills/researchfellow/references/execution-support.md` still lists MICE as outside the executable release. Host should replace that exclusion with this exact combination and keep the limits above. Candidate script emission is not execution.
