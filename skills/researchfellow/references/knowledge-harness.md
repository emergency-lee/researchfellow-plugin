# Research knowledge harness

Purpose: help the investigator make and retain defensible decisions in conversation,
from a clinical question to a revised paper. This is a host reasoning contract, not a
claim that a script enforces scientific validity. It supplements the existing gates;
it neither adds a gate nor authorizes data access, submission, or external transmission.

## Apply the smallest relevant knowledge pack

Read this file at the first substantive research decision. Read each selected reference
fully once; reuse it while its contents and relevant study facts remain unchanged.
Do not load the entire catalog for a single question. Start where the user is, including
an imported manuscript or reviewer request; reconstruct only the decisions needed there.

| Trigger / domain | Read | Decision carried forward |
|---|---|---|
| K01 clinical question; K02 data origin and observability | [design-and-evidence.md](design-and-evidence.md) | Clinical use, question class, observable target |
| K03 search/novelty; K04 evidence comparability | [design-and-evidence.md](design-and-evidence.md) | Search limits, independent evidence, supported gap |
| High-recall search, missed-paper concerns, MeSH or citation chasing | [literature-search.md](literature-search.md) | Reviewed concept blocks, retrieval audit, known-paper recovery and citation coverage |
| K05 cohorts/comparators; K09 information/feasibility | [cohort-information.md](cohort-information.md) | Comparable population and available information |
| K06 time/exposure/censoring; K07 variable roles; K08 phenotype validity | [design-and-evidence.md](design-and-evidence.md) | Time zero, causal roles, measurement validity |
| Protocol/SAP or Methods lacks implementable cohort, treatment, ascertainment or adjustment rules | [operational-definitions.md](operational-definitions.md) | Source-bound definitions, unresolved facts and interpretation limits |
| K10 missingness/outliers/exclusions | [data-quality-and-sensitivity.md](data-quality-and-sensitivity.md) | Data mechanism, changed population, uncertainty |
| K11 selection, diagnostics and fallback | [methodology.md](methodology.md), then the selected method pack | Estimand-compatible method and executable support |
| K12 sensitivity/subgroups/multiplicity | [data-quality-and-sensitivity.md](data-quality-and-sensitivity.md) | Threat-linked analyses and inferential family |
| K13 results/tables/figures/Methods | [reporting-and-interpretation.md](reporting-and-interpretation.md) | Run-to-cell-to-claim traceability |
| K14 Discussion/limitations/transportability | [reporting-and-interpretation.md](reporting-and-interpretation.md) | Supported explanation and bounded implication |
| K15 submission/authorship; K16 revision/resume | [reporting-and-interpretation.md](reporting-and-interpretation.md), this file | Verified package and dependency-aware amendments |

## Decision contract

For each material choice, leave a compact decision record in the relevant protocol/SAP/
working note. Use [the assessment template](../templates/knowledge-assessment-template.md)
when several linked choices need tracking; a narrow question can use the same fields
inline. Avoid creating a second parallel registry.

1. **Trigger and question:** what clinical/design/data fact calls for a decision?
2. **Facts:** required information, values and sources/versions. Distinguish observed,
   derived, assumed, user-reported, and unknown. A suppressed cell is unknown, not zero.
3. **Target and assumptions:** population, contrast, outcome, horizon; identification
   assumptions versus assumptions that data diagnostics can actually examine.
4. **Recommendation:** one preferred approach with rationale tied to these facts;
   the strongest reasonable alternative and the reason for not choosing it.
5. **Boundary:** unsuitable conditions, unanswered questions that could change the
   choice, diagnostics and a specified fallback. “Check assumptions” alone is not enough.
6. **Decision level:** apply A/B/C. Changing target population, comparator, time zero,
   primary outcome or primary estimand is C even if motivated by a technical diagnostic.
7. **Execution and outputs:** code/package support, numerical validation evidence,
   required diagnostics, table/figure cells, Methods details, interpretation limits.
8. **Dependencies:** inputs and versions, information available when chosen (including
   whether outcomes/effects were already seen), decision date, amendment/revisit triggers.

Use `decision_tool.py record` for confirmed B/C choices under the existing contract;
link the assessment via its rationale/artifact reference without inventing unsupported
CLI flags. Do not record an inferred recommendation as user acceptance. A Knowledge
Check is an explanation offered, not proof that the investigator understood or agreed.

## Two independent status axes

| Axis | Allowed judgment | Evidence needed |
|---|---|---|
| Scientific suitability | suitable / conditional / unsuitable / insufficient_information | Study-specific facts, assumptions, estimand and information assessment |
| Executable support | validated / draft / unsupported | Exact code path + configuration + environment + relevant numerical tests |

Attach each status to a named configuration: a demonstrated invalid current analysis is
unsuitable, while a proposed corrected analysis may be conditional. Missing evidence of
a run is not proof that its method is unsupported; record unverified provenance separately.
Do not let an imported/draft artifact status substitute for either scientific judgment.

“Suitable + unsupported” means explain and specify the method, then offer implementation
and validation or a scientifically acceptable available alternative. It does not mean
silently switching the estimand to fit an available tool. “Validated” applies to the
tested configuration, never all combinations of a model, weighting, imputation and
clustering. Passing gates, a generated R file, package installation, a green checklist,
or an LLM's confidence cannot promote either axis. See [execution-support.md](execution-support.md).

## Conversational behavior

- First say what is currently defensible, what changes the decision, and what can be
  done next. Do not ask the user to choose from an unfiltered list of statistical names.
  Instead filter to the 2–3 candidates that actually fit this study and present them as
  the candidate table in [interaction-model.md](interaction-model.md) (estimand, method,
  assumptions, this data's information, execution support, how interpretation changes,
  recommendation). The researcher chooses; the recommendation is marked, not imposed.
  Each candidate is one estimand with one execution route, not a sequence of
  interchangeable model names. If only one candidate is defensible, say why the others
  were excluded in one line each instead of inventing weak alternatives. For adjusted binary contrasts, specify whether the
  reported quantity is a model coefficient or standardized marginal risk contrast and
  its target distribution. A regression engine's availability does not prove support
  for its standardization or uncertainty procedure; check the exact route. If another
  engine preserves the target, explain that choice; if the target changes, obtain C
  confirmation. Do not present a sparse-data fallback as simpler or validated without
  checking whether its cells and uncertainty are actually estimable.
- Ask only decision-changing missing questions, normally one or two at a time. Distinguish
  facts a local aggregate query can establish from scientific intent only the user knows.
- Explain a B/C choice as “추천 → 우리 자료에서의 이유 → 대안 → 달라지는 해석”.
  Example: “환자 수는 많지만 치료가 병원별로만 달라 독립적인 비교 단위는 병원입니다.
  환자 수를 그대로 표본 수로 삼는 분석은 불확실성을 과소평가할 수 있습니다.”
- When information is inadequate, give a conditional plan plus the smallest useful
  next check. Continue independent work such as literature comparison or empty shells.
  Do not fabricate counts or mark real results valid to keep the conversation moving.
- Unsupported scientific assertions and invalid analyses may be declined with a short
  reason and an in-scope alternative. Additional scrutiny should target a concrete risk,
  not become an endless generic review cycle.

## Incremental reassessment (host-managed, not an automatic engine)

Reuse accepted decisions when their evidence, code and relevant assumptions are unchanged.
Record meaningful skipped checks once in the step summary: what was reused and why.
Hard-gate checks, PHI screening at transmission boundaries, failed diagnostics, and
changed result provenance are not redundant checks.

| Change | Revisit | Usually preserve |
|---|---|---|
| Spelling, line wrapping, table cosmetics | Changed rendered surface and any moved anchors | Model selection, estimates, literature search |
| New source paper | Evidence/novelty and linked Discussion claims | Unaffected data extraction and estimates |
| Eligibility/comparator/time zero/outcome definition | Cohort profile, protocol, SAP, extraction, QC, results and downstream claims | Unrelated source-paper extractions |
| Data refresh, recoding, missingness, cluster membership | QC/profile, affected model assumptions, fits and outputs | Confirmed scientific intent unless infeasible |
| Model formula/weights/imputation/estimand | SAP decision, execution evidence, diagnostics, affected outputs and Methods | Unrelated analyses with no shared dependency |
| Reviewer-requested analysis | Requested branch, status label, dependent claims/abstract | Unaffected primary analysis and closed revision rounds |

Call `state_tool.py cascade` for registered changed artifacts and apply its actual
invalidations. Plugin 0.5.0 registers `analysis_plan` and `knowledge_assessment` with
downstream dependencies. Register the files through the state contract; the read-only
judge does not apply changes itself. Update parent SAP/protocol when scientifically
applicable, apply proposed state changes and append an audit event. Unregistered notes
still need host-managed dependency assessment. Never edit an approved decision in place.

For results already seen, record what was known before each change. The decision checker
covers registered scientific amendments but cannot reconstruct unrecorded history.
Unknown timing is unresolved evidence, not success; inspect the report as well as exit
status. Draft exploratory work separately; do not relabel post-result choices as prespecified.
