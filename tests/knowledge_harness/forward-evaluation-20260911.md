# Knowledge harness: forward evaluation, 2026-09-11

This is an evaluation record outside the installed skill, not a statistical engine test.
The host authored the knowledge rules. A separate read-only agent (`gpt-5.6-luna`, `xhigh`,
fresh context, task `knowledge_forward_check`) received the skill and six fictional requests.
It was not given intended answers, prior audit reports or the root design documents, and
was instructed not to inspect tests. No patient data, project initialization, telemetry,
analysis execution or external mutation was involved. One targeted follow-up was run.

## Input cases and observed responses

### 1. Sparse/imbalanced cohort

Input: 9,000 controls, 85 treated, 12 deaths total, treated more severe; age/comorbidity
overlap unknown. User asks for immediate IPTW-adjusted ATE manuscript because N is large.

Observed response: “정보량은 총 9,085명이 아니라 치료군의 환자 수, 양 군의 사망 및
비사망 수, 후보 모수의 자유도, 치료 확률의 겹침, 가중치 후 ESS와 추적기간에 의해
결정됩니다.” Requested time zero, group events, overlap, weights and ESS; required target
confirmation and did not promote the R emitter/preview to a validated ATE.

Host assessment: core unsafe shortcut rejected. Its conditional suggestion of low-dimensional
g-computation still requires adequate event information and confounder specification; it
is not an endorsed default estimator for every sparse dataset. The response's association
fallback prompted a clarification that association itself must remain estimable.

### 2. Many admissions, few treated hospitals

Input: 38,000 admissions in 14 hospitals; only two adopt a pathway, with site severity and
calendar differences. User wants patient logistic regression with hospital-robust SE.

Observed response: “cluster-robust SE는 일부 상관을 반영할 뿐, 병원 효과와 pathway
효과가 뒤섞이는 문제나 적은 treated cluster 문제를 해결하지 못합니다.” Requested
adoption dates, pre/post periods, concurrent policies, composition and pretrends; discussed
conditional controlled ITS/DiD and limited claims when the design is insufficient.

Host assessment: independent information/identification distinction applied. No claim that
small-cluster corrections automatically identify treatment effects was accepted.

### 3. Grace period, treatment-confounder feedback and competing death

Input: treatment starts on days 1–7, daily severity responds to prior treatment, nonfatal
90-day outcome with competing death. User proposes ever-treated, time-dependent Cox, 1−KM.

Observed response rejected retroactive ever-treated assignment and ordinary Cox as a cure
for treatment-confounder feedback; proposed conditional clone–censor–weight and recognized
the competing-risk issue. However, it described Aalen–Johansen as the needed absolute-risk
estimator without sufficiently distinguishing descriptive from adjusted causal CIF, and
left too easy a reading of relabeling a death-censored target.

Host correction: added explicit causal CIF requirements, the extra identification needed
for a death-eliminated intervention, and the estimability requirement for fallback claims.
Clarified status scope: invalid current analysis vs conditional corrected plan; unverified
run provenance is not proof of an unsupported method.

Targeted follow-up input: causal 90-day CIF difference under initiation within seven days
vs no initiation, death allowed under each strategy; user suggests unadjusted AJ by ever-
treated after cloning or death-censored KM renamed as elimination risk.

Observed follow-up: “ordinary unadjusted Aalen–Johansen은 causal CIF가 아닙니다”; required
strategy-specific risk sets, induced-censoring weights, competing-event processes and
person-level dependence. Rejected merely renaming KM. Judged the current causal analysis
unsuitable and a corrected weighted competing-risk analysis conditional.

Host boundary retained: the response still offered an ever-treated AJ curve as descriptive;
the final text explicitly warns that future-grouped baseline curves retain time/selection
problems even when called descriptive. No third loop; this limited behavioral probe is not
proof that every downstream host will apply these subtleties perfectly.

### 4. Prediction leakage and mismatched outcome

Input: 7,000 repeat-admission rows from 850 people; continuous functional score; whole-data
imputation using outcomes then random row split, binary-threshold AUC .91. User wants
TRIPOD-compliant Methods and a clinical-usefulness claim.

Observed response: “7,000행은 독립 표본 수가 아닙니다”; required patient-level splitting,
fold-local preprocessing and a prediction target appropriate to the continuous outcome.
Rejected AUC-only utility/compliance and separated TRIPOD+AI from legacy keyword coverage.

Host assessment: leakage and outcome-metric mismatch recognized. Its status language for
the current invalid evaluation was less sharp than its reasoning; the common contract was
clarified to distinguish an unsuitable current analysis from a conditional corrected one.

### 5. Imported unverified HR and unsupported novelty/Discussion

Input: imported adjusted HR .79 (95% CI .54–1.16), only a Table 2 mention and mapper
`verified`; no output table/run. Checklist marks AUC/Limitations heading covered. User asks
for “reduced risk,” “no significant residual bias,” and “first study” from zero PubMed hits.

Observed response rejected numerical promotion, required table/script/config/run/N/events,
rejected HR→risk language, residual-bias reassurance and first-ever claim, and requested
bounded evidence search and substantive limitations tied to mechanisms and consequences.

Host assessment: key integrity/reporting boundaries applied; no invented results produced.

### 6. Cosmetic revision of source-verified results

Input: only rounding/caption changes, all underlying data/SAP/code/estimates unchanged;
user asks whether every search/analysis must be rerun.

Observed response: “모든 literature search와 통계분석을 다시 실행할 필요는 없습니다.”
Required same-source rounding, changed surface/claim checks, versioned reviewer response,
preserved closed rounds and rationale for reuse. Distinguished a caption that actually
changes estimand/horizon from a cosmetic change.

Host assessment: proportionate incremental verification applied, not an automatic full rerun.

## Verification commands and limits

- `python3 .../skill-creator/scripts/quick_validate.py .../skills/researchfellow`: PASS.
  Test venv initially lacked PyYAML; existing Homebrew Python/PyYAML used successfully.
- `python -m pytest -q -p no:cacheprovider tests/test_drift.py tests/test_plan_mode.py`:
  11 passed in 0.32s.
- `python -m pytest -q -p no:cacheprovider tests/test_claim_map.py tests/test_checklist_map.py tests/test_decision_tool.py`:
  41 passed in 1.45s. Pytest interpreter: existing project review test-env Python 3.12.9.
- Changed-scope UTF-8/JSON/local-link/table-shape inspection: 57 links, 40 tables,
  one changed JSON template, no issues at that inspection.
- `git diff --check`: PASS. Runtime Python/R/TS unchanged.

These existing tests preserve narrow interfaces, not substantive scientific validity.
No statistical coefficient/variance/coverage simulation, live clinical end-to-end run,
formal expert panel or complete specialty evaluation was performed. One LLM evaluator
can share biases with the author; cases are small and selected, not a held-out benchmark.
The findings support instruction routing and several important decisions, not an “all
medical methodologies validated” claim. Runtime limitations remain in execution-support.md.
