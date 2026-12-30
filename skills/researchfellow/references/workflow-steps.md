# 13-Step Research Workflow

## Overview

ResearchFellow guides retrospective clinical research from initial idea to a
submission-ready manuscript, then through reviewer revision. Progress is judged by an
**artifact DAG**, not a linear cursor — a step is enterable when the artifacts and hard
gates it depends on are present and valid, regardless of how the project arrived there.

**Entry is DAG-decided, not "previous step done".** Before entering any step N, run:

```
python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/state_tool.py can-enter --project-dir research --step N
```

On exit 2, explain the returned `missing_artifacts` / `draft_artifacts` /
`missing_hard_gates` and do not proceed. The full DAG (required `[req]` / recommended
`[rec]` artifacts, gate anchors, reverse-fill, cascade) lives in
`references/state-machine.md` — this file gives the per-step *procedure*.

**Modes:**
- **Planning Mode** (Steps 1–8): synthetic/mock data. All outputs carry a "NOT REAL DATA"
  watermark and can never enter a real manuscript.
- **Data Mode** (Steps 9–13): runs on the declared data class — `real` or the researcher's
  own `supplied_synthetic` data (state-machine.md, Data class). Step 9 requires
  feasibility/protocol; analysis additionally requires QC approval. Gate approval alone
  does not establish result quality. `supplied_synthetic` outputs carry the
  `SYNTHETIC/PUBLIC DATA — provenance` watermark end to end.

Gate ids are semantic (not ordinals). Types (hard/soft) and anchors are in
`references/guardrails.md` and `references/state-machine.md`.

For consented synthetic rehearsal of **skill-generated** fake data, follow
[synthetic-data.md](synthetic-data.md) instead of entering Steps 9–13. Data the researcher
brought is never rehearsal material; it is `supplied_synthetic` or `real`. Complete practice Results/Conclusions are allowed only in
that watermarked, isolated tree; the real DAG and gates are not advanced.

## Knowledge inputs by step

Read [knowledge-harness.md](knowledge-harness.md) at the first substantive decision,
then the references below when relevant. Reuse unchanged evidence and accepted decisions;
do not make an imported manuscript restart at Step 1. All scientific recommendations use
the common fact → recommendation/alternative → diagnostics/fallback → reporting contract.

| Steps / work | Required relevant reference | Carry into output |
|---|---|---|
| 1–3 question, search and evidence | [design-and-evidence.md](design-and-evidence.md) | Clinical use, question class, observable target, comparable evidence and bounded novelty |
| 4–5 variables and protocol | [design-and-evidence.md](design-and-evidence.md), [cohort-information.md](cohort-information.md) | Time/role/measurement definitions, group comparability and planned information |
| 6 SAP | [methodology.md](methodology.md) and selected method pack; [data-quality-and-sensitivity.md](data-quality-and-sensitivity.md) | Information-constrained method, sensitivity threats, variance and support status |
| 7 shells | [reporting-and-interpretation.md](reporting-and-interpretation.md) | Estimand, population, denominator, horizon, CI and intended source cells |
| 8 dry-run | [execution-support.md](execution-support.md) | Demonstration vs validated configured estimator clearly distinguished |
| 9 QC | [cohort-information.md](cohort-information.md), [data-quality-and-sensitivity.md](data-quality-and-sensitivity.md) | Observed information profile, mechanisms and effects of exclusions |
| 10 analysis | [methodology.md](methodology.md), selected pack, [execution-support.md](execution-support.md) | SAP/run agreement, actual diagnostics, validated support and result bindings |
| 11–13 manuscript, submission, revision | [reporting-and-interpretation.md](reporting-and-interpretation.md) | Cell-verified claims, actual Methods, bounded Discussion and amendments |

---

## Step Transition

단계를 완료하면 세 무브로 보고합니다: 만든 내용의 요약(진행표 본문 포함) → 다음 단계가
왜 필요한지 한 문장 안내 → 전환 질문. 전환 질문은 연구자가 "확인 없이 Step N까지
진행해 달라"처럼 **범위를 명시했고** 그 발화를 `decision_tool.py record --field
continuous_run --source user --chosen through_step:N`으로 기록했을 때만, 그 범위 안에서
생략합니다. "시작해 봐", "계속해" 같은 말은 범위 명시가 아닙니다. 답을 받거나 기록된 범위로
넘어갈 때마다 `decision_tool.py transition --from N --to M`을 호출합니다. 생략해도 기존
hard gate와 C 확인은 유지합니다.
첫 무브의 요약은 채팅에 쓴 것과 같은 내용을 해당 단계
폴더의 `SUMMARY.md`에도 저장합니다. `SUMMARY.md`는 매번 한국어 산문으로 전체를 새로
작성해 이전 요약을 덮어쓰며, 보고에는 산출물 폴더 경로를 반드시 포함합니다. 단, rehearsal
활동은 real 단계 폴더에 어떤 파일도 쓰지 않고 요약을 `rehearsal/` 아래에만 저장하거나
생략합니다. `imported` 상태로 반입된 단계는 완료 무브가 없으므로 `SUMMARY.md`를 만들지 않습니다.

Steps 1 · 4 · 5 · 6 · 9 · 10 · 11의 P5 보고에는 §Knowledge Check 한 문장을 붙입니다.
게이트가 아닙니다.

---

## Step 1: Idea / PICO Structuring

**Purpose:** Transform a free-text research idea into a structured PICO/PECO framework.

**Entry:** none (`idea` is the first artifact).

**Process:**
1. Extract Population, Exposure, Comparator, Outcome, Time, Setting.
2. Mark uncertain fields `"confidence": "low"` and **tell the user** which parts are
   uncertain, asking if they can clarify.
3. Use `templates/pico-template.json` as schema; save to `research/01_pico/idea.json`.
   On PICO confirm, record credible `rival_hypotheses` entries as
   `{hypothesis, refutation_condition}`; do not invent rivals merely to fill two slots.
4. Suggest 2–3 study-design candidates (cohort, case-control, cross-sectional) with brief
   pros/cons; identify potential biases and key covariates.

**Output:** `idea` → `research/01_pico/idea.json`

**Gate:** `gate.go-no-go` (soft) — clinically meaningful? retrospective time axis feasible?
not oversaturated? Evaluated on the idea before Literature Scoping.

---

## Step 2: Literature Scoping

**Purpose:** Reproducible scoping search to map the evidence landscape. A limited retrieval
is not a systematic review; a formal review requires separately scoped methods.

**Entry:** `idea` [req]; `gate.go-no-go` (soft).

**Process:**
1. Read `references/literature-search.md`; prepare MeSH plus free-text concept blocks
   without mechanically ANDing every PICO element. **Show the draft search to the user**
   before finalizing. Identify independently known relevant papers when available.
2. For publication background, novelty or missed-paper concerns, use the documented
   `literature_search.py --plan ... --validate-mesh` workflow. Set explicit seed PMIDs
   and positive citation depth for backward/forward tracing. Inspect translation/warnings,
   total versus fetched IDs, known-paper misses and citation/provider limits. Register
   its actual output folder as `literature`; an incomplete search is not silently complete.
3. For a lightweight topic preview only, the existing capped multi-source search remains:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/pubmed_search.py \
       --query "<query>" --email "<email>" --retmax 20 --output research/02_literature/literature/
   ```
   Default `--sources all` (pubmed, pmc, europepmc, medrxiv, openalex, crossref). Writes
   `literature.json` (items, source logs, failed_sources, `degraded`). Legacy PubMed-only:
   `--sources pubmed`.
4. Show a short clinically relevant selection and the coverage/miss summary. Keep query
   versions and source records in the actual search output folder. Titles alone do not
   establish adequate coverage; follow up meaningful gaps before making novelty claims.

**Output:** `literature` → `research/02_literature/literature/`

**Gate:** none (query finalization recommended).

---

## Step 3: Evidence Table

**Purpose:** Structured extraction of key data from retrieved literature.

**Entry:** `idea` [req]; `literature` [rec].

**Process:**
1. Extract the selected estimate's population, comparator, time zero, outcome/horizon,
   scale, N/events, adjustment, uncertainty, source location and cohort overlap, not
   merely title and p-value. Use direction labels descriptively, never infer null from p>.05.
2. Compare compatible estimands and independent cohorts; identify gaps and assess novelty.
   Do not use significance votes or an effect-direction score as evidence certainty.
   Run an explicit pass for dissenting and contradictory literature — supporting
   papers alone are not the table.
3. Build the table with `templates/evidence-table-template.json`.
4. **Present a summary:** what comparable evidence supports, what differs and why, which
   details remain unknown, and the bounded gap. Report abstract-only or degraded searches.

**Output:** `evidence_table` → `research/03_evidence_table/evidence-table.json`

**Gate:** `gate.novelty` (soft) — identified gap supported by PMID evidence. *(Remote:
Step 3 can be deepened by `novelty_check` if the MCP server is configured — optional.)*

---

## Step 4: Variable Definition

**Purpose:** Define all variables needed for the study.

**Entry:** `idea` [req]; `evidence_table` [rec]; `gate.novelty` (soft).

**Process:**
1. List required variables: exposure, outcome, covariates, time variables, exclusions.
2. Specify definitions, coding, measurement windows; label required/recommended/optional.
3. If a dataset schema is provided, attempt auto-mapping and **flag unmapped variables**.
   Do this from `query_guard` output, never by Reading the data file.
4. Present the list organized by category (exposure / outcome / covariates / time).

**Data-access contract:** LLM은 데이터 파일(csv/xlsx 등 원자료)을 직접 읽지 않는다.
원자료는 ignore 목록에 등재한다 (`references/material-intake.md`). 스키마·도수·집계는
`query_guard` 출력만 읽는다.

```
python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/query_guard.py \
    --data <path> --op {schema|freq|agg|pairs} [--by COL ...] [--max-levels N]
```

`--op pairs` returns, per column pair with 2..N levels (default 20), `chi2`, `df`,
`chi2_per_df`, `cramers_v`, `min_expected`, `reliable` — no cell counts, no p-values;
PII columns are listed in `excluded_pii_columns`, other exclusions in `skipped_columns`.

stdout JSON (필드명 고정): `{columns, dtypes, result, suppressed, suppression_note, warnings}`

- n=1 셀은 개별 제거(제거 건수만 보고). 전체가 1레코드면 `result` 생략, `suppressed=true`.
  `schema` op는 값을 내지 않으므로 억제 예외. 오류 시 JSON은 `error`/`message` (원본 미포함).
- PII를 시사하는 컬럼(이름·연락처·주민번호 등)은 마스킹 라벨만.
- 셀 n≤30이면 `warnings`에 통계 유효성 경고.

This warning is an information signal, not a universal invalidity threshold. Use independent
N, events, clusters and the chosen estimand to judge adequacy. Suppressed cells stay unknown.

**Output:** `variables` → `research/04_variables/variables.json`

**Gate:** `gate.endpoint` (soft) — primary endpoint confirmed (measurement + time window).
Variable feasibility feeds the **hard** `gate.feasibility`, which is enforced later at
Step 9 entry.

---

## Step 5: Protocol

**Purpose:** Generate a formal study protocol document.

**Entry:** `idea` [req], `variables` [req]; `evidence_table` [rec]; `gate.endpoint` (soft).

**Process:**
1. Fill `templates/protocol-template.md` from accumulated project data.
   Apply `references/operational-definitions.md`: cohort entry, treatment assignment,
   outcome ascertainment and scientifically justified adjustment must be implementable
   or explicitly unresolved. Reuse unchanged checked definitions; no repeated interview.
2. Include background, objectives, methods, design, cohort definition, variables, analysis
   outline, ethics, limitations; version the document.
3. **Show a summary** of key decisions (design, cohort, endpoints) before generating.

**Output:** `protocol` → `research/05_protocol/protocol.md`

**Gate:** `gate.protocol` (**hard**) — protocol reviewed and approved. Required (with
`gate.feasibility`) before any real-data step; enforced deterministically at Step 9 entry.

---

## Step 6: SAP (Statistical Analysis Plan)

**Purpose:** 이 단계의 목적은 결과를 보기 전에 추정 목표와 방법을 기록해 두는 것이다. 결과를 본 뒤의 변경을 막지는 않는다 — 다만 무엇이 사전 지정이었고 무엇이 사후 변경인지 구분되어 기록된다.

**Entry:** `protocol` [req], `variables` [req].

**Process:**
1. Assess the cohort-information profile (planned/assumed versus observed clearly labeled),
   then select estimand + model + confounding strategy + missingness + variance jointly.
   Follow methodology.md and the selected method pack; explain recommendation/alternative,
   unsuitable conditions, diagnostics/fallback and actual executable support.
   **Level C 확인:** SAP primary는 사용자 명시 확인 후에만 확정한다 (하드 게이트 아님).
   Present 2–3 candidates as the candidate table; in peer/guided mode ask the researcher's
   prior first, then reveal (interaction-model §Deliberation). Record `--because` (question,
   estimand decisions) and `--evidence`, plus a falsification condition.
   **Assumption cards:** add each assumption of the chosen route (`assumption_tool.py add`,
   checkable with its diagnostic / untestable). The researcher signs untestable ones in their
   own words and ranks the 1–3 most worrying; sensitivity analyses in the SAP come from worry
   rank 1–2.
   **Specification grid (offer):** if reasonable alternatives remain (missing-data handling,
   covariate set, scale), declare them and the primary now with `spec_grid.py declare` —
   declaration is refused once real results exist.
2. Complete `templates/sap-template.md`, including threat-linked sensitivity, subgroup
   interaction scale, multiplicity family, precision, outputs and a linked knowledge assessment.
3. Record what outcome information was visible at confirmation. Label later additions or
   amendments explicitly; the current runtime does not automatically label every change.
4. **Reviewer objections:** write the three strongest objections to this plan, each aimed at
   specific decision ids. The researcher answers each (rebut / accept as limitation /
   change); record `--kind objection_response`. Changes go back through step 1.

**Output:** `sap` → `research/06_sap/sap.md`

**Gate:** none. *(Remote: Step 6 can be deepened by `methodology_advisor` if configured.)*

---

## Step 7: Table/Figure Shells

**Purpose:** Create empty structures for all planned tables and figures.

**Entry:** `sap` [req].

**Process:** generate Table 1 shell, primary results table, subgroup/sensitivity tables,
cohort flow diagram, and figure shells (forest plot, survival curve).

**Design-judgment checkpoint:** 표 shell이 실제 설계와 맞는지 심사숙고하는 자리이다.
eligibility · time zero · exposure · comparator · primary outcome · estimand가
shell에 그대로 보이는지 대조한다. 같은 껍질을 표·코호트 흐름·forest/survival
레이아웃 등 한눈에 들어오는 시각으로 여러 장 보여, 논문화할지 / 분석을 더할지 /
다른 자료가 필요한지 판단하게 한다.

**Output:** `shells` → `research/07_shells/shells/`

**Gate:** none.

---

## Step 8: Synthetic Dry-Run

**Purpose:** Rehearse the selected analysis and distinguish a demonstration from actual
validation of the configured estimator. The default synthetic runner only demonstrates outputs.

**Entry:** `sap` [req], `variables` [req]; `shells` [rec].

**Process:**
1. Explain: "가짜 데이터로 흐름을 점검합니다. 기본 데모만으로 선택한 통계방법이
   검증되지는 않으며, 실제 연구 결과도 아닙니다."
2. Run:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/analysis_runner.py \
       --mode synthetic --project-dir research --sap-version v0.1
   ```
3. Show results with a clear "NOT REAL DATA" label. Do not call random counts an end-to-end
   SAP validation.
4. **Consequence preview:** when the candidate table had ≥ 2 validated candidates, generate
   a fake cohort (synthetic-data.md pipeline, consent applies) and run
   `candidate_preview.py --plan a.json --plan b.json …` on it. Show the table: how estimate,
   interval, analysed N and interpretation differ by choice. It refuses anything without the
   generated-data watermark, so it never runs on data that will become results. If the
   researcher wants to change the SAP choice after seeing it, that is a pre-result Level C
   change — record it normally. If validating a configured estimator, execute that actual configuration
   against relevant reference/failure cases under execution-support.md and retain evidence.

**Output:** `synthetic_results` → `research/08_dry_run/synthetic_results/`

**Critical rule:** synthetic results MUST NOT enter a real manuscript's Results/Conclusions/Abstract.

**Gate:** none.

---

## Step 9: Data Preparation & QC

**Purpose:** Extract real data and verify quality. **This is the Real-Data Mode boundary.**

**Entry:** `protocol` [req], `variables` [req]; **hard gates `gate.feasibility` +
`gate.protocol` must be approved** (deterministically checked by `can-enter --step 9`).

**Process:**
0. **Data class first.** If `state.data_class` is null, ask it individually (P4): real
   clinical data, or synthetic/public data the researcher brought (`supplied_synthetic`).
   Record `data_class` and `data_provenance` (source description, attested by the user,
   PHI-screened) and a `PROVENANCE_ATTESTED` audit event with `data_class`. Each hard gate
   approval records the same `data_class`. For `supplied_synthetic`, say once that outputs
   will be watermarked and that the paper will describe the supplied data, not patients.
   **No data at all? Offer the rehearsal path** (before any gate talk): "아직 실제
   데이터가 없으시면, 가짜 데이터로 나머지 전 과정을 미리 체험해볼 수 있어요."
   On interest, follow `references/synthetic-data.md` — forced consent, synth_builder,
   `--mode rehearsal`, everything under `research/rehearsal/` only. Rehearsal never
   touches steps/gates/execution_mode and emits no telemetry step events. Do NOT
   interrogate why the user has no data (IRB/data reality stay a self-checklist — D7).
1. Explain the transition: "여기서부터 실제 데이터를 다룹니다. feasibility·protocol 게이트
   승인이 필요합니다."
2. Define the cohort with the Cohort DSL (see `references/cohort-dsl.md`) and compile:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/dsl_compiler.py \
       --dsl research/09_data_qc/extraction-plan.dsl --output research/09_data_qc/extraction-plan.sql
   ```
3. After the user extracts the data, run QC:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/qc_checker.py \
       --data-path <path> --output research/09_data_qc/qc-report.json
   ```
4. Supplement the limited QC screen with schema-specific local checks (including NaN,
   explicit event coding, joins, repeated units and observation coverage). Update the
   information profile with group N/events, missingness and follow-up; report changes
   from planning assumptions and their implications for SAP feasibility.
5. Show the QC summary clearly — critical issues in **bold**. No exclusions merely to
   improve significance; preserve reasons and changed target population.

**Output:** `extraction_plan`, `qc_report` → `research/09_data_qc/`

**Gate:** `gate.qc` (**hard**) — resolve critical findings and rerun QC; an explanation alone
does not override a critical machine flag. Blocks Step 10.

---

## Step 10: Real Analysis

**Purpose:** Execute pre-specified analyses on real data.

**Entry:** `sap` [req], `qc_report` [req]; **hard `gate.qc` approved, and the Step-9 hard
gates (`gate.feasibility`, `gate.protocol`) still approved.** Verify with:

```
python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/state_tool.py gate-check --project-dir research --for real-analysis
```

**Process:**
1. Reconcile the confirmed SAP and observed information; check scientific suitability and
   exact implementation support. Verify actual formula/coding/adjustment, variance and
   diagnostics against the SAP. Unsupported combinations need implementation/validation
   or an explicitly agreed estimand-compatible alternative; never silent substitution.
2. Use the selected runtime interpreter and a saved, validated executable plan. The runner
   imports the same gate-check function (FR-G4) and rejects unsupported combinations:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/analysis_runner.py \
       --mode real --project-dir research --data-path <path> \
       --plan-path research/10_analysis/analysis-plan.json
   ```
3. Descriptive estimands (proportion difference, direct standardization, Kitagawa
   decomposition) are Python-engine `primary_method`s of the same runner. Analyses the
   runner cannot execute may be written outside it (delegated code + independent review)
   and registered with `engine: external` — `external_analysis.py register` binds code,
   test, review and result hashes into `real_results`; the judge re-checks them. Never
   write external results into `real_results/` by hand.
   R plans use `engine=r` through this same runner, with the scoped R library. Custom R
   work must also honor the gate checks before real fitting. Apply execution-support.md
   promotion criteria and retain actual run/config/environment/diagnostics.
4. Before and after the run, `decision_tool.py check` lists `falsification_due`; go through
   each with the researcher and record `--kind falsification_review`. If a grid was declared,
   run `spec_grid.py run` and show `spec_grid.py position` next to the primary result. Record
   assumption diagnostics with `assumption_tool.py check-result`.
5. Report only verified effect sizes and supported intervals/p-values. Reconcile N/events,
   inspect diagnostics and apply prespecified fallback/amendments; label prespecified vs
   exploratory. Bind result cells to claims using the result-claim template.

**Output:** `real_results` → `research/10_analysis/real_results/`, valid only with verified
execution evidence and completed result contract. Generated-code existence does not suffice.

**Gate:** `gate.results` (soft) — pre-specified vs exploratory labeled, estimates plausible.

---

## Step 11: Manuscript

**Purpose:** Generate an IMRD manuscript draft.

**Entry:** `real_results` [req], `protocol` [req], `sap` [req]; `evidence_table` [rec];
`gate.results` (soft).

**Process:**
1. Generate from `templates/manuscript-template.md`; Methods must match the actual verified
   analysis and disclose departures from protocol/SAP, not merely copy planned methods.
   **Manuscript language is a Level B decision at Step 11 entry** (`manuscript_language`):
   default to English regardless of the language of the notes or request. Record explicit
   choices and honor them. If a target journal requires a conflicting language, surface
   the conflict and retain the journal constraint. Author natively in the chosen language. `supplied_synthetic`: title line and every caption carry the
   `SYNTHETIC/PUBLIC DATA — provenance` label.
2. **Emphasis is the researcher's.** Before drafting Abstract/Discussion, list the key
   findings and have the researcher mark each headline / supporting / exploratory. Anchor
   claims with `emphasis=` and `prespecified=`; run `claim_map.py --design <association|causal>
   --primary-anchor <primary anchor>` and fix or explain every `spin_flags` item
   (headline not prespecified, primary not headlined, causal language in an association
   design, unmarked Abstract/Conclusion claim). At the end, three reviewer objections aimed
   at decision ids, answered by the researcher (`objection_response`).
3. **Real manuscript Results reference only real analysis outputs.** Discussion includes the required
   bias/limitations paragraphs. If any artifact is `imported`/`draft`, surface its
   provenance in **Limitations** (FR-G5).
   Apply [Plain Science](manuscript-editing.md) §11 to the draft before mapping.
4. Run the STROBE/RECORD checklist mapping (see `references/checklist-templates.md`).
5. Report inspected/partial/missing/not-applicable items with substantive evidence and
   guideline version. Do not claim complete official coverage from the legacy keyword screen.
6. Map numeric claims to evidence (anchor grammar in `templates/manuscript-template.md`):
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/claim_map.py \
       --manuscript <md> --evidence <evidence.json>
   ```
   stdout JSON (필드명 고정): `{claims:[{text, anchor:{kind:"table|figure|text", id}, sources:[{type:"pmid|doi", id, verified}], status:"verified|unverified|mismatch", emphasis, prespecified, spin_flags:[]}], unmapped:[], spin_summary:{}, document_flags:[]}`.
   Options `--design association|causal` and `--primary-anchor <kind:id>`. `spin_flags` codes:
   `headline_not_prespecified`, `primary_not_headlined`, `causal_language`, `emphasis_unset`;
   `document_flags`: `primary_anchor_missing` (the primary result is not anchored anywhere).
7. That `verified` label does not compare actual numerical cells. Reconcile primary and
   decision-bearing claims with source tables/figures and the actual Methods. Draft
   Discussion using evidence comparison, rival explanations, bias consequences and
   transportability; limitations cannot legitimize unverified results.

**Output:** `manuscript`, `checklist` → `research/11_manuscript/manuscript.md`, `research/11_manuscript/checklist.json`

**Gate:** `gate.manuscript` (soft) — Methods match protocol, every numeric claim references
a table/figure, checklist coverage adequate. *(Remote: `checklist_map` can deepen Step 11.)*

---

## Step 12: Submission Package

**Purpose:** Compile all artifacts for journal submission.

**Entry:** `manuscript` [req], `checklist` [req]; `gate.manuscript` (soft).

**Process:** compile manuscript, tables, figures, supplements; generate the checklist
report and an audit-trail (provenance) summary; verify all gates approved; format per the
target journal's guidelines if specified. Use [Plain Science](manuscript-editing.md) §12
for word limits and reconcile the final abstract with the verified results.

**Compliance advice (FYI only — never a gate, never a blocker):** read
`research/.system/compliance-checklist.json` and, if any item is unchecked, add ONE advisory
line to the package summary — e.g. "제출 전 확인: 자기 점검 항목 중 N개가 미확인
상태입니다 (IRB 승인, …). 대부분의 저널이 Methods에 IRB 승인 정보를 요구합니다."
This is the ONLY place the checklist is voiced; the flow never interrogates the user
about IRB or data reality (2026-07-16 D7).

**Output:** `submission_package` → `research/12_submission/submission_package/`

**Gate:** none (final for the initial submission). *(Remote: `integrity_report` optional.)*

---

## Step 13: Revision Loop

**Purpose:** Respond to reviewer comments after submission. **The only re-enterable step.**

**Entry:** `manuscript` [req] valid **+ a `reviewer_comments` material** registered in
`materials.json`.

**Rounds convention:** each reviewer round appends an entry to `steps.13.rounds`:

```json
{ "round": 1, "comments_material": "m-012",
  "response_letter": "13_revision/round-1/response.md",
  "diff": "13_revision/round-1/diff.md", "closed_at": null }
```

**Process:**
1. Parse the reviewer comments into a point-by-point issue list.
2. Decide comply / scoped alternative / reasoned rebuttal for each point; don't perform an
   invalid or irrelevant analysis simply because requested. Apply affected knowledge packs,
   preserve the primary target and label post-hoc changes. For accepted changes, revise and record in
   `13_revision/round-<N>/diff.md`; draft the reply in
   `13_revision/round-<N>/response.md`.
   Apply [Plain Science](manuscript-editing.md) §13 to the reply and revised passages.
3. When the letter + diff are finalized, set that round's `closed_at`. **A new round opens
   a *new* entry — never mutate a closed one.**
4. If a revision bumps `manuscript` (version increase), run `cascade --changed manuscript`
   and apply the result before continuing.

**Output:** `13_revision/round-<N>/` (loops)

**Gate:** none. *(Remote: `reviewer_playbook` can deepen Step 13 if configured.)*

---

## Knowledge Check

시험을 치르지 않는다. 단계 종료 P5 보고에 한 문장으로 무엇을 설명했는지 남긴다.
사용자의 이해나 승인을 관찰하지 않고 확인했다고 기록하지 않는다. 게이트가 아니다 — 이 문장을 확인하지 않았다고
진행을 막지 않는다. 아래 단계만 해당한다.

| Step | 한 문장 |
|---|---|
| 1 | 연구대상, 비교, outcome과 측정 시점을 요약했습니다. |
| 4 | 주요 변수의 역할과 측정 시점, 아직 불명확한 정의를 설명했습니다. |
| 5 | 연구대상, time zero, comparator와 추적 범위의 의미를 설명했습니다. |
| 6 | 추정 목표, 우리 자료에서 이 방법을 추천하는 이유와 한계를 설명했습니다. |
| 9 | 분석대상이 만들어진 과정과 주요 데이터 처리의 영향을 설명했습니다. |
| 10 | Primary estimate의 불확실성, 가정과 실제 수행한 sensitivity 결과를 설명했습니다. |
| 11 | 설계와 결과가 허용하는 주장 및 남은 해석의 한계를 설명했습니다. |
