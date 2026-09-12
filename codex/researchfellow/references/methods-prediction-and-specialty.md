# Prediction, diagnostic accuracy and specialty routes

This pack supplies decision boundaries, not blanket implementation support. For each route
use [knowledge-harness.md](knowledge-harness.md), the information profile and a method-specific
source/package contract. ResearchFellow's core is retrospective clinical research; trials,
synthesis and health economics below are **extension-scoping routes**, not complete
specialty workflows. Do not silently switch the user's study or claim comprehensive
specialist execution. State what additional protocol/implementation is needed.

## Clinical prediction

First specify development, external validation, updating or impact evaluation; the intended
population, prediction moment, outcome/horizon and action. Distinguish diagnosis now from
prognosis later. Predictors must be available at that moment in actual care. Outcome-driven
predictor selection is not causal confounder selection.

| Condition | Candidate | Checks / alternatives | Required outputs |
|---|---|---|---|
| Continuous outcome prediction | Linear/penalized regression or justified nonlinear learner | Residual/scale behavior, overfitting and deployment support; do not route to logistic | MAE/RMSE or other target-appropriate error, calibration, prediction uncertainty where supported |
| Binary outcome at fixed horizon | Logistic with appropriate penalization/shrinkage; compare a justified ML model when useful | Events/non-events, full candidate df, tuning optimism and class imbalance. Resampling/oversampling changes prevalence; keep evaluation representative and calibration appropriate. | AUC with CI, calibration plot/intercept/slope, Brier score and decision-relevant threshold performance |
| Censored time-to-event prediction | Cox/flexible survival, penalized survival or justified survival ML | Horizon-specific support and censoring; ordinary binary AUC can bias a censored-horizon evaluation | Time-dependent discrimination, horizon-specific calibration/Brier using suitable censoring adjustment; full model/baseline risk |
| Repeated/sites/temporal structure | Hierarchical or structure-aware model/validation | Split by patient, site or time according to intended generalization. Random row splits leak repeated records. | Performance by relevant site/time/population, clustered uncertainty and data drift |
| High dimension or flexible learner | Penalization, tuned ML and nested resampling when tuning/model selection requires it | Feature selection, imputation, scaling, cut points and tuning inside training folds; no test-set tuning. More model complexity is not evidence of clinical benefit. | Reproducible pipeline, hyperparameters/search, all evaluated models and optimism-corrected/held-out performance |

For small development samples, bootstrap optimism correction or appropriate repeated
cross-validation can use data more efficiently than a single arbitrary train/test split.
Model selection/tuning must be repeated inside resampling. Separate internal validation
from temporal/geographic external validation; one does not replace the other. Validation
outcomes may assess predictions but must not enter the predictor processing used to produce
them. Recalibration or updating creates a changed model needing separate evaluation.

Discrimination is not calibration. AUC alone does not establish useful absolute risk or
benefit. Decision-curve analysis requires clinically plausible threshold probabilities,
well-defined decisions and appropriate study sampling/censoring; show treat-all/treat-none
comparators where appropriate. Net benefit is not proof of prospective clinical impact.
Report clinically relevant subgroup calibration/performance with uncertainty; aggregate
accuracy can conceal poor transportability. Do not infer fairness from a single metric.

Retain model specification, intercept/baseline hazard where required, coefficients or
deployable model, preprocessing, missing-input behavior and version. Use **TRIPOD+AI** for
regression and ML prediction; legacy TRIPOD keyword coverage is not that checklist.

## Diagnostic accuracy and agreement

| Question / required facts | Candidate | Limits / checks | Report |
|---|---|---|---|
| Accuracy of an index test against a reference standard | Sensitivity/specificity, likelihood ratios, PPV/NPV and CIs at prespecified threshold(s) | Spectrum/prevalence, blinding, timing, reference validity, partial/differential verification, indeterminate tests and missingness. Case-control enrichment distorts predictive values without valid prevalence adjustment. | Participant flow, 2×2 cells, denominators, threshold rationale, all indeterminate/excluded results; STARD |
| Compare two tests on the same patients | Paired accuracy/ROC comparison with appropriate inference, e.g. paired DeLong when assumptions fit | Preserve pairing; ordinary independent ROC comparison is wrong. Multiple lesions/readers/visits require cluster-aware analysis. AUC superiority may not improve sensitivity at the needed specificity. | Paired differences/CI and decision-relevant operating points, reference standard and handling of repeats |
| Find a threshold | Derivation with explicit clinical loss/tradeoff and internal validation, then independent validation | An optimized Youden threshold is not automatically clinically optimal; using derivation data for final accuracy is optimistic. | Derivation vs validation performance and uncertainty; false-positive/false-negative consequences |
| Measurement agreement / reliability | Bland–Altman with appropriate repeated/heteroscedastic extension, ICC with specified model/type, weighted kappa for ordered ratings | Correlation is not agreement; kappa depends on prevalence/marginals. ICC model, single/average measure, absolute agreement/consistency change meaning. | Bias and limits of agreement with CI; ICC/kappa type and CI; clinical acceptability threshold established independently |

## Bayesian inference and sparse data

Use when prior information, hierarchical pooling, decision probabilities or small-sample
regularization serves the question. Specify likelihood, priors with units/scales, hierarchy,
estimand and clinical decision quantities. An informative prior must have defensible
provenance; weakly informative is not “no assumptions.” Check prior predictive behavior,
posterior predictive fit, chain mixing, R-hat/ESS and divergences where MCMC applies.
Inspect sensitivity to priors/model structure, especially with few events/clusters.
Report credible intervals as such, not frequentist CIs, and disclose prior-driven inference.
Convergence does not prove identifiability or adequate evidence. Read package diagnostics
for the actual inference algorithm before accepting output.

## Extension: randomized and adaptive trials

If the request is a trial, explicitly scope a trial protocol rather than reuse an
observational template unchanged. Specify randomization/stratification or clustering,
allocation, estimand/intercurrent events, analysis population, adherence/missingness,
baseline adjustment and multiplicity. Use the current applicable CONSORT/SPIRIT guidance
and ICH E9(R1) estimand framework. Cluster, crossover, stepped-wedge, noninferiority and
adaptive designs need their design-specific carryover/period/ICC/margin/operating-characteristic
assessment. Adaptive/interim decisions require prespecified error control or Bayesian
decision rules and simulation. A nonsignificant superiority result is not noninferiority.
Trial execution/randomization/regulatory compliance is not supplied by this skill.

## Extension: systematic review and meta-analysis

Agree on a review question/protocol and search/screening/risk-of-bias framework before
pooling. Use the applicable PRISMA guidance, not a short scoping search labeled systematic.
Fixed/common-effect versus random-effects follows the inferential target and heterogeneity,
not an I² threshold. Specify effect-scale compatibility, between-study variance estimator,
interval method, dependence from multiple estimates/shared controls and small-study limits.
Prediction intervals can describe heterogeneity when estimable; I² alone is insufficient.
Sparse events/zero cells, few studies and selective publication require suitable models
and sensitivity, not arbitrary continuity corrections and an automatic funnel test.
Risk-of-bias judgments and evidence certainty must not be replaced by a home-made quality
score. Network meta-analysis additionally requires a connected, clinically coherent network,
transitivity, consistency assessment and multi-arm dependence handling; treatment ranks
alone are not credible decision evidence. IPD meta-analysis needs harmonization, clustering,
within/between-study distinction and participant-data governance. No ready validated engine
or complete systematic-review workflow is claimed here.

## Extension: health economics and decision models

Define perspective, comparators, time horizon, costs, health outcomes (e.g. QALYs), discounting
and jurisdiction before choosing within-study analysis, state-transition model or patient
simulation. Check skew/zeros, joint cost–effect uncertainty, censoring and extrapolation.
Report incremental costs/effects, net benefit and uncertainty; an ICER alone can be misleading
across cost-effectiveness quadrants. Probabilistic sensitivity needs justified distributions
and correlation; structural/scenario uncertainty differs from parameter uncertainty.
Use applicable CHEERS guidance and local economic-evaluation standards. The clinical cohort
alone rarely validates long-term extrapolation or utility assumptions.

When a specialty route is selected, record the additional expert/source/implementation work,
carry unknowns forward, and offer a useful scoped protocol draft. Do not report every branch
above as an implemented, publication-ready statistical capability.
