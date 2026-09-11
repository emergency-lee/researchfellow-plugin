# Causal inference and quasi-experimental methods

Read for causal treatment/exposure questions, not every association model. Use
[design-and-evidence.md](design-and-evidence.md) to align eligibility, strategies and time
zero, and [cohort-information.md](cohort-information.md) for information and support.
All cards inherit the decision/implementation contract. None is a default causal license.

## Identification before estimation

Specify target population and strategies, follow-up, outcome and contrast (ATE, ATT,
overlap-population effect or another explicit target). Assess consistency/well-defined
interventions, exchangeability, positivity, interference and measurement/selection.
Explain which assumptions cannot be established from observed data. “All available
covariates” is not a causal adjustment set. Avoid mediators/colliders for a total effect.
Use clinically meaningful pre-exposure predictors and flexible terms where supported.

An active-comparator new-user design may improve comparability but cannot remove all
confounding by indication. A target-trial table should compare the ideal trial with the
actual emulation, including deviations and their likely consequences. For nonmanipulable
exposures, define the contrast carefully; not every association supports an intervention.

## Baseline treatment strategies

| Conditions / target | Candidate and rationale | Diagnostics, unsuitable conditions and fallback | Report and interpret |
|---|---|---|---|
| Conditional association or effect under a justified outcome model | Multivariable regression | Functional form, sparse information, measured confounding and interpretation. Covariate adjustment is not automatic identification. | Formula/roles, conditional contrast and CI; don't call conditional OR a marginal effect |
| Marginal risks/means over a specified population | G-computation/standardization: fit outcome model, predict each strategy for each target member, average and contrast | Outcome-model misspecification/extrapolation and unsupported covariate regions. Variance must include fitted-model uncertainty; use appropriate influence/delta/resampling methods. | Target distribution, both standardized outcomes, RD/RR/mean contrast and CI |
| Comparable treated/control sets for ATT or another explicitly specified target | PS matching (or suitable exact/coarsened matching) | Define distance, caliper scale, ratio, replacement, match order and estimand. Assess common support, balance, unmatched N and matched-set inference. Arbitrary row bootstrap can be invalid for some nonsmooth matching estimators. | Original/matched N, discarded population, pre/post balance, estimator and design-compatible variance |
| Adequate overlap for a population-average effect | IPTW for declared ATE/ATT; specify stabilized treatment and, if needed, censoring weights | Weight distributions, armwise ESS, joint positivity and balance; inspect PS model complexity and extreme strata. Stabilization is not a positivity cure. Truncation trades bias/variance; restriction can change target and needs C confirmation. | Weight formulas/numerators, target, truncation, diagnostics and compatible uncertainty |
| A scientifically acceptable overlap population with poor tails | Overlap weighting or related balancing weights | Define the overlap target, not ATE; examine meaningful retained population and event support. A small effective population can remain uninformative. | Target definition, balance/ESS and clinical differences from source population |
| Both exposure and outcome models justified; marginal target | AIPW or TMLE with specified nuisance estimation | Double robustness requires identification and regularity; consistent point estimation if a required nuisance model is correct does not guarantee good finite-sample intervals. With flexible ML consider cross-fitting, nuisance error-rate conditions, overlap and influence-function stability. | Outcome/exposure nuisance models, folds/tuning, target update where used, estimator, variance, weight/support diagnostics |
| PS subclassification requested | Prespecified/justified strata and within-stratum contrasts combined for target | Residual imbalance and sparse strata remain; five/ten strata is not universally sufficient. | Stratum construction, composition, weighting of contrasts and uncertainty |

Do not select among these by smallest p-value. “Doubly robust” must actually include
the augmentation/targeting step; weighting an exposure-only GLM is not AIPW or TMLE.
For nonbinary/continuous exposures inspect generalized positivity and specify a dose,
shift or stochastic intervention; binary PS recipes do not automatically apply.

## Longitudinal strategies and treatment-confounder feedback

Required facts: decision intervals, treatment history, covariate history measured before
each treatment, eligibility/re-entry, outcome/censoring times, strategy adherence and
positivity at each history. If prior treatment changes a later confounder, conventional
adjustment for that later value may not identify a total effect.

| Route | When useful | Assumptions, diagnostics and outputs |
|---|---|---|
| Marginal structural model (MSM) using sequential IPTW/IPCW | Marginal effects of treatment histories/dynamic strategies with measured time-varying confounding | Specify numerator/denominator models by time and ordering; assess sequential exchangeability/positivity, cumulative weight tails and ESS over time. Fit the target MSM with compatible person/cluster variance; report strategy risks/contrasts, not just weights. |
| Parametric longitudinal g-formula | Explicit simulation of covariate/outcome histories under strategies | Models for the necessary history processes, censoring and competing events; consistency/sequential identification and model specification. Compare simulated natural-course data with observed summaries; report Monte Carlo error and structural/model sensitivity. |
| G-estimation of structural nested models | A clearly defined structural effect and treatment-assignment model with adequate expertise/support | Define the structural model, estimating equations, identification and uncertainty; not an interchangeable synonym for g-computation. Inspect model/positivity and estimator convergence. |
| Clone–censor–weight emulation | Strategies compatible with a person at baseline, e.g. initiation within a grace period | Clone eligible persons into compatible strategies, artificially censor on deviation and weight for induced selection. Account for shared persons/clones and estimated weights. Check adherence probabilities and strategy-specific support; no cloning-based inflation of N. |

Failure of sequential positivity or absence of an essential confounder cannot be repaired
by a more complex algorithm alone. Offer a changed strategy/population, additional data,
bounded sensitivity analysis or association framing, with investigator confirmation.
An association fallback must itself be estimable with adequate support; perfectly aliased
site/treatment or absent comparison strata are not fixed by renaming a coefficient.
For strategy-specific competing-risk probabilities, apply the survival pack's distinction
between descriptive CIF and identified adjusted/weighted causal CIF. A strategy emulation
plus an ordinary unadjusted CIF does not complete the causal analysis.

## Quasi-experimental identification

The assignment mechanism is the primary justification. More sophisticated regression
cannot establish a design's identifying assumptions.

| Design / required facts | Candidate | Checks, contraindications and fallback | Outputs / Methods |
|---|---|---|---|
| Clear intervention time; sufficient pre/post repeated periods; stable outcome capture | Interrupted time series (segmented regression); controlled ITS when a credible series exists | Baseline trend, seasonality, serial correlation, lag/ramp, concurrent policies and denominator changes. Two pre/post means are not ITS. Few periods limit estimation; no universal minimum count. | Level/slope changes and uncertainty, counterfactual trajectory, time granularity, autocorrelation/seasonal specification |
| Treated and credible comparison groups over time | Difference-in-differences / event study | Parallel untreated trends, no anticipation, no spillover, composition stability and treatment timing. Pretrend nonsignificance does not prove parallel trends. With staggered adoption/heterogeneous effects avoid naive two-way-fixed-effects interpretation; use justified group-time/cohort-specific estimators. Cluster at assignment/dependence level. | Estimand and aggregation weights, event-time effects/CI, preperiod diagnostics, comparison-group definition |
| One/few treated units; credible untreated donor pool and long preperiod | Synthetic control or a justified augmented variant | Good prefit and donor support, no spillover/contamination or competing shock, postperiod stability. Placebo/permutation inference needs a defensible comparison design; rank p-values from very few units have limited resolution. | Donor weights, prefit, treated/control trajectories, placebo/sensitivity analyses and target unit scope |
| Treatment changes at a running-variable cutoff | Sharp/fuzzy regression discontinuity with local estimand | No manipulation/sorting that undermines continuity, covariate continuity, bandwidth and functional-form sensitivity; discrete scores/mass points require appropriate inference. Avoid global high-order polynomials. | Local effect/CI, cutoff, bandwidth, kernel, bias correction, assignment compliance and support plot |
| Credible instrument affecting treatment but not outcome except via treatment | IV/2SLS for appropriate continuous structural model; suitable nonlinear/structural alternative for other outcomes | Relevance, independence, exclusion, monotonicity for LATE; weak instruments need robust inference. Institutional preference is not automatically valid. Ordinary two-stage predictor substitution is generally not a valid nonlinear IV estimator. | First stage/strength, weak-IV assessment, target (often local/complier), structural model and assumption sensitivity |

For self-controlled case series/case-crossover, require an episodic exposure and event
process suited to within-person comparisons, defined risk/control windows and control of
time trends. Check event-dependent exposure/observation, carryover, and transient indication.
Time-invariant confounding is controlled by design, time-varying confounding is not.

## Mediation and effect heterogeneity

Mediation needs a mediator measured after exposure and before outcome, a defensible causal
graph, direct/indirect estimands, exposure–mediator interaction handling, and assumptions
on mediator–outcome confounding. Natural effects require stronger cross-world assumptions;
exposure-induced mediator–outcome confounding can invalidate ordinary regression mediation.
Consider well-defined interventional effects if appropriate. Do not label coefficient
attenuation or “percentage explained” a proven mechanism. Use suitable uncertainty and
sensitivity analysis. Causal forests/uplift/individualized effects need overlap, honest
sample splitting and validation of policy/heterogeneity targets; individual effects are
not directly observed ground truth. See prediction pack for leakage/resampling rules.

## Reporting and revisit triggers

Report causal target, assignment/observation process, assumptions, full estimator including
weights/nuisance models, diagnostics, precision and sensitivity. Say “estimated effect
under [assumptions]” when justified; otherwise use association. Keep unsupported assumptions
and likely bias direction (or why unknowable) in Discussion. New comparator, time zero,
confounder timing, overlap/weight failure, concurrent policy or treatment history requires
revisiting the design and affected results, not merely adding a limitations sentence.
