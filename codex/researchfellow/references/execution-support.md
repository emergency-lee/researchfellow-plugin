# Executable support and promotion criteria

Knowledge breadth is not executable breadth. Plugin 0.7.0 extended plan-driven execution
with the exact Firth, GEE and MICE combinations below; 0.8.0 adds model-free descriptive
estimators, g-computation ATT/ATC with categorical covariates, and registration of analyses
executed outside the runner; MCP 0.4.0 supplies
aggregate-informed recommendations. Read this map once per relevant implementation
version. Reassess changed paths or contrary evidence, not the entire research workflow.

## Release support map

All rows require a scientifically appropriate design and diagnostics. "Tested" describes
specific software contracts and reference cases, not blanket statistical validity,
confidence-interval coverage or journal acceptance.

| Surface | Implemented path | Limits |
|---|---|---|
| Aggregate 2×2 | Crude OR/RR and log-scale intervals | No adjustment or p-value; no RD/HR substitution. Sparse/zero-cell limitations are explicit. Individual independence and sampling remain to be justified. |
| Python individual data | Explicit logistic OR, linear mean contrast, robust Poisson RR, ordinary Cox HR | Exact declared covariates only; no implicit extra columns. Supported numeric coding/functional forms and variance are restricted by the plan validator. Repeated IDs are not an iid sample. Cox is not an absolute-risk estimator; PH/censoring suitability still needs assessment. |
| R binary logistic | Conditional OR; model-based Wald or HC0 sandwich | No ATE interpretation of a conditional OR. Finite converged fit required; ordinary glm does not apply Firth. |
| R Firth logistic | Exact `primary_method=firth_logistic`, `engine=r`, `none` or `multivariable`, `error` or `complete_case`, binary exposure/outcome, numeric covariates, conditional OR, profile-likelihood interval | Optional `logistf` (see `requirements-r-firth.txt`). Default uncertainty is `firth_profile_likelihood` only for this method. No gcomp/weights/ATE/cluster/strata/MI/time/competing/sensitivity/free formula. Wald, sandwich, bootstrap, and other variance controls are rejected, not ignored. Interval is `exp` of profile coefficient bounds, not Wald. Finite CI is not proof of fit/profile convergence. Separated but identifiable data may succeed; ordinary logistic still fails separation. |
| Python GEE logistic | Exact `primary_method=gee_logistic`, `engine=python`, `none` or `multivariable`, binary exposure/outcome, numeric covariates, mandatory `cluster_var`, `error` or `complete_case`; population-averaged logit OR | Exchangeable working correlation and empirical cluster sandwich; asymptotic cluster Wald CI. No iid fallback, weights, MI, arbitrary formula, standardized RR/RD or causal ATE claim. Missing cluster IDs, fewer than two clusters, singular/nonconverged or invalid covariance fits fail. CSV cluster labels preserve leading zeros. Always assess independent clusters; the <30 warning does not certify calibration at 30. |
| R MICE logistic | Exact `primary_method=logistic`, `engine=r`, `multivariable`, `missing_data=mice`; fully observed binary exposure/outcome and incomplete numeric covariates; conditional OR | Optional `mice`; PMM only, default m=20/maxit=10/seed=20260912. Execution bounds m2–100/maxit1–100 do not establish statistical adequacy. Pool log coefficients with Rubin variance and Barnard–Rubin degrees of freedom, then exponentiate the t interval. Failed imputations/fits or altered predictor specifications fail the run. No Firth+MI, cluster pooling, weights, categorical covariates or missing exposure/outcome. Algorithmic completion does not prove MAR or imputation-chain convergence. |
| R standardization | Logistic g-computation, RD/RR, target `ATE` (analytic cohort), `ATT` (exposed) or `ATC` (unexposed); numeric covariates plus `categorical_covariates` (factor, most frequent level as reference, ≤20 levels) | Predicts both exposure strategies over the target subset, re-selected in every bootstrap resample. Categorical coding applies to gcomp rows only; IPTW/overlap/AIPW remain ATE/overlap and reject ATT/ATC and `categorical_covariates`. Model specification, identification and full-horizon outcome observability remain study requirements. |
| Python descriptive | `proportion_difference` (Wilson per-group CI, Newcombe method 10 RD CI, log-Wald RR CI when estimable), `direct_standardization` (pooled or given weights, Wald CI from Σw²p(1−p)/n), `kitagawa_decomposition` (symmetric; rate + composition = crude difference) | Binary outcome, two groups, no covariates/weights/clusters/imputation (rejected, not ignored). Empty strata are an error, never silently dropped. Decomposition components carry no CI. Descriptive contrasts are not adjusted or causal effects. |
| External registration | `engine: external` + `external_analysis.py register`: code, test, review record and source-result hashes bound into `real_results`; judge re-hashes | Registration does not run or validate the code; it binds evidence that a test passed and an independent review said pass. Hashes show consistency, not correctness. Hard gates apply as for the runner. |
| Preview / grid | `candidate_preview.py` runs 2–4 candidate plans on generated fake data only; `spec_grid.py` declares a ≤32-spec grid before real results and reports the primary's position | Preview numbers describe fake data, never evidence. The grid shows sensitivity of the estimate to declared choices; it does not correct for multiplicity or validate the primary. |
| R weighting | IPTW Hájek RD/RR for ATE; overlap-weighted RD/RR for overlap population | No automatic matching/truncation. Positivity, armwise ESS and actual balance must be reviewed; overlap is not the original-population ATE. |
| R doubly robust | AIPW RD/RR for ATE, with augmentation | Not TMLE. Double robustness is conditional on identification and at least one correct nuisance model, not a guarantee of finite-sample performance. |
| R marginal uncertainty | iid percentile bootstrap, refitting nuisance models in each resample | Production minimum/default 2,000; any non-estimable resample blocks this release's interval. Report seed, attempted/valid/failed repetitions and check tail stability. No clustered bootstrap, MI pooling or universal coverage claim. Low-rep test mode is prohibited for real results. |
| Missingness | Explicit error or complete-case path, with original/analyzed/excluded N | Complete-case analysis changes the analytic population and may bias estimates; no implicit MICE. |
| QC/profile | Strict binary parser; group events/non-events, independent-N information, candidate df, clusters, follow-up and ESS | Row counts are not independent participants. Candidate df assumes stated coding; profile diagnostics do not automatically establish model adequacy. Query/disclosure safeguards remain mandatory. |
| MCP advisor | Uses aggregate cohort information and target to return a recommendation, alternatives, constraints and diagnostics | Scientific advice only; local support is `requires_local_validation`. Sparse information includes non-events for binary outcomes. A horizon beyond median follow-up alone is not proof of no support. |
| Result/claim binding | Completed real-mode run, source cells, run/plan/data/code hashes, exact numerical rendering | Table mention alone is not verification. Hashes check consistency, not authenticity; numeric agreement does not establish causal support, disclosure safety or correct science. |
| Checklists | Expanded STROBE/RECORD and TRIPOD+AI item mappings with section-aware screens | Machine paraphrases/keyword availability, not full official compliance certification. Inspect substantive content and current journal requirements. |
| State/decision | Registered `analysis_plan`/`knowledge_assessment`, downstream invalidation, result provenance checks and post-result amendment checks | Host applies the read-only judge's proposed state changes and records audit. Missing/unresolvable provenance is not verified. Historical/imported results remain separately identified, not silently upgraded. |

### Explicitly outside this executable release

MICE/pooling outside the exact ordinary-logistic numeric-covariate PMM row above; matching;
exact logistic regression; Firth outside the four `firth_logistic` matrix rows above; conditional logistic;
GEE outside the exchangeable binomial/logit row above, mixed models and calibrated few-cluster inference; time-varying Cox/MSM; competing-risk
Fine–Gray/cause-specific/CIF or RMST combinations; TMLE; longitudinal g-methods;
instrumental variables, regression discontinuity, difference-in-differences/interrupted
time series; mediation; Bayesian/hierarchical/joint/multistate models; prediction
training/calibration/validation pipelines; diagnostic-accuracy and evidence-synthesis
engines; automated sensitivity/E-values and multiplicity procedures.

The knowledge packs can guide their selection and specification. Running them requires
additional implementation and exact-combination validation. Do not silently replace
their estimand with an available method or present emitted candidate code as results.
In particular, the legacy `_fit_cox_time_varying()` helper in `analysis_runner.py`
does not establish release support: the accepted plan contract forbids `time_varying`,
and the configured fitting route uses ordinary Cox. Cite a reachable, accepted and
tested configuration, not the mere presence of an imported class or helper function.
Table/figure and Methods/Discussion guidance is a host contract; this release does not
add a universally validated publication-graphics or manuscript generator.

## Local runtime and execution

Use `~/.researchfellow/venv/bin/python` when installed. A compatible Python 3.10–3.13
can create that environment via `scripts/setup_runtime.py --python <interpreter>`;
`--r-library ~/.researchfellow/r-library` installs listed R packages into a user-local
library. Pass `R_LIBS_USER` explicitly for R runs. Never install into global Python,
modify R startup files, or infer telemetry consent from installing dependencies.
`logistf` is optional and is not part of that core R list. For the exact
`firth_logistic` rows only:

```
Rscript -e 'lib <- path.expand("~/.researchfellow/r-library"); dir.create(lib, recursive=TRUE, showWarnings=FALSE); install.packages("logistf", lib=lib, repos="https://cloud.r-project.org")'
```

`logistf` 1.26.1 imports mice, mgcv, formula.tools and Matrix (GPL). MICE execution
requires the explicit plan combination above; dependency installation alone never
selects imputation. `requirements-r-mi.txt` lists the optional `mice` package
(reviewed with 3.19.0). Install it into the same scoped R library if needed.
Candidate script emission is not execution.

Run `env_check.py` using the selected interpreter. Dependency readiness is not gate
approval or validation of every method. Preserve package versions in each run.
Before real execution, record the selected plan at
`research/10_analysis/analysis-plan.json`, check decisions and the three existing hard
gates, and run `analysis_runner.py --mode real --project-dir research --data-path <local>
--plan-path research/10_analysis/analysis-plan.json`. Rehearsal uses the same plan-driven
fit but writes only watermarked rehearsal artifacts.

Successful results carry `execution_status=complete`, `analysis_spec`, `provenance`
and `result_cells`. Plan/data hashes are raw file SHA-256; the result hash is canonical
JSON excluding its own hash field; code hash covers actual implementation files.
Local source paths are provenance for local checking, not permission to transmit paths
or data remotely. Automatic state binding requires the source file inside the research
project tree; use the authorized material-intake path, or report external provenance as
not checked rather than verified. Preserve prior valid output on a failed run; never
call it a new run.

## To promote an exact configuration

1. Match actual coding, formula/df, target, missingness, dependence, censoring and
   uncertainty to the scientific specification. Unknown/ignored options are failures.
2. Execute disclosure-safe reference cases with independent expected answers.
   Verify the feature claimed: adjustment, counterfactual predictions, augmentation,
   weighting or pooling, not merely successful package invocation.
3. Exercise relevant non-estimable and failure cases: separation, zero cells, missingness,
   inadequate support, repeated IDs, convergence and unsupported options. No plausible
   substitute estimates on failure.
4. Verify uncertainty and dependence, not coefficients alone. New high-risk combinations
   need justified simulation of bias, interval coverage and Monte Carlo error.
   A single null-effect reference case does not establish those properties.
5. Retain code/config/environment/run identity, diagnostics and exclusion accounting;
   reconcile analysis population with QC and assess assumptions not automatically tested.
6. Bind actual cells to affected claims; verify rendered tables/graphs and Methods.
   Recompute only dependent outputs after a change, preserving unaffected decisions.

Custom analyses still require the existing gate/decision checks before real fitting.
If a route is unsupported, finish its scientific plan and empty outputs, explain the
boundary once, and offer implementation/validation or a justified alternative. Continue
independent literature/manuscript structure work without fabricating verified Results.
