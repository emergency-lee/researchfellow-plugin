# Question, evidence, design and measurement

Use for K01–K08; carry material choices through the [decision contract](knowledge-harness.md).
These are distinct decisions, not a questionnaire to exhaust. Read a schema through the
local disclosure guard, never patient rows. Ethics/data authorization stays under the
existing compliance policy; do not invent an IRB number or imply permission to access data.

When turning these choices into protocol, extraction/SAP or Methods, read
[operational-definitions.md](operational-definitions.md) for reproducible cohort entry,
treatment assignment, endpoint ascertainment and adjustment-set rationale.

## K01 — Turn clinical interest into an answerable question

Establish whose decision might change, the clinical alternatives, the relevant horizon,
and whether the purpose is description, association, causal effect, prediction, diagnosis,
or evidence synthesis. A prognostic factor study is not automatically a prediction model;
a model coefficient is not automatically a causal effect.

Specify target population, exposure/intervention, comparator, outcome, horizon and setting.
For a causal question add assignment strategies and estimand; for prediction add the
moment of prediction and intended action; for diagnosis add index test, target condition,
reference standard, threshold and intended setting. Do not impose a target-trial framing
on a purely descriptive study. Confirm the question and primary choices at Level C.

Ask for the missing clinical fact that changes the route, not “which statistic do you want?”
Consider a rival explanation and evidence that could distinguish it. Do not force two
artificial hypotheses where only one credible rival exists; mark unresolved alternatives.
Clinical importance may be a justified replication, precision gain, applicability test,
or measurement improvement. A crowded topic does not itself warrant rejection.

## K02 — Data origin, access and observability

Before declaring feasibility, identify source system, coverage dates, sampling frame,
care settings, linkage keys, update/freeze date, coding changes and capture outside the
institution. Separate data absent from the extract, absent from the source, inaccessible,
and structurally unobservable. Each calls for a different remedy.

- No visit after discharge does not establish survival or freedom from an event.
- A diagnosis code may represent billing, history or suspicion rather than onset.
- A medication order is not dispensing, administration or adherence.
- A source row may be an order line, encounter, episode or patient. Define its grain before
  joining; check join cardinality and deduplication rules locally.
- Linkage eligibility and linkage failure can select the cohort. Assess linkage quality,
  differential matching and coverage without exposing identifiers.

If the requested outcome cannot be observed over its horizon, propose a different data
linkage or an explicitly changed outcome/target population. Do not silently substitute
“hospital-recorded death” for all-cause 30-day mortality. Keep unresolved source questions
in the assessment and carry their effects into feasibility and Discussion.

## K03 — Search and novelty

Match search intensity to the claim. Scoping with a limited `retmax` is not a systematic
review. Record databases, full query, search date, limits, screening rationale, source
failures and full-text availability. Use concept synonyms and code/drug names where
appropriate, check key known papers and citation trails, and search dissenting findings.
Stop when the scoped clinical question is adequately mapped, not at an arbitrary search
quota. New search is needed if the question changes or the submission update is material.

Use [literature-search.md](literature-search.md) for the high-recall workflow and the
additive `literature_search.py` helper: MeSH lookup/compilation, PubMed retrieval audit,
known-paper checks and bounded bidirectional citation chasing. The existing
`pubmed_search.py` remains relevance-sorted capped scoping (default `retmax=20`);
its `degraded` flag describes source availability, not completeness. A PubMed MCP is
neither bundled nor required for the direct APIs. Query suitability, screening and
support for a clinical claim still require host/researcher judgment. Do not describe
a capped first page, recovered seed set or several responding APIs as exhaustive.

“No hits in these sources under this query” is not “first ever.” A PMID/DOI establishes
identity, not support, completeness or novelty. Read the relevant passage before a claim;
use abstract-only findings narrowly and mark unavailable details unknown. Check corrections,
retractions and preprint status for papers used as key evidence. Do not infer novelty from
a remote advisor's score. Recommend a bounded gap supported by what was actually reviewed.

## K04 — Evidence comparability, not vote counting

In the evidence table retain design, source cohort and dates, sampling, population,
comparator, exposure definition, time zero, outcome definition/horizon, measure/scale,
adjustment set, analytic N/events, estimate/interval, key biases and exact supporting location.
Distinguish total cohort N from the sample supporting the selected estimate. Record whether
evidence is full text, abstract only or secondary citation; keep extraction uncertainties.

Before saying papers disagree, align estimands and direction coding. Different RR/OR/HR,
different follow-up windows, changed treatment eras and marginal versus conditional effects
are not directly interchangeable. Null p-values are not evidence of no effect. Do not count
“positive” papers or compute a direction-consistency score as evidence certainty.

The evidence JSON retains legacy `quality_score` and `effect_direction_consistency` keys
for compatibility. Leave these null/empty unless a separately specified valid use exists;
do not invent a composite score or vote-count certainty. Use the new comparability and
domain-specific bias fields for the present workflow.

Identify shared cohorts/registries and overlapping participants; five papers from one
cohort are not five independent replications. Prefer domain-specific bias judgments to an
invented quality score. Pool only in an explicitly scoped synthesis with compatible targets
and dependence handling; a narrative evidence table is not a meta-analysis. Carry plausible
reasons for heterogeneity and unresolved bias into Discussion, without inventing mechanisms.

## K05/K06 — Comparator, time zero and follow-up

Use [cohort-information.md](cohort-information.md) for group comparability. For a causal
treatment comparison, consider active-comparator new-user design when clinically relevant
and observable. It is a design option, not a guarantee of exchangeability or a command to
exclude prevalent users regardless of the question.

Write an implementable timeline: eligibility assessment, baseline look-back, treatment
assignment, follow-up start, exposure changes, outcome ascertainment, censoring and end.
Eligibility, assignment and follow-up should align for the target trial being emulated.
Requiring future survival, a future test, or “ever treated” can select on post-baseline
information or allocate immortal person-time. The DSL validator cannot detect all such bias.

| Situation | Route and explicit tradeoff |
|---|---|
| Treatment begins after admission | Time-updated exposure for an appropriate association target; or emulate a defined initiation strategy. Never code all prior time as exposed. |
| Grace period to initiate treatment | Define strategies and adherence/censoring; consider clone–censor–weight design with appropriate person-level variance and support, not retroactive group labels. |
| Landmark analysis | Condition on being eligible/alive at the landmark; report the resulting population/horizon. It does not answer the original baseline question unchanged. |
| Delayed entry | Define entry into the risk set and left-truncation assumptions; distinguish unobserved early events from left censoring. |
| Prior treatment affects a later confounder of subsequent treatment | Consider longitudinal g-methods; simply adding that confounder to time-dependent Cox can block effects or induce bias. |
| Death precludes nonfatal outcome | Specify cumulative incidence versus cause-specific hazard target; competing death is not ordinary independent loss to follow-up. |
| Discharge/transfer/loss stops observation | Decide whether an event is competing, a state transition, or censoring according to the endpoint. Assess informativeness and consider IPCW where identifiable. |

Record whether the target is initiation, sustained treatment, policy, per-protocol or a
dynamic rule; do not call an observational exposure comparison “intention-to-treat” without
explaining its analogue. For multiple episodes define re-entry, washout and dependence.

## K07 — Variables, roles and measurement

For each analysis variable record clinical construct, raw source, coding/units, allowable
range, timestamp, measurement window, aggregation rule, measurement process, missing codes,
and role relative to the estimand. Retain raw and derived versions with transformation
provenance. A causal diagram can help distinguish confounder, mediator, collider, effect
modifier, proxy and instrument; it does not prove those roles from correlation alone.

Avoid outcome-driven cut points, unjustified dichotomization, and adjusting every available
column. Continuous confounders may need flexible functional forms; degrees of freedom and
support constrain that flexibility. Prespecify how multiple measurements become a baseline
value, never select the most predictive post-exposure value for a baseline predictor.
Check unit conversion, assay changes, detection limits, floor/ceiling and differential
measurement. Values below detection are censored measurements, not necessarily missing or zero.

Prediction inputs must be available at the prediction moment, including preprocessing and
imputation. A discharge diagnosis used to predict admission deterioration is leakage even
if stored on the same row. Causal and prediction variable-selection criteria are different.

## K08 — Outcome and phenotype validation

Require phenotype definition, code lists/algorithm version, ascertainment window, validation
source and applicability. Distinguish adjudicated outcomes from code proxies. External code
validation may not transfer across institutions, prevalence or eras; PPV is prevalence dependent.
If local validation is feasible, prespecify sampling (including screen-negative records),
reference standard, blinded assessment and disagreement resolution; avoid verification bias.
Report sensitivity/specificity/PPV with their uncertainty when supported, not only agreement.

For composite outcomes specify components, hierarchy, first/recurrent events and component
results. Death plus length of stay can mix clinical meaning and competing events; do not
assume all components move together. Measurement validity not established → identify the
proxy honestly, use plausible alternative definitions/QBA, and narrow the conclusion.

New phenotype versions, linkage corrections, source coverage, or revised time/comparator
definitions invalidate affected extraction, QC, analysis and claims. Preserve earlier
definitions and label changes after outcome visibility in the amendment record.
