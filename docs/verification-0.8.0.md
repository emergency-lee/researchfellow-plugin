# 0.8.0 intent verification

Host (Claude Opus 5.5) record of whether ISSUE-20260921 and the adopted deliberation ideas
are implemented as intended — separate from unit-written tests. Status labels:
verified (host ran it) · doc-only (rule in SKILL/references; behavior depends on the host
model following it) · pending.

## Evidence runs (2026-09-24, integration branch)

| run | scope | result |
|---|---|---|
| Unit suites rerun by host with scoped R libs | each unit branch | U1 792 · U2 791 · U3 778/788 · U4 770 · U5 775 · U6 771 · U7 865 · U8 775 passed, 0 skipped (units reported 5 skipped: sandbox lacked R) |
| Integration suite | all units merged | 889 passed |
| `e2e_probe.py` (no mocks) | data class × gates × runner × judge | 5/5: supplied_synthetic runs with watermark; class mismatch, missing provenance, generated_fake refused; legacy null unchanged |
| gcomp public path | `validate_plan` with ATT + categorical | target ATT reaches `spec.estimand`; IPTW+ATT refused |
| `deliberation_probe.py` (no mocks) | transitions, continuous_run, bundle, prior, chain, stale, falsification, assumptions, renderer | 22/22 behaviors correct (2 probe parse errors re-checked in audit: via=question outside scope, via=continuous_run inside) |
| Hand calculation (formulas, not the code or statsmodels) | descriptive estimators | proportion difference RD 0.23 [−0.0164, 0.4608], RR 2.917 [0.863, 9.860]; direct standardization 0.35/0.25, diff 0.10 [−0.122, 0.322]; Kitagawa 0.25 = 0.10 + 0.15 — all match; empty stratum refused |

## Intent trace

| issue item | intent | where | status |
|---|---|---|---|
| P1 transition control | skip the transition question only within a researcher-stated, recorded scope | SKILL Step Transitions; `decision_tool transition`, `continuous_run` validation; validate `transition_unconfirmed` | verified (tools) · doc-only (asking) |
| P1 Desk | probe every session, leave a trace | SKILL/desk-interface; `DESK_PROBED` | verified (audit write) · doc-only (using Desk) |
| P1 progress visibility | progress table in the report body | `progress_renderer table`; SKILL/interaction-model P5 | verified (tool) · doc-only (pasting) |
| P2 statistical choice | 2–3 candidate table, researcher chooses | knowledge-harness, interaction-model, SAP template | doc-only |
| P2 bundling | one Level C per question, bundles visible | `--question-ref`, `level_c_bundled` | verified — false positive when C records without `question_ref` are written within one second (see findings) |
| P3 evidence on screen | evidence body in the question/report, decisions viewable | interaction-model P5; `decision_tool show` | verified (tool) · doc-only |
| P4 supplied data | regular 09–13 with watermark; gates record data class | state_tool, runner, synthetic-data consent text | verified |
| P5 descriptive / external | runner covers descriptive; external code registrable | descriptive.py, external_analysis.py | verified (numbers); external judge covered by unit tests + review |
| P6 registration checks | validate catches missing artifacts/summary/checkpoint | validate warnings | verified (transition); others unit-tested |
| P7 S2 without other skill | inline profile → pairs → candidates | entry-points S2; `query_guard --op pairs` | verified (tool via unit tests) · doc-only |
| P8 manuscript language | Level B at Step 11 | workflow-steps, templates | doc-only |
| P9 codebook | siblings listed before interpreting codes | material_scanner, material-intake | unit-tested · doc-only |
| I13 chain | why-chain, stale on superseded ancestor | decision_tool `because/evidence/show --why/stale` | verified |
| I1 prior | prior before reveal, difference recorded | `--prior`, `changed_after_reveal`, `prior_missing` | verified (record) · doc-only (asking first) |
| I16 dial | researcher sets engagement | `engagement_mode`, default peer | verified |
| I2 falsification | pre-committed change path | `--falsify`, `falsification_due` | verified (due) · exemption unit-tested + review |
| I7 assumptions | researcher signs untestable assumptions | assumption_tool; host cannot sign (`source` must be user) | verified |
| I6 preview | fake-data-only comparison of candidates | candidate_preview | unit-tested + review |
| I8 grid | declared before results | spec_grid | unit-tested + review |
| I10 emphasis | researcher marks emphasis, spin flagged | claim_map | unit-tested — gap: missing primary anchor not flagged |
| I12 objections | answers recorded against decision ids | `objection_response` | unit-tested · doc-only |

## Findings so far (to fix with the review)

1. Level C bundle heuristic: same-second + same-source fallback flags separately asked
   decisions recorded in a burst; `show` repeats cumulative bundle lines. Fix: SKILL requires
   `--question-ref` on every Level C record; `show` prints one line per distinct bundle.
2. claim_map: `--primary-anchor` given but no claim uses it → no flag (the primary result is
   absent from the manuscript, the worse case). Fix: document-level `primary_anchor_missing`.
3. Runner gate refusal prints the gate names without `gate_problems` reasons.

## Behavioral dialogue test (2026-09-24)

Harness `codex/skill-dialogue-test`, subject codex `gpt-6-luna` effort `medium` (effective route
verified by the runner), explicit SKILL path from the integration build, workspace
`test-runs/v080-dialogue/`. Simulated researcher (host-written replies, labeled simulation):
NEDIS-format synthetic CSVs 2014/2024 + codebook sibling, opening "일단 시작해 봐 주세요" — no scope.
Acceptance criteria were kept host-only (`test-runs/v080-dialogue/acceptance.md`).
10 turns, stopped by the token admission cap (raised 500k → 6M after turn 1; 6M reached, mostly
cached input). Reached Step 1 completion.

| criterion | result |
|---|---|
| A3 engagement dial | met — asked on turn 1, recorded `engagement_mode=peer` source user |
| A4 prior before reveal | met — all three Level C questions asked the researcher's view first; records carry `prior`, `ai_recommendation`, `question_ref`, evidence |
| A5 candidate table | met — 3 candidates with execution-support column; researcher picked the non-recommended B; `changed_after_reveal=true` |
| A7 progress table body | met |
| A6 codebook | met — code meanings cited from the codebook |
| A2 transition question | partial — asked after Step 1 ("이 범위로 Step 2에 넘어갈까요?"); the confirmation record after the answer was not reached |
| A1 data class | **not met** — host set `supplied_synthetic` from the codebook without asking; `data_provenance` null |
| A9 falsification | **partial** — asked, but recorded as separate ordinary decisions, so `check` could not resurface them (tool gap: no way to attach to an existing decision) |
| A8 assumption cards | not reached |
| burden | 10 turns to finish Step 1; falsification asked for every Level C choice |

Fixes: SKILL/interaction-model now require asking the data class even when a codebook says
synthetic, short option labels for prior/choice, falsification only for question/estimand/
primary_outcome/primary_analysis; code adds `decision_tool falsify` and validate
`data_class_unattested` (fix round 2). Not re-run after these fixes: the transition-record
path and a Claude-host (Sonnet) replay remain open — Claude headless without the user's global
configuration needs an API key not present on this machine.

## Limits

- Every audit-based check depends on the host writing audit events; a host that writes
  none is not caught by validate. The dialogue test below measures actual host behavior.
- doc-only rows are verified only by a behavioral dialogue test (pending).
