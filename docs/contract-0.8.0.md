# 0.8.0 shared contract — ISSUE-20260921 response

Source issue: `/Users/sjlee/Projects/researchfellow/ISSUE-20260921.md` (0.6.0 field retrospective).
User decisions (2026-09-24, human-interview `researchfellow-issue0921-20260924`): three
data classes with regular 09–13 folders and watermark; transition question skipped only
with an explicit recorded scope; candidate table + researcher choice + Level C bundle
warning; external-analysis registration + minimal descriptive estimators; publish on
completion. This file is the single source for names, fields and exit codes shared by
more than one script. Scripts must not invent variants of these names.

Principle unchanged: hard gates (3) and consent are the only blocks. Everything new below
is either a record, a warning, or an explicit opt-in — never a new wall.

## K1. Data class (state.json)

Top-level keys added to `templates/project-init.json`:

```json
"data_class": null,
"data_provenance": null
```

| value | meaning | where outputs go |
|---|---|---|
| `null` | not declared yet | legacy/undeclared projects are judged exactly as `real` |
| `real` | real clinical data (may contain PHI) | regular 09–13 folders |
| `supplied_synthetic` | synthetic, public or published-de-identified data **the researcher brought** | regular 09–13 folders, watermarked (K3) |
| `generated_fake` | data the skill generated (`synth_builder.py`) | **never** in the main state — rehearsal tree only |

`data_provenance` (object, required when `data_class` is `real` or `supplied_synthetic`
and any hard gate is approved):

```json
{"source_description": "NEDIS-format synthetic generator v20260305, 2014/2024 10k rows each",
 "source_path": "00_materials/m-003/nedis_2024.csv",   // optional, project-relative
 "sha256": "<hex>",                                    // optional
 "attested_at": "ISO8601", "attested_by": "user"}
```

`source_description` is free text but is PHI-screened by the host before writing
(same as any intake text). `attested_by` is always `"user"`; the host never attests.

## K2. Hard gate approval carries the data class

The three hard gates keep their individual confirmation. Their meaning becomes
"the data source has been identified and recorded (provenance attested) and the
gate-specific condition holds". An approved hard gate entry in a project whose
`data_class` is non-null must carry the same value:

```json
"gate.feasibility": {"status": "approved", "type": "hard", ..., "data_class": "supplied_synthetic",
                      "approved_at": "ISO8601"}
```

`state_tool` rules (v3 schema):
- `data_class == "generated_fake"` in the main state → validate **violation**
  `generated_fake_in_main_state`.
- `data_class` non-null, a hard gate `approved` without `data_class` or with a different
  value → that gate counts as **not approved** in `can-enter`/`gate-check`
  (`missing_hard_gates` item suffixed reason `gate_data_class_mismatch` in a separate
  `gate_problems` list). This is not a validate violation (validate must stay exit 0 so
  legacy repair is possible).
- `data_class` non-null and any hard gate approved but `data_provenance` missing or
  lacking `source_description`/`attested_at` → same treatment, reason `provenance_missing`.
- `data_class == null` → current behavior (gate records without `data_class` are accepted).

Audit: `GATE_APPROVED.details.data_class` and `PROVENANCE_ATTESTED.details.data_class`
(host writes). Telemetry is unchanged (no data class is sent).

## K3. Runner and results for supplied_synthetic

- `analysis_runner.py --mode real` is the regular-pipeline run for both `real` and
  `supplied_synthetic`. It reads `data_class` from state (null → `real`).
  `generated_fake` state → exit 1. The in-band `is_synthetic` refusal is unchanged.
- Every new real-mode `results.json` carries `"data_class": "<real|supplied_synthetic>"`.
  For `supplied_synthetic` it also carries
  `"watermark": "SYNTHETIC/PUBLIC DATA — provenance: <source_description>"` and the
  stdout banner prints it.
- `state_tool` result judge: if the results envelope has `data_class` and state
  `data_class` is non-null and they differ → results not valid, reason
  `data_class_mismatch`. Missing `data_class` in results is accepted (pre-0.8 results).
- Manuscript watermark check (validate **warning**, not violation):
  `data_class == "supplied_synthetic"` and `11_manuscript/manuscript.md` exists and its
  first 20 lines do not contain `SYNTHETIC/PUBLIC DATA` → warning
  `synthetic_watermark_missing`.
- 계명 1 (synthetic numbers never enter a real manuscript) applies to `real` projects and to
  `generated_fake` data. A `supplied_synthetic` manuscript is itself labeled synthetic.

## K4. Validate warnings (new output key)

`state_tool.py validate` output gains `"warnings": [...]` (always present, may be empty).
Warnings never change the exit code and never affect `check_real_data_gates`.
Each warning: `{"code": "...", "detail": "...", ...context}`. Codes:

| code | condition |
|---|---|
| `transition_unconfirmed` | K5 rule below |
| `completed_step_missing_artifact` | step status `completed` (not `imported`/`skipped`) and none of that step's produced artifact paths exists on disk (artifact → path table in state-machine.md) |
| `completed_step_missing_summary` | step status `completed` (1–12) and `<step folder>/SUMMARY.md` missing, while `rehearsal.active` is false |
| `rehearsal_checkpoint_missing` | `rehearsal.active` true, at least one file under `rehearsal/analysis/`, and no `rehearsal/.system/checkpoint.json` |
| `synthetic_watermark_missing` | K3 |

## K5. Step transitions and continuous run

Audit event `STEP_TRANSITION_CONFIRMED`:

```json
{"timestamp": "...", "event": "STEP_TRANSITION_CONFIRMED", "step": 6,
 "details": {"from_step": 5, "to_step": 6, "via": "question" | "continuous_run", "decision_id": "d-0007" | null}}
```

Appended by `decision_tool.py transition --project-dir P --from N --to M`:
- if a `continuous_run` decision (below) covers `M` (through_step ≥ M) and was recorded
  before now → `via=continuous_run`, `decision_id` = that record's id;
- otherwise `via=question` (the host calls this only after the researcher answered the
  transition question). Exit 0 on append; exit 1 on bad args/project dir.

`continuous_run` decision: `decision_tool.py record --field continuous_run --level B
--source user --chosen through_step:N --step <current>`. Validation in `record`:
`--source` must be `user` and `--chosen` must match `^through_step:(1[0-3]|[1-9])$`,
else exit 1 with an error naming the rule. A later `continuous_run` record replaces
the earlier scope (latest wins); `--chosen through_step:0` is not allowed — to revoke,
record `through_step:<current step>`.

`transition_unconfirmed` (state_tool validate warning): for each `STEP_STARTED` event
for step M > 1 that has an earlier `STEP_COMPLETED` for any step N < M, there must be a
`STEP_TRANSITION_CONFIRMED` with `to_step == M` between the latest such STEP_COMPLETED
and that STEP_STARTED, **or** a `continuous_run` decision recorded before that
STEP_STARTED whose `through_step ≥ M`. Otherwise warn with `{from_step, to_step,
started_at}`. The very first STEP_STARTED of a project and steps entered by
`imported`/reverse-fill are exempt. Timestamps compare as ISO8601 (Z or offset).

## K6. Level C bundle warning and question reference

`decision_tool.py record` gains optional `--question-ref <slug>` (`^[a-z0-9_]{1,40}$`),
stored as `question_ref` (null when absent). After appending a `level=C`,
`kind=decision` record, find other `level=C`, `kind=decision` records that share
the same non-null `question_ref`, or (when `question_ref` is null on both) the same
`at` second and `source`. If any exist: output gains
`"warnings": [{"code": "level_c_bundled", "with": ["d-0001", ...]}]` and the audit gets
`DECISION_BUNDLE_WARNED {"decision_ids": [...all including new], "step": N}`.
Recording still succeeds (exit 0). Output without a warning has `"warnings": []`.

## K7. Researcher-visible views

- `decision_tool.py show --project-dir P [--step N]` → stdout **markdown** table
  `| id | step | level | field | chosen | source | at |`, newest last, plus a line per
  bundle warning. No JSON wrapper. Masked values stay masked. Exit 0 (empty table if none).
- `progress_renderer.py table --project-dir P` → stdout markdown of the same step-progress
  table used in `PROGRESS.md` (13 rows), for pasting into the P5 report. Same
  fire-and-forget exit-0 contract as `render`. A `data_class` line above the table when
  non-null (`Data class: supplied_synthetic — <source_description>`).

## K8. Desk probe record

`desk_server.py --probe-headless [--project-dir P]`: unchanged stdout. When
`--project-dir` is given and the project's `.system/` exists, append audit
`DESK_PROBED {"likely_headless": bool}`. Never fails the probe because of the audit write
(stderr note only).

## K9. External analysis registration (engine: external)

For analyses the runner does not execute (host- or delegate-written code, reviewed
outside the runner). Registration never runs the code; it binds verified evidence.

`10_analysis/analysis-plan.json` may declare:

```json
{"engine": "external",
 "external": {
   "code_files": ["analysis/kitagawa.py", "analysis/tables.py"],
   "test": {"command": "pytest analysis/tests -q", "summary": "39 passed", "passed": true},
   "review": {"record_path": "analysis/REVIEW.md", "reviewer": "independent session", "verdict": "pass"},
   "source_results": "analysis/out/results.json",
   "data_path": "00_materials/m-003/nedis_2024.csv"
 },
 "primary_cell": "primary"}
```

Paths are project-root-relative (the directory containing `research/`), or absolute.
`source_results` must be JSON with `result_cells` in the runner's cell format
(each cell: `id`, `label`, `estimate`, optional `ci_low`, `ci_high`, `unit`, `n`).

`external_analysis.py register --project-dir research --plan research/10_analysis/analysis-plan.json`
writes `research/10_analysis/real_results/results.json`: the runner's standard new-contract
envelope (`source=real`, `execution_status=complete`, `result_cells`, `run_id`,
`data_sha256`, `plan_sha256`, `code_sha256`, `results_sha256`, `analysis_spec`,
`data_class`) plus:

```json
"engine": "external",
"external": {"code_files": [{"path": "...", "sha256": "..."}],
             "test": {...as declared...},
             "review": {"record_path": "...", "record_sha256": "...", "reviewer": "...", "verdict": "pass"},
             "source_results": {"path": "...", "sha256": "..."}}
```

`code_sha256` = sha256 of the canonical JSON of the sorted `[path, sha256]` pairs.
Refusals (exit 1, nothing written): missing file, `test.passed` not `true`,
`review.verdict` not in `pass` / `pass_with_notes`, non-finite or missing primary cell,
hard gates not satisfied (same `check_real_data_gates` as `--mode real`), state
`data_class == generated_fake`, input carrying the `is_synthetic` watermark.

`state_tool` judge for `engine == "external"` results: re-hash every code file, the review
record and source results; any mismatch → `stale` (reason `external_hash_mismatch`);
`test.passed` false or verdict outside the allowed set → not valid. Otherwise judged like
any new-contract envelope.

## K10. Descriptive estimators (Python engine)

New `primary_method` values, Python engine only, individual-level CSV input, strict
binary parser for outcomes, no covariate adjustment, no p-values:

| primary_method | required plan keys | cells |
|---|---|---|
| `proportion_difference` | `outcome`, `group` (binary), optional `group_labels` | `p_group1`, `p_group0` (Wilson 95% CI), `primary` = RD p1−p0 with Newcombe hybrid-score 95% CI (method 10), `rr` = p1/p0 with log-Wald CI (absent when a zero count makes it non-estimable, with a `not_estimable` note) |
| `direct_standardization` | `outcome` (binary), `group` (2 levels), `strata` (list of categorical columns), `standard` = `"pooled"` or `{"weights": {stratum_key: w}}` | `std_p_<level>` per group with Wald CI from Σ w²·p(1−p)/n, `primary` = standardized difference with Wald CI; strata with n=0 in a group → error `empty_stratum` (no silent drop) |
| `kitagawa_decomposition` | `outcome` (binary), `group` (2 levels, e.g. period), `strata` | `primary` = total crude difference, `rate_component`, `composition_component` (symmetric Kitagawa; components sum to total within 1e-12); no CI (`ci_available: false, ci_reason: "descriptive_decomposition"`) |

Missing data: `missing_data` `error` (default) or `complete_case` with N reported.
Numerical references: hand-computed fixtures in tests (exact fractions), plus independent
recomputation (statsmodels `proportion_confint(method="wilson")` for Wilson; the Newcombe
formula re-derived in the test from the Wilson bounds).

## K11. Material siblings and pair-structure table

- `material_scanner.py`: when scanning a data file, list files in the **same directory**
  whose names match codebook/dictionary/readme/summary patterns (case-insensitive:
  `codebook`, `dictionary`, `data_dict`, `readme`, `layout`, `schema`, `코드북`, `사전`,
  `변수`, `설명`) with extensions `.txt .md .pdf .docx .xlsx .csv .json`, as
  `sibling_candidates: [{"path": ..., "reason": "name_match:codebook"}]`. Listing only —
  never copied or read without the host asking the researcher.
- `query_guard.py --op pairs [--max-levels 20]`: for every pair of columns with 2..max
  levels, report `chi2`, `df`, `chi2_per_df`, `cramers_v`, `min_expected`,
  `reliable` (`min_expected >= 5`). No cell counts in output. Columns classified as PII
  are excluded and listed in `excluded_pii_columns`. Sorted by `chi2_per_df` desc.

## K12. R g-computation targets and categorical covariates

User decision 2026-09-24 (`researchfellow-gcomp-scope-20260924`): extend the existing
logistic g-computation (RD/RR, ATE, iid refit bootstrap) with

- `target` `ATT` (standardize to the exposed) and `ATC` (standardize to the unexposed),
  in addition to `ATE`. Same measures (RD, RR), same missing-data rows (`error`,
  `complete_case`), same uncertainty `bootstrap_iid_refit_nuisance`. The effect is the
  mean over the target subset of predicted risk under exposure minus/divided by the
  mean under non-exposure, with the outcome model refit in every bootstrap resample and
  the target subset re-selected from each resample. IPTW/overlap/AIPW rows are unchanged
  (they stay ATE/overlap only; ATT/ATC there is still rejected).
- Categorical covariates for **gcomp rows only**: plan key `categorical_covariates`
  (list, subset of `covariates`). Each is treated as an R factor with the most frequent
  level as reference (ties → lexicographically first), levels taken from the analyzed
  data; a level present in only one exposure arm is allowed but reported in
  `diagnostics.categorical_levels`. More than 20 levels → reject `too_many_levels`.
  Non-gcomp rows keep rejecting `categorical_covariates`.
- Independent reference: tests re-implement the point estimate in Python (statsmodels
  logit with the same dummy coding, predict both arms over the target subset) and require
  agreement to 1e-6; bootstrap intervals checked for reproducibility with the fixed seed
  and for containing the point estimate.
- `execution-support.md` row updated by host after verification.

## Ownership (0.8.0 units)

| unit | owns (write) | contract |
|---|---|---|
| U1 state | `scripts/state_tool.py`, `templates/project-init.json`, `tests/test_state_tool.py`, new `tests/test_state_data_class.py` | K1 K2 K3(judge, warning) K4 K5(warning) K9(judge) |
| U2 analysis | `scripts/analysis_contract.py`, `scripts/analysis_runner.py`, new `scripts/external_analysis.py`, new `scripts/descriptive.py`, new `tests/test_descriptive.py`, new `tests/test_external_analysis.py`, existing `tests/test_engine_contract.py` | K3(runner) K9(register) K10 |
| U3 dialogue | `scripts/decision_tool.py`, `scripts/desk_server.py`, `scripts/progress_renderer.py`, their existing tests, new `tests/test_transitions.py` | K5(transition, record) K6 K7 K8 |
| U4 intake | `scripts/material_scanner.py`, `scripts/query_guard.py`, their existing tests | K11 |
| U5 gcomp | `scripts/r_backend.py`, `scripts/r/rf_binary_analysis.R`, `tests/test_r_backend.py`, new `tests/test_gcomp_targets.py` | K12 (contract wiring in `analysis_contract.py` is **U2's** file: U5 reports the exact edit needed; host routes it) |
| host | `SKILL.md`, `references/*.md`, `templates/*.md`, this file, CHANGELOG, codex build | all prose |

Everything else is read-only for units. `tests/conftest.py` and fixtures shared by other
units are read-only; add new fixtures under a unit-named subfolder.
