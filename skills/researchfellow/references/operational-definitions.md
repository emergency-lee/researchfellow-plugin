# Reproducible cohort, treatment, outcome and adjustment definitions

Read when designing or reviewing a protocol/SAP, importing an incompletely specified
study, or reconciling Methods with an executed analysis. This is a host reasoning
contract, not a new deterministic gate. Apply only relevant fields; retain unknowns
and explicit not-applicable reasons. A polished paragraph cannot replace missing facts.

## Cohort entry: who could have entered, and when?

Specify the source population, care domain/setting, institutions, calendar inclusion
period (inclusive boundaries), data coverage/freeze dates, age/reference date, inclusion
and exclusion criteria, and the ordered selection algorithm. Define the unit: person,
admission or episode. Report selection counts with mutually exclusive exclusions or
explain overlapping counts; distinguish unavailable data from clinical exclusions.

“First admission” must name the ascertainment period and source: first ever, first in
the database, first during the study, or first after a defined washout. State the
look-back needed to establish it, transfer/episode merging, repeated-admission policy,
ties and duplicate handling. Do not call first observed admission first-ever admission.
Check that look-back coverage is available without requiring future survival or visits.

## Treatment: an implementable assignment rule

For both exposure and comparator record:

- Specific treatment/generic or class definition and code-list version; relevant
  indication, severity/contraindications, route, dose/regimen and qualifying administration.
  Distinguish ordering, dispensing, administration and actual use; mark unavailable detail.
- Time zero, exact qualifying timestamp and allowed initiation window with units and
  boundary inclusion. If timestamps are date-only, declare the resolution and same-day
  ambiguity rather than fabricating order within the day.
- Prior/pre-admission treatment and washout; new/prevalent-user classification; admission
  continuation versus new initiation. Define what makes a comparator eligible for either
  treatment, including the relevant indication and contraindications.
- Delayed starters, changes of route/dose where relevant, discontinuation, switching,
  crossover, co-treatment and nonadherence. State whether assignment remains fixed,
  exposure is updated, or a strategy deviation causes censoring, with its assumptions.

Run a small rule walkthrough (not a new full-study experiment): prior user continuing
at admission, treatment exactly on the window boundary, delayed start, death before
initiation, and crossover. The rule must identify cohort eligibility, assignment,
person-time and endpoint handling consistently; mark non-applicable cases. Never
allocate pre-initiation survival time to a treated group using “ever treated.”

For a grace-period strategy, specify how deaths and initiation within that window are
handled in **both** strategies. A baseline label alone cannot solve immortal-time bias;
consider a supported time-updated association analysis, explicit target-trial emulation,
or a landmark design with its changed population/estimand. Unsupported methods stay
specifications until separately implemented and validated. See design-and-evidence.md.

## Outcome: definition is not ascertainment

Specify the clinical endpoint, code/algorithm version, reference date, horizon and exact
inclusion of boundary events; first/recurrent-event and competing-event rules where
applicable. Name the ascertainment source (hospital records, registry, adjudication or
linkage), coverage dates, update lag, verification procedure and missing/ambiguous status.

For all-cause mortality, distinguish in-hospital capture from post-discharge/out-of-hospital
death capture. State the linkage source and availability, eligibility/matching rules,
linkage failure handling and follow-up through the endpoint. An absent death record or
absence of return visits is not proof of survival. Distinguish administrative censoring,
loss of observation and a genuinely verified event-free horizon. If complete 30-day
ascertainment is unsupported, disclose it and propose a data remedy or a C-level change
to the observable endpoint; do not silently rename hospital death as all-cause mortality.

## Adjustment: availability is not a causal rationale

Separate the **scientifically desired adjustment set** from the **available measured
set actually used**. Record the assumed temporal/causal roles, clinical/literature basis
or explicit causal diagram, and which common causes of treatment and outcome the set
is intended to address. A diagram documents assumptions; it does not establish them.
Include indication/severity and prescribing/selection mechanisms where relevant.

For each inclusion or meaningful exclusion, state baseline timing, construct/proxy,
functional form and rationale. Distinguish confounders from mediators, colliders,
instruments and precision variables. Do not choose confounders by Table 1 p-values,
univariate significance, automated selection or data availability alone. Prediction
studies need their own selection/validation logic, not a causal adjustment checklist.

Age-only adjustment can be an honest limited adjusted association or a deliberately
simplified simulation. It is not adequate confounding control merely because age was
“prespecified” or the only supplied covariate. Explain the scientific assumption under
which it would suffice, what important constructs are unavailable, and what this means
for interpretation. Low events/ESS may constrain model complexity; propose a narrower
question, justified design/regularization or additional data, rather than declaring
confounding solved by dropping important variables. Name residual confounding and the
threat-linked sensitivity analysis, without claiming either eliminates it.

## Synthetic rehearsal and final Methods reconciliation

For synthetic work keep two separate records: the hypothetical clinical protocol and
the data-generating process actually executed. Record the generator version/hash, seed,
population/sample construction, exposure assignment and outcome distribution/rule with
parameters and dependencies, imposed missingness/censoring, and deliberately omitted
constructs. A binary outcome draw is not evidence of death-registry linkage. “Fully
observed” may describe a generator with no missing outcomes, not real-world ascertainment.
Do not attach a real treatment name/route/indication or causal mechanism to an anonymous
synthetic exposure after the fact. Such a change requires an explicit hypothetical
protocol amendment and an assessment of whether regeneration would be necessary.

Before recommending approval of the existing protocol gate or calling Methods complete,
reconcile these four definitions across protocol → variable/extraction rules → SAP →
actual code/configuration → Methods. Classify each as supported, assumed for rehearsal,
unknown, not applicable, or inconsistent, with its source and next action. Unknowns
may remain in a draft while independent work proceeds; they must not become verified
facts by prose completion or gate approval. Do not infer that automated gate/checklist
tools enforce this semantic check. Once unchanged definitions are checked, reuse the
record; revisit only changed dependencies. Carry material residual gaps into Discussion
and bound the central claim, not just a generic limitations paragraph.
