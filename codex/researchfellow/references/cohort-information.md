# Cohort, comparator and information profile

Read before a feasibility judgment, adjusted method recommendation, sample-size claim,
or interpretation of Table 1. Profile planned information before extraction, then update
with locally computed, disclosure-safe aggregates. Planning assumptions are not measured N.
Apply the [decision contract](knowledge-harness.md); record in the protocol/SAP assessment.

## What is the independent information?

| Required fact | Consequence for selection and interpretation |
|---|---|
| Rows, patients, admissions, visits, matched sets; selection probabilities | Repeated rows are not independent N. Match the likelihood, variance and resampling unit to the design. Survey weights differ from causal weights. |
| Eligible/included/analyzed N **by group**, exclusions and missingness | Total N conceals a small treated arm or selective complete cases. Flow denominators must reconcile; exclusions can change the target population. |
| Events **and non-events by group**, discordant matched sets | Large N with rare events can still have sparse information. Firth or a prior can stabilize estimates, not create events or identify unobserved comparisons. |
| Candidate parameter degrees of freedom | Count categorical contrasts, spline bases, interactions and time effects, not only variable names. Model-selection effort also consumes information. |
| Cluster count/size, cluster-size imbalance, exposure variation within/between clusters | Many patients in few hospitals cannot support ordinary cluster-asymptotic certainty. Treatment perfectly aliased with hospital cannot be separated from hospital effects without additional assumptions/design. |
| Follow-up distribution, numbers at risk, censoring reasons, competing events | Baseline N does not justify late-horizon risk/RMST or PH assumptions. Restrict unsupported horizons only with a disclosed estimand amendment. |
| Treatment prevalence, PS overlap, extreme weights, armwise ESS | Nominal N does not survive extreme weighting. No measured overlap is a design problem, not an instruction to try a more flexible propensity model. |
| Distribution, tails, floor/ceiling, ties, detection limits | Choose the estimand and error model; do not use a normality p-value as an automatic t-test/rank-test switch. |
| Severity/indication, access, calendar time and institution by group | Adjustment requires clinical comparability and pre-exposure confounder measurement. Baseline significance is not a confounder test. |
| Missingness and measurement frequency by group/site/time | “Not tested,” “lost result,” and “not applicable” need different mechanisms. Conditioning on having a test may select on severity or access. |

For a set of nonnegative analysis weights, descriptive Kish ESS is
`(sum(w))^2 / sum(w^2)`; calculate it overall and by exposure group. Label which weights
were used. It is an information diagnostic, not a replacement for cluster-aware variance,
event counts, design-based degrees of freedom, or a full precision calculation. For equal
cluster size m, `1 + (m - 1) * ICC` is a planning approximation to a design effect, not a
universal adjustment for unequal clusters, multilevel sampling or few treated clusters.

## Conditions → recommendation → limits

| Observed situation | Recommend / consider | Do not infer; checks and fallback |
|---|---|---|
| Modest independent N; reasonably continuous outcome | Prespecified low-dimensional linear/ANCOVA model for a mean contrast; Welch comparison for an unadjusted independent mean contrast | N<30 alone does not require ranks. Inspect tails/influence, residual structure and interval stability; permutation requires the design's exchangeability, bootstrap adequate independent units. |
| Skewed continuous outcome or long right tail | Mean model with suitable variance if arithmetic mean is the target; Gamma/log-link for positive means when justified; quantile regression for a quantile target | Log-transform/back-transform targets a different scale; Mann–Whitney is not generally a median-difference test. Changing to medians requires explaining the changed question. |
| Few binary events, separation or rare category combinations | Reduce avoidable complexity using clinical knowledge; consider Firth, suitable weakly informative Bayesian priors, or descriptive/exact analysis | PS does not cure sparse outcome inference. Check both arms, uncertainty and prior sensitivity; do not drop essential confounders to satisfy an EPV rule and retain the same causal claim. |
| Markedly unequal group sizes with overlap | Regression/standardization, matching with justified ratios, or weights for the chosen estimand | More controls may yield diminishing precision gains. Inspect the small arm and weights; 1:1 matching is not automatically optimal. |
| Clinically dissimilar groups or structural non-overlap | Improve active comparator/eligibility, narrow the population, or report that the requested causal effect is not identified | Trimming changes population; overlap weights target an overlap population, not automatically ATE. Stabilizing weights alone does not restore positivity. Confirm target changes at Level C. |
| Residual imbalance after PS procedure | Reassess measured covariate functional form/interactions and design, then compare balance and precision | SMD<0.1 is a convention, not proof of exchangeability; inspect distributions, key tails and clinical residual differences. Do not optimize balance on outcome significance. |
| Very few clusters or cluster-level treatment | Consider design-based/randomization inference if actual randomization supports it, small-sample cluster corrections or hierarchical model with explicit assumptions | “Robust SE” or random intercept does not automatically solve few clusters. Check treatment-level independent variation; if confounded with site, redesign or narrow claims. |
| Matched or repeated observations | Preserve matched set/person identifiers; conditional, paired, mixed or GEE analysis as appropriate | Analyze matched sets using the matching design, not two independent groups. Repeated-measure degrees of freedom are not the row count. |
| Cross-sectional sample or outcome-dependent sampling | Prevalence measures for cross-sectional binary outcomes; sampling-aware OR/rate ratio in case-control designs | Neither supplies cohort risk automatically. Risk-set sampling OR estimates an incidence rate ratio without a rare-outcome condition; other control sampling implies other estimands. |
| Many predictors for a prediction task | Outcome-specific penalization/shrinkage, resampling-based optimism correction, sample-size planning | EPV10 or a fixed train/test split does not establish adequacy. Count all candidate parameters and model-tuning decisions; see prediction pack. |

## Table 1 is a clinical/design diagnostic

Specify pre-exposure measurement windows; distinguish true baseline from measurements
obtained after treatment. Include disease severity, indication, care access and recording
differences that affect comparability, not only age/sex and whichever variables have p<.05.

- Report n/N (%) with denominator and missing n; mean (SD) or median (Q1–Q3) with units.
  If a variable merits both a mean target and a skewness description, report both where useful.
- In observational comparisons use magnitude/distributions and SMD as appropriate.
  In randomized trials do not test baseline randomization success using p-values.
- After weighting/matching show original and analyzed cohorts, balance and discarded
  participants. Label weighted proportions/pseudo-population summaries; do not present
  fractional weighted counts as observed patients or ESS as the actual cohort size.
- Confounders follow temporal/causal role and subject knowledge. Do not adjust for a
  mediator/collider just because it is imbalanced; an instrument is not automatically a
  desirable PS predictor. Do not use univariate significance or stepwise selection as the
  default confounder-selection rule.

## Feasibility and precision recommendation

Do not convert N≤30, EPV10, SMD0.1, or a package warning into a universal validity gate.
Existing executable QC thresholds remain operational constraints; report them as such,
not as universal statistical laws. Do not override a current critical flag in prose.

For a fixed retrospective dataset, report achievable CI width or a range of detectable
effects under explicit scenarios; do not report observed/post-hoc power as reassurance.
For planned collection, use the chosen estimand's precision/power formula when its
assumptions fit; otherwise simulate the full design, missingness, clustering and analysis.
Separate literature-derived effects, clinical minimum important differences, pilot
estimates, and deliberately hypothetical scenarios. All need provenance and sensitivity;
no fabricated “typical” effect. A clinical threshold need not already be a published effect.

Prediction sample size depends on outcome frequency/variance, candidate parameters,
anticipated performance, shrinkage and calibration precision. Validation needs its own
precision assessment, not the development sample-size rule. Sparse diagnosis studies
need adequate diseased and non-diseased participants; survival models need events and
follow-up at the chosen horizon. See [method sources](method-sources.md).

Reassess on new data, changed eligibility, recoding, exclusions, weighting, added predictor
degrees of freedom, or new follow-up. Carry the resulting population and information
limits into Methods, Table 1, effect intervals and generalizability, not only a QC note.
