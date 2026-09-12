# Methodology — choose for the question and available information

Read before Step 5/6 and Step 9/10 method recommendations. Apply
[knowledge-harness.md](knowledge-harness.md) and [cohort-information.md](cohort-information.md)
first. This is a selection and specification layer, not a validated analysis engine.
Current executable limitations are in [execution-support.md](execution-support.md).

## Selection order

1. Establish question class: description, association, causal effect, prediction,
   diagnosis, or synthesis. Confirm the primary target before optimizing a model.
2. Specify population, exposure/strategies, comparator, outcome, horizon, contrast and
   scale; distinguish marginal versus conditional targets. For causal analyses spell
   out identification assumptions, not only the regression family.
3. Characterize sampling, dependence, cohort comparability, N/events/non-events by group,
   parameter degrees of freedom, follow-up, overlap, missingness and measurement.
4. Select outcome model + design/confounding strategy + variance method + missing-data
   method as a **combination**. A valid component does not validate the combination.
5. Recommend a default and an alternative tied to these facts. State contraindications,
   missing decision-changing facts, diagnostics, failure response and support level.
6. Prespecify outputs, clinical interpretation, sensitivity analyses and reporting
   obligations. Confirm SAP primary at Level C; log other B/C decisions as applicable.

## Read the relevant method pack

| Question / structure | Pack and contents |
|---|---|
| Group contrasts, continuous/binary/count/ordinal outcomes; repeated observations | [methods-outcomes.md](methods-outcomes.md): t/Welch, paired/rank/exact, ANCOVA/linear/GLM, splines/quantiles, logistic/Firth, RR/RD standardization, GEE/mixed/survey |
| Survival, competing events, recurrent or longitudinal outcomes | [methods-outcomes.md](methods-outcomes.md): Cox/AFT/flexible survival/RMST, CIF/Aalen–Johansen/cause-specific/Fine–Gray, recurrent/multistate/joint |
| Treatment effects and quasi-experiments | [methods-causal.md](methods-causal.md): target trial, PS/matching/IPTW/overlap, g-computation/AIPW/TMLE, MSM/g-formula/g-estimation/clone–censor–weight, ITS/DiD/synthetic control/RD/IV, mediation |
| Prediction, diagnostic/prognostic tests, specialty extension | [methods-prediction-and-specialty.md](methods-prediction-and-specialty.md): penalization/ML/validation/calibration, diagnostic accuracy/agreement, Bayesian, trials, meta/network meta, economics |
| Missingness, bias sensitivity, multiplicity | [data-quality-and-sensitivity.md](data-quality-and-sensitivity.md): MI/MAR/MNAR/QBA/negative controls, interactions, confirmatory families |
| Feasibility, sample size and precision | [cohort-information.md](cohort-information.md): information profile, fixed-N precision, planning/simulation |
| Tables/figures/Methods/Discussion | [reporting-and-interpretation.md](reporting-and-interpretation.md) |

Advanced methods are covered as conditional decision routes. Not every specialty has a
complete protocol or executable implementation. For an unfamiliar method/combination,
state the boundary, consult a method-specific primary source and current package manual,
and specify/test the actual estimator before offering final results. Do not squeeze an
unsupported method into a vaguely similar supported enum.

## Frequent incorrect shortcuts to reject

- Outcome type alone does not choose the method. Continuous prediction is not logistic;
  continuous cross-sectional outcomes are not prevalence-ratio models.
- Logistic regression is valid for a conditional OR with common outcomes; the error is
  interpreting OR as RR or risk reduction. Prefer marginal RR/RD when that is the target,
  including via standardization of a suitable logistic model.
- Few events do not automatically favor PS. Outcome information, exposure model support,
  overlap and variance still constrain the analysis; weighting can reduce effective N.
- Time-dependent Cox handles changing covariates, not automatically treatment-confounder
  feedback. Cause-specific Cox is not intrinsically invalid when competing events exist.
- Adjustment does not prove causality. Neither a model label nor target-trial vocabulary
  proves exchangeability, positivity, consistency or correct time alignment.
- AIPW/TMLE are not universally best; double robustness is conditional on the required
  assumptions and nuisance-estimation conditions, not protection against no overlap.

## Record the plan without overstating runtime support

During planning, save the scientific specification and knowledge assessment under
`research/06_sap/`, linked from `sap.md`. No real-data output is created by that act.
At Step 10 prepare `research/10_analysis/analysis-plan.json` as an executable adapter
only if the chosen configuration is genuinely representable; read the actual runner
interface first. Do not put a fictional `primary_method` into the emitter and accept TODO
output as implementation. Unrepresented decisions remain in the SAP, not silently omitted.

The specification must identify formula, outcome coding/reference categories, covariates
and their functional forms, estimand/standardization target, sampling/cluster/matching
structure, weights, censoring/competing events, missingness, uncertainty calculation,
diagnostics/fallback, analysis labels, software versions and required output cells.
For every claimed checked precondition, link actual evidence; a list of names is not proof.

`analysis_plan` is not fully represented in the current state DAG. Do not claim registration
or invalidation is automatic. Follow the manual dependency overlay in knowledge-harness.md.
An emitted R file or Python preview is **draft** until its actual formula and data coding
match the SAP, the configured path is numerically validated and its run is verified.

## Reporting obligations

Use the official design-specific checklist, not just the tool's keyword matches.
STROBE 12 covers methods, subgroups, missingness, design-specific sampling/follow-up and
sensitivity; 14 covers baseline/missingness; 16 covers estimates, precision and meaningful
absolute effects; 19–21 cover bias, interpretation and applicability. RECORD requires
population/variable algorithms, validation, cleaning/linkage, access and routine-data limits.
Prediction uses TRIPOD+AI, including regression as well as ML. Local legacy identifiers and
their boundaries are documented in [checklist-templates.md](checklist-templates.md).
Foundational references and package-entry points: [method-sources.md](method-sources.md).
