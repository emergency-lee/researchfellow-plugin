# Outcome models, dependence and time-to-event methods

Selection cards, not recipes. Each recommendation assumes the information/causal-role
assessment in [cohort-information.md](cohort-information.md). Apply the common decision
contract; formulas, contrasts, uncertainty and the exact software path must be specified.
Executable support is separate: [execution-support.md](execution-support.md).

## Continuous and simple group comparisons

| Target / condition | Recommend or consider | Diagnostics / unsuitable conditions / fallback | Outputs and Methods |
|---|---|---|---|
| Unadjusted independent mean difference | Welch t approach when independent observations and mean inference are appropriate; equal-variance t/ANOVA only when justified | Tail/influence and small-sample robustness matter. Normality-test p alone is not a selector. Use suitable robust/model-based inference if assumptions fail, preserving the mean target. | Group N, mean/SD, mean difference and CI; independence and variance assumption |
| Paired mean difference | Paired t or an appropriate repeated model | Assess differences, not each group's normality; preserve pairs. Signed-rank needs symmetry for a location-shift interpretation; sign test targets a different contrast. | Complete pairs, paired difference/CI, missing-pair handling |
| Ordinal/rank or stochastic superiority target | Mann–Whitney/Wilcoxon, Kruskal–Wallis, paired rank procedures when design fits | Not automatically median tests unless extra distribution-shape assumptions hold; ties and dependence change inference. For an adjusted quantile contrast use quantile regression. | Name estimand/null, ties/exact or asymptotic procedure; not just “nonparametric test” |
| Covariate-adjusted continuous mean, including follow-up with baseline value | Linear regression/ANCOVA; flexible terms for continuous predictors where supported | Residual mean structure, heteroskedasticity, leverage and clustering. Residual normality is not required for the point estimate; small-sample interval assumptions still matter. In observational baseline adjustment, causal timing/roles still govern. | Adjusted mean difference, units, target covariate distribution, functional forms and variance method |
| Nonlinear exposure relation | Restricted cubic spline or another prespecified smooth | Need information over the whole range; choose knot strategy/df without hunting p-values. Sparse tails warrant restricted interpretation. | Curve and CI with reference value and support; knots/df; joint nonlinearity/association tests if used |
| Conditional median or other quantile | Quantile regression | Quantile-specific target, sparse tails, dependent data and interval stability. It is not a mean model made robust. | Quantile contrast/CI; quantile, covariates, uncertainty/resampling unit |
| Positive right-skewed continuous outcome | Gamma GLM with log link if mean–variance relation fits; lognormal model if log-scale target/model fits | Zeros exclude ordinary Gamma/log transformation. Hurdle/two-part model needs a credible two-process mechanism; retransformation to arithmetic mean needs explicit treatment. | Mean ratio or marginal mean difference as specified; units, retransformation/two-part integration |

Correlation: Pearson for linear association, Spearman/Kendall for a rank-based association
when appropriate; inspect nonlinearity/outliers/dependence and report CI. Correlation is
not agreement, prediction performance or causal effect. Multiple measurements per patient
need a repeated-data estimand/model, not naive pooled correlation.

## Binary, ordinal, multinomial and counts

| Target / condition | Recommend or consider | Diagnostics / unsuitable conditions / fallback | Outputs and Methods |
|---|---|---|---|
| Independent 2×2 description/comparison | Event risks and RD/RR/OR as sampling permits; chi-square if expected counts support it, Fisher/exact or suitable small-sample inference when not | No universal N cutoff; sparse/zero cells challenge Wald intervals. Match test and CI to the chosen estimand. Counts alone cannot provide adjusted effects. | n/N, estimand and interval method; no invented p-value from the current runner |
| Matched binary outcomes | McNemar for discordance target; conditional logistic for matched case-control OR | Information is in discordant pairs/sets; ordinary independent tests lose the design. | Discordant counts, matched-set definition, conditional OR or paired difference as appropriate |
| Conditional OR | Logistic regression, including common outcomes | Separation, functional form, influence and information. OR is non-collapsible; adjusted/unadjusted OR differences alone are not proof of confounding. | OR/CI, reference group, full adjustment set; never call it RR |
| Marginal cohort risk, RR or RD at a defined horizon | Standardization from a suitable outcome model; modified Poisson with robust variance for RR; log-binomial if supported/convergent | Modified Poisson variance must be appropriate to independence/clustering; predictions may exceed 1. Identity-binomial can fail. Do not obtain cohort risks from ordinary case-control sampling without source information. | Both group standardized risks and relative/absolute contrast with CI; target population and variance including estimation steps |
| Sparse binary/separation | Firth/bias-reduced likelihood or explicitly justified Bayesian model | Penalization stabilizes but cannot recover absent comparison support. Prior sensitivity and outcome information still matter; profile likelihood intervals may differ from Wald. | Penalization/prior, interval method, convergence, limitations; no “small N solved” claim |
| Ordered categories | Proportional-odds ordinal model when common-slope assumption is appropriate; partial proportional odds or multinomial alternative | Check ordering, category sparsity and proportional odds; collapsing categories changes outcome meaning. | Category definitions, common versus category-specific contrasts, predicted probabilities |
| Unordered multiple categories | Multinomial model | Sparse categories, reference choice, df and convergence; prefer justified simplification if unsupported. | Category probabilities/contrasts, reference category, uncertainty |
| Counts or event rates | Poisson with offset for exposure time; negative binomial if overdispersion mechanism fits | Distinguish person-time from count covariates; check dispersion, zeros and dependence. Excess zeros alone do not establish a structural-zero mixture. Recurrent death-truncated counts need further modeling. | Rate per stated person-time unit, rate ratio/CI, offset, dispersion and follow-up rules |

## Repeated, clustered and complex-sample data

- **GEE:** population-average mean target with repeated/clustered data. Specify family/link,
  working correlation, cluster ID and variance. Ordinary sandwich inference can be poor
  with few clusters. Standard GEE missingness assumptions differ from likelihood mixed
  models; use appropriately justified weighted GEE/MI for MAR rather than claiming automatic
  MAR validity. Report marginal contrasts and small-sample correction if used.
- **Mixed models/GLMM:** conditional or cluster-specific targets and heterogeneity; specify
  random effects, covariance, levels and time structure. Check singularity, convergence,
  random-effect assumptions and cluster information. GLMM OR is not a marginal GEE OR;
  marginalize explicitly if desired. Likelihood validity under MAR depends on the specified
  model/mechanism, not the word “mixed.”
- **Cluster-robust variance:** can correct some dependence in uncertainty, not a wrong mean
  model or site-confounded exposure. Few-cluster corrections/wild bootstrap require their
  own conditions. Resample at the independent design unit, preserving strata/matching.
- **Survey analysis:** use selection weights, strata, primary sampling units and appropriate
  design-based variance. Specify finite-population corrections only if design supports
  them. Causal weights and survey weights have different purposes; combining them requires
  an explicit target population and variance strategy.

## Survival and competing risks

First define origin, event coding, at-risk entry, censoring, horizon and competing events.
Check event counts and late risk sets. Event-free survival, cause-specific hazard and
cumulative incidence answer different questions.

| Target / situation | Recommend or consider | Diagnostics / fallback | Required output / Methods |
|---|---|---|---|
| Event-free survival without competing events for that endpoint | Kaplan–Meier descriptively; log-rank for a suitable survival-curve comparison | Independent censoring assumptions, delayed entry and tails. Log-rank is not an effect size; crossing curves can reduce its usefulness. | Survival with CI, numbers at risk, time units, censoring and horizon |
| Conditional hazard association/effect under supported PH | Cox PH | Schoenfeld/time-effect and graphical assessment, influence, functional form, ties, clusters. Do not interpret HR as a risk ratio. PH failure → time-varying effects/stratification if target allows, or risk/RMST target amendment. | HR/CI, full formula, baseline time scale, PH assessment, absolute outcomes separately |
| Non-PH or interpretable time/risk target | AFT for time ratios under a suitable survival distribution; flexible parametric survival; fixed-horizon risk or RMST | Check distribution/shape and extrapolation; prespecify RMST horizon with adequate support in groups. Flexible models need sufficient events/df. | Time ratio or RMST difference in time units, horizon and CI; risk curves/contrasts for stated population |
| Competing event precludes endpoint | Aalen–Johansen/CIF for observed-world cumulative incidence; cause-specific hazards for event processes, or Fine–Gray for a subdistribution target | `1−KM` censoring competing events generally is not CIF. Cause-specific Cox is valid for its hazard; absolute CIF from hazard models requires all relevant causes. Assess PH/subdistribution assumptions. | Cause definitions, CIF and CI; cause-specific HR versus subdistribution HR explicitly labeled; neither called a risk ratio |
| Time-updated exposure/covariates | Start–stop Cox or another suitable time-dependent model | Prevent overlapping/invalid intervals and future leakage; retain person-level dependence. For treatment-confounder feedback use causal pack rather than ordinary adjustment. | Interval construction, lag, covariate updates and risk-set membership |
| Interval-censored event times | Interval-censored survival model | Do not pretend event occurred exactly on first positive test; observation times may be informative. | Inspection process, interval bounds, likelihood/model and uncertainty |

For causal strategy-specific cumulative incidence, an ordinary unadjusted Aalen–Johansen
curve is not enough to adjust confounding/induced censoring. Specify an identified
standardization or suitably weighted competing-risk estimator for those strategies,
including all relevant event processes and compatible uncertainty. Calling the target
“a world without death” does not justify censoring deaths in KM: that hypothetical
intervention needs additional identification assumptions, not merely a different label.

Nor is a baseline risk curve grouped by future `ever-treated` status a valid descriptive
strategy comparison: it retains future-selection/time-classification problems. Use
properly defined baseline/landmark populations or time-updated risk sets for any descriptive
alternative, and state the changed target rather than relabeling the flawed curve.

## Recurrent events, multistate and joint models

Choose based on whether the question is total burden, event-order-specific risk,
transitions, or association between a trajectory and an event; don't use “advanced survival”
as a single method.

- **Andersen–Gill / marginal rate models:** recurrent intensity/rate with explicit risk
  intervals, dependence assumptions and person-clustered uncertainty. Terminal death can
  be informative; treating it as benign censoring needs justification.
- **Prentice–Williams–Peterson:** event-order-specific conditional risk sets (total or gap
  time). Later strata include only people with earlier events; sparse later events limit
  estimates and the target differs from all-person burden.
- **Frailty models:** conditional dependence through a shared latent effect; specify
  frailty distribution and interpretation. It does not inherently remove confounding.
- **Multistate models:** state/transition definitions, possible paths, time scale and
  Markov/semi-Markov assumptions; delayed observation and transition-specific information.
  Report transition probabilities or state occupation at supported horizons, not only HRs.
- **Joint longitudinal–survival models:** when a measured trajectory and informative
  event/dropout are modeled together. Specify both submodels, measurement errors, link
  (current value/slope/shared effects) and assumptions. Check convergence and sensitivity
  to association structure; a joint model does not automatically identify causal effects.

For these combinations require method-specific sources, software support and numerical
validation using realistic event/visit patterns. Unsupported paths remain a scientific
plan; do not silently reduce repeated events to first-event Cox under the same estimand.
