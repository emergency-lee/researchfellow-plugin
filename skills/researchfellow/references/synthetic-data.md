# Synthetic Data & Rehearsal Mode

Lets a user WITHOUT data experience steps 9–13 end to end ("모의 완주") on a
deterministic, watermarked fake cohort. Rehearsal is practice, never evidence:
its outputs live in a physically separate tree and can never become real
artifacts.

## Which path: data class first

Rehearsal is only for data **the skill generates** (`generated_fake`). If the researcher
brought synthetic, public or published de-identified data and wants to study *that data*,
it is `supplied_synthetic`: it goes through the regular 09–13 folders with the hard gates
confirmed individually, and every output is watermarked
(`SYNTHETIC/PUBLIC DATA — provenance: …`). See the data class section of
[state-machine.md](state-machine.md). Ask which applies before offering rehearsal; never
route supplied data into rehearsal because the gates "look like real-data gates".

## Consent — forced, verbatim (D8)

Keep this consent question separate from an unresolved research-question/primary-
analysis confirmation. If a core scientific choice still needs acceptance, ask it
first and wait; then ask fake-data consent. The user's acceptance of either is not
acceptance of the other. A prior explicit, applicable consent does not need re-asking.

Before generating anything, ask with AskUserQuestion and record the answer:

```
Question: "이 데이터는 완전한 가짜입니다. 파이프라인 연습·검증용이며 논문 결과로
           사용할 수 없습니다. 이 경로의 산출물은 research/rehearsal/에만 저장되고
           09~13 폴더는 비어 있습니다. 가져오신 자료를 연구 자료로 쓰시려면
           '가져온 합성·공개 자료' 경로를 고르세요. 생성할까요?"
Options:
  - "동의하고 생성" — 가짜 코호트를 만들어 전 과정을 연습합니다
  - "아니요" — 실제 데이터가 준비되면 다시 진행합니다
  - "가져온 자료로 진행" — 연구자가 준 합성·공개 자료를 정규 09~13 경로로 씁니다 (supplied_synthetic)
```

On actual consent, initialize the rehearsal with `scripts/rehearsal_tool.py init
--project-dir research --project-name <name> --consented-at <actual ISO timestamp>
--seed <seed>`. If canonical state is absent, this creates the empty planning-state
template; it does not import or approve a real study. If state exists, only its
`rehearsal` field can change. Real steps/artifacts/gates/execution_mode stay untouched.
After generation succeeds, record `SYNTHETIC_DATA_GENERATED {n, seed, consented_at}`
in the rehearsal audit and set `rehearsal.generated_at` to the actual generation time.
Initialization or consent alone is not evidence that data were generated.

Record practice B/C decisions using `decision_tool.py record --project-dir
research/rehearsal` (the existing CLI fields apply). These are canonical-format
decisions in an isolated practice ledger, not approvals for the real study. Include
the actual accepted proposal and the user's reply in the rationale; never synthesize
acceptance. If a scientific choice precedes generation consent, the practice ledger
may be created first; no cohort generation is authorized by that record.

## Pipeline

1. Author `research/rehearsal/synth-spec.json` from `variables.json` + the protocol —
   clinically plausible parameters, schema in `templates/synth-spec-template.json`
   (dists: bernoulli, truncated normal, categorical, uniform, exponential,
   outcome_model(logit), outcome_model_survival(PH exponential + admin censoring)).
2. Generate (consented-at = the timestamp of the consent above):
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/synth_builder.py \
       --spec-path research/rehearsal/synth-spec.json \
       --variables-path research/04_variables/variables.json \
       --output-csv research/rehearsal/synthetic_cohort.csv \
       --output-meta research/rehearsal/synthetic_cohort.meta.json \
       --consented-at <ISO>
   ```
3. Walk the steps against the fake cohort, all outputs under `research/rehearsal/`:
   - extraction plan: dsl_compiler → `research/rehearsal/extraction-plan.sql`
   - QC: qc_checker → `research/rehearsal/qc-report.json`
   - analysis: `analysis_runner.py --mode rehearsal --data-path
     research/rehearsal/synthetic_cohort.csv` → `research/rehearsal/analysis/results.json`
     (no gate checks — rehearsal is practice; output carries
     `"NOT REAL DATA — REHEARSAL ONLY"`)
   - manuscript practice: `research/rehearsal/manuscript-draft.md` (or a `manuscript/`
     subfolder within rehearsal) only — **never**
     `research/11_manuscript/manuscript.md`, and synthetic numbers never enter a real manuscript's
     Results/Conclusions/Abstract (계명 1 unchanged).
4. Every rehearsal output message carries the fake-data label; the dashboard shows a
   separate "연습 모드" badge that never mixes with real progress counts.

## Complete practice deliverables, not empty real-result shells

The prohibition concerns **real research manuscripts**. In this isolated rehearsal
tree, write a complete, visibly labeled practice Abstract (including Results and
Conclusions), Results, Methods, Discussion and limitations from the actual fake-data
run. Do not leave these sections blank solely because the inputs are synthetic.
One prominent document label plus captions/table labels should preserve the boundary;
do not replace scientific explanation with repeated disclaimers. Explain what the
worked example shows, without implying patient evidence or treatment recommendations.
Unverified literature, actual ethics approval and human authorship remain missing,
not plausible invented facts. A mock submission package is explicitly not submit-ready.

Read reporting-and-interpretation.md at presentation/writing. For supported binary
RR/OR results, `rehearsal_report.py --project-dir research --results-path <results.json>`
provides source-bound tables and a forest plot under `rehearsal/presentation/`.
Its Table 1 is an available analysis profile, not a full baseline-characteristics
table; add relevant observed baseline covariates with group denominators/missingness.
For other estimands use the same reporting contract with a suitable verified renderer.
Inspect rendered exports at their intended size. A plot without uncertainty, overlapping
marks, wrong reference or unreadable labels is unfinished, even if its SVG parses.

## Checkpoints and recovery

After each substantial stage, use `rehearsal_tool.py checkpoint --project-dir research
--stage <name> --next-action <one next action> --artifact <relative rehearsal path>`
(repeat `--artifact` for files needed to resume). Keep the research question, accepted
analysis, source paths, known limits and unresolved decision in `rehearsal/SUMMARY.md`.
Use `rehearsal_tool.py status --project-dir research` and the isolated decisions when
resuming. It reports changed/missing file hashes; do not reuse stale results as current.
Do not replay the intake interview or unchanged runtime checks merely because chat
context is new. Check the next hard decision with the user, not every historical one.

Mirror Steps 9–13 as **practice stages**, not real DAG entries. `can-enter` guards real
steps; rehearsal does not approve gates to satisfy it. For mock review, preserve the
previous draft, record each comment → decision → actual edit location, and keep the
primary analysis unchanged unless an explicitly accepted practice amendment is labeled
post hoc. Finish with a practice checklist that distinguishes present/missing/not-applicable.

Before the first manuscript edit in each mock-review round, run `rehearsal_tool.py
snapshot-revision --project-dir research --round <N> --manuscript <relative rehearsal path>`.
After editing, run `rehearsal_tool.py diff-revision` with the same arguments. This saves
immutable `manuscript-before.md`, source hashes and an actual `changes.diff` in
`rehearsal/13_revision/round-N/`; add the reviewer response and explanatory change map
there. “Conceptually retained” and a table of intended edits are not version evidence.
If an earlier round lacks a snapshot, disclose the gap; do not backdate a copy of the
revised manuscript. Preserve that round and begin the next one properly. Checkpoint the
snapshot/diff along with the current manuscript and handoff, so a new session can verify
what changed without the prior chat.

## Schema-safe execution

Use the actual JSON template/schema and CLI `--help` before constructing a new input.
Do not add ad hoc `watermark` keys to a strict analysis plan: label the containing path,
supported notes field if present, and sidecar instead. The runner watermarks results.
The extraction DSL is a restricted grammar, not SQL: do not insert comments unless its
grammar supports them. An invalid schema/DSL is a correctable input error, not permission
to skip QC or claim execution. Split analysis, presentation and writing into manageable
turns when the caller requests stepwise dialogue; normal completion matters.

## Hard rules

- **Triple watermark**: `is_synthetic=1` in-band column + `.meta.json` sidecar +
  rehearsal path. `analysis_runner --mode real` REFUSES any input carrying the
  in-band watermark (exit 1) — a rehearsal file cannot masquerade as real data
  even if copied or renamed.
- Rehearsal emits **no telemetry step events** (the funnel tracks real progress).
- Rehearsal 활동은 real 단계 폴더에 어떤 파일도 쓰지 않는다. 요약이 필요하면
  `research/rehearsal/` 아래에만 저장하며, 생략해도 된다.
- `imported` 상태로 반입된 단계는 완료 무브가 없으므로 `SUMMARY.md`를 만들지 않는다.
- Ending rehearsal: when real data arrives, run the REAL Step 9 flow from scratch
  (gates and all). `research/rehearsal/` may be kept (practice reference) or
  deleted — either way it never feeds the real pipeline.
