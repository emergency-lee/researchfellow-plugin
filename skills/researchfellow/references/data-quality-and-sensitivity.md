# Data quality, missingness and robustness

Read for K10/K12 and whenever diagnostics require a change. Use the
[decision contract](knowledge-harness.md): each analysis answers a named threat, has
assumptions, produces a specified output and changes interpretation in a stated way.

## QC is about the data-generating process

Keep the source extract immutable. Define grain, join cardinality, episode rules and
cohort flow; reconcile denominators at eligibility, inclusion, analysis and each model.
Check locally: types, coding maps, NaN/NA/empty/sentinel distinctions, duplicates versus
legitimate repeats, temporal order, unit/assay changes, clinically impossible values,
group/site/time differences and unexpected exclusions. Never convert a binary value by
generic truthiness: `"no"` and missing values are not events.

Current `qc_checker.py` is a limited screen, including incomplete handling of pandas NaN.
A clean report is not proof of clean data. Supplement with local checks appropriate to
the actual schema; expose only protected aggregates. Resolve critical flags in the data
and rerun QC under the existing gate contract, not by editing a report to green.

Distinguish erroneous values from plausible extremes. Verify a suspicious result against
source rules before correction; winsorization/deletion changes the distribution and may
change the estimand. Do not remove outliers because the estimate becomes significant.
Compare supported robust methods or justified transformations, and retain an exclusion log.

## Missing data: mechanism before recipe

| Condition / required facts | Candidate | Checks, limits and reporting |
|---|---|---|
| Structurally not applicable, not ordered, below detection, lost result or not captured outside institution | Preserve mechanism-specific codes; model/target appropriate to that mechanism | Do not impute all as ordinary MAR missing values or code them as “normal.” Structural undefined outcomes need an estimand decision. |
| Complete-case analysis proposed | Evaluate whether its selection mechanism permits valid estimation for this model/estimand, and precision loss | MCAR is sufficient in many settings but not necessary for all regression estimands; validity is model-specific. Compare included/excluded groups; a nonsignificant missingness test does not establish MCAR. |
| MAR conditional on observed information is plausible | Multiple imputation with outcome, exposure, analysis covariates and useful auxiliary predictors, respecting analysis structure | Include interactions/nonlinearity, bounds, clustering and survival structure where relevant. Inspect chains/distributions and convergence; use enough imputations for stable Monte Carlo error/fraction missing information, not a fixed 20 by default. |
| Missingness plausibly depends on unobserved values | MNAR sensitivity: delta/pattern-mixture, selection models, tipping-point analysis with clinically justified ranges | Observed data cannot identify MNAR assumptions. Show what departures change a clinically relevant conclusion, not a significance-only tipping point. |
| Outcome follow-up is lost | Survival censoring model or IPCW if assumptions/support hold; suitable MI or joint modeling where justified | Check reasons, time ordering, censoring model and extreme weights. Administrative censoring and informative loss are not interchangeable. |
| Predictor missingness in a prediction task | Preprocessing inside every training/resampling fold and usable at deployment | Do not let validation outcomes enter predictor imputation used to make validation predictions. Assess deployment missingness patterns and performance. |

For MI fit the intended complete-data analysis in each imputation and pool the relevant
estimates/variances (commonly on an appropriate transformed scale using Rubin's rules).
Do not stack imputed copies as independent observations, average p-values, or average
datasets first. Nonlinear marginal effects, weighting and matching after MI need a
specifically justified combination procedure and uncertainty accounting; no automatic
“MICE + IPTW + robust SE” support claim. Check package support for multilevel, substantive-
model-compatible and survival imputation. Do not silently impute a missing treatment or
outcome when its role/ascertainment mechanism invalidates the chosen approach.

## Sensitivity analyses are not a ritual menu

Write: threat → plausible alternative assumption/definition → target retained or changed
→ analysis → effect/interval/diagnostic to compare → implication if it differs.

| Threat | Useful options | What the result cannot establish |
|---|---|---|
| Unmeasured confounding | Deterministic/probabilistic QBA, bias functions, appropriate E-value, negative controls | Adjustment or a large E-value does not prove no confounding. E-value is scale/assumption-specific; do not plug a common-outcome OR or HR into a risk-ratio formula without justified treatment. |
| Outcome/exposure misclassification | Alternative validated algorithms; probabilistic bias analysis with sensitivity/specificity distributions, allowing differential error | Nondifferential error is not universally toward the null; direction depends on the setting. |
| Selection/linkage/nonresponse | Compare captured and target populations; selection weights where identifiable; selection-bias bounds/scenarios | Weighting cannot recover groups with no support or variables never observed. |
| Functional form/PH failure | Alternative justified form, time-varying effects, fixed-horizon risk or RMST | Different estimands are not interchangeable “robustness checks.” Label and explain them. |
| Weight instability/positivity | Alternative truncation rules, matching/overlap estimands, restricted population | Similar p-values do not vindicate weights. Report balance, ESS, changed population and effect/interval together. |
| Informative censoring / competing events | Censoring models, IPCW, alternate defensible estimands, joint/multistate approaches | Treating competing death as ordinary censoring does not estimate observed-world risk. |
| Negative control available | Prespecify a credible no-effect exposure/outcome sharing relevant bias pathways and measurement | A signal flags a concern but is not uniquely attributable to confounding; a null control does not rule bias out. |

Select a small set addressing the study's dominant threats, not every method in this table.
Preregister/SAP where possible; mark added checks after seeing results as post hoc or
exploratory. A necessary coding correction is an amendment, not evidence of a new hypothesis.

## Multiplicity, subgroups and clinical thresholds

Define primary endpoint(s), contrasts, horizons and inferential families. For confirmatory
families select an error-control strategy consistent with the hierarchy (e.g. hierarchical
testing or Holm); for exploratory screens FDR may be appropriate, with explicit labeling.
Do not adjust an arbitrary subset after observing significance. Explain whether and why
no adjustment is used, with cautious scope of claims; do not hide the number of analyses.

Subgroup effect modification needs a prespecified interaction contrast on a specified scale,
adequate information within cells, and uncertainty. “Significant in A, not in B” does not
establish interaction. Continuous modifiers usually retain their scale or a justified
flexible form. Additive and multiplicative modification differ; don't choose the scale
post hoc for a smaller p-value. Sparse subgroup displays should make imprecision visible.

Noninferiority/equivalence require a justified margin, suitable design/assumptions and
the corresponding interval/test; nonsignificance in a superiority analysis is neither.
Choose clinical importance thresholds independently of observed study results. Post hoc
threshold explorations cannot become confirmatory conclusions.

## Stop/revise conditions

No support for the requested population, unidentified time/exposure order, unavailable
outcome horizon, unreconciled counts, failed convergence or unverified execution → do not
report the affected inferential result as valid. Explain the reason, preserve outputs as
diagnostic/draft, and offer a supported descriptive analysis or design/data correction.
Revisit only dependent decisions/results after correction; do not restart the whole study.
