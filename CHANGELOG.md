# Changelog

## Unreleased

## 0.8.3

- Default scientific writing to English even when notes are in Korean. Record explicit
  language choices and surface conflicts with journal requirements.
- Ship the updated Plain Science guide for Claude Code and Codex.

## 0.8.2

- Expand Plain Science with worked revisions of full paragraphs, a structured
  abstract and its short form, and examples of how word choice changes a claim.
- Ship the same guide and references for Claude Code and Codex. Add
  [12 manual review cases](docs/plain-science-review-cases.md) for comparing revisions.

## 0.8.1

- Bundle Plain Science for Korean and English drafting, abstract editing and reviewer
  replies in Steps 11–13. Preserve source bindings and researcher decisions. The
  Markdown editor is also independently installable from `skills/plain-science`.
- Include the same writing references in the self-contained Codex distribution.

## 0.8.0 - 2026-09-24

Response to the 0.6.0 field retrospective (ISSUE-20260921): the researcher decides and
states why; the skill supplies the evidence. Shared names and rules: docs/contract-0.8.0.md.

### Added

- Data class `real | supplied_synthetic | generated_fake` with recorded provenance.
  Researcher-supplied synthetic/public data runs through the regular Steps 9–13 with a
  `SYNTHETIC/PUBLIC DATA — provenance` watermark; skill-generated fake data stays in
  rehearsal. Hard gates store the data class they were approved under; a mismatch or
  missing provenance counts as not approved (`gate_problems`).
- Non-blocking `validate` warnings: unconfirmed step transitions, completed steps without
  artifact or SUMMARY.md, rehearsal output without checkpoint, missing synthetic watermark.
- Step transitions: `decision_tool transition`; the transition question may be skipped only
  within an explicit, recorded `continuous_run` scope. Level C bundle warning via
  `--question-ref`. `decision_tool show` and `progress_renderer table` put decisions and the
  progress table into the chat report. Desk probe recorded as `DESK_PROBED`.
- Deliberation structure: decision chain (`--because`, `--evidence`, `show --why`, `stale`),
  prior before reveal (`--prior`, `changed_after_reveal`), engagement dial
  (`peer` default / `guided` / `fast`), falsification conditions and reviews, reviewer
  objection responses, assumption cards with researcher sign-off and worry ranking
  (`assumption_tool.py`), consequence preview on generated fake data
  (`candidate_preview.py`), pre-declared specification grid (`spec_grid.py`), and claim
  emphasis marks with spin flags in `claim_map.py`.
- Descriptive estimators: proportion difference (Wilson, Newcombe method 10, log RR),
  direct standardization, symmetric Kitagawa decomposition.
- External analysis registration (`engine: external`, `external_analysis.py register`):
  code, test, review and result hashes bound into `real_results` and re-checked by the judge.
- R g-computation targets ATT and ATC and categorical covariates (gcomp rows only).
- Material intake lists codebook/dictionary siblings; `query_guard --op pairs` ranks live
  variable-pair structure without cell counts. S2 discovery runs inline without another skill.

### Fixed (review and behavioral test)

- Two adversarial review rounds and a behavioral dialogue test: watermark detection follows
  the loader's parsing; external evidence paths are confined and bound exactly; the
  falsification exemption applies only to a same-field Level C decision in force at T0;
  decision chains do not flag a replacement as stale; the specification grid is anchored in
  the audit and refuses without a declaration or result time; narrower causal-verb lexicon.
- `decision_tool falsify` attaches a condition to an already recorded decision;
  `data_class_unattested` warns when the data class was not attested by the researcher.

### Changed

- Statistical choices are presented as a 2–3 candidate table and chosen by the researcher;
  one Level C decision per question. Completion reports carry the progress table and the
  decision evidence, not only paths.
- Manuscript language is a Level B decision at Step 11 (default: the researcher's language).
- Telemetry table states that decision, provenance and deliberation events are never sent.
- Documented the AUGUSTUS outcome-block omission with frozen AF query comparisons,
  complete ID evidence and60 screening entries (59 papers). No runtime change or global
  recall claim; see docs/search-followup-2026-09-13.md.

Verification: docs/verification-0.8.0.md (967 tests, host probes, hand calculations,
review rounds, behavioral dialogue test and its open limits).

## 0.7.0 - 2026-09-12

### Added

- Offline search evaluation against frozen reference sets: primary and seed-connected
  new citation recovery, reviewed identity crosswalks, separate index probes, explicit
  denominators and incomplete states. Artifact hashes check consistency; the helper
  revision remains a caller-declared value. No global recall or relevance guarantee.
- R Firth logistic conditional OR with penalized profile-likelihood intervals; Python
  exchangeable binomial/logit GEE with cluster sandwich uncertainty; R numeric-covariate
  PMM imputation with Rubin/Barnard–Rubin pooled conditional logistic OR. Exact supported
  combinations and inference limits are documented in execution-support.md.
- Optional R dependency manifests and the evaluator in the generated Codex package.
  CI installs scoped Firth/MICE dependencies so numerical tests can execute.

### Fixed

- Long NCBI Eutils requests use form POST with the same PHI screening, secret redaction,
  dates and per-attempt budget. A transport without POST fails before network access.
- MeSH exact descriptor matches take precedence over same-name qualifiers and
  pharmacological-action records; ambiguous descriptors remain unresolved.
- GEE CSV cluster identifiers retain leading zeros; the public analysis specification
  receives the R backend’s resolved estimand target and measure.


## 0.6.0 - 2026-09-12

### Added

- Auditable high-recall search helper: reviewed MeSH/free-text concept blocks, NCBI
  descriptor lookup, PubMed pagination/date partitioning and checkpoints, known-paper
  recovery accounting, and bounded Europe PMC backward/forward citation tracing.
  Query/index coverage, failed retrieval and budget limits are distinct from global recall.
- Native Codex `researchfellow` package generated from the shared research skill,
  with portable runtime paths and explicit host capability boundaries.
- Reusable `skill-dialogue-test`: real Codex CLI conversations, exact-session resume,
  route/usage records, admission budgets, file-change evidence and timeout accounting.
- Isolated rehearsal initialization, decision/checkpoint continuity, manuscript
  revision snapshots, SHA-256 records and actual unified diffs.
- Result-bound rehearsal RR/OR tables and confidence-interval forest plots.
- Independent numerical acceptance oracle and regression fixtures.
- Manuscript PDF/DOCX delivery guidance: deliver the requested paper with actual
  tables/figures, preserve source values, inspect rendering and retain synthetic labels.
- Operational-definition harness and protocol/SAP/Methods prompts: reproducible cohort
  entry, treatment identity/assignment/timing and crossover, endpoint ascertainment and
  out-of-hospital capture, and clinically/causally justified desired versus measured
  adjustment sets. Synthetic generator rules remain distinct from hypothetical protocols.

### Fixed

- Search completion now checks distinct IDs, pending metadata and unprocessed work.
  Date-range and per-direction citation checkpoints survive interruptions; MeSH entry
  terms map to preferred descriptors, and native Europe PMC MED IDs retain PMIDs.
  Unresolved headings and genuine truncation return incomplete status; HTTP retries
  and MeSH lookup count against request budgets.
- Synthetic-data safeguards no longer leave labeled practice Abstract/Results/
  Conclusions empty. Promotion into real manuscripts remains prohibited.
- Method recommendations distinguish conditional model coefficients from standardized
  marginal contrasts and verify the exact supported execution route.
- Dormant time-varying Cox helpers are explicitly not advertised as supported execution.
- Presentation reads real R result-unit aliases and nested bootstrap diagnostics;
  percentile intervals need not contain the point estimate. Path/symlink and provenance
  checks prevent rehearsal tools from writing into real-study output.
- Codex runtime resolves requirements from an installed standalone package; explicit
  `RF_CONFIG_DIR` and `RF_TELEMETRY_DISABLED=1` support isolated/offline use without
  fabricated consent. Each dialogue call uses a workspace-local temporary directory.
- Build provenance is content-addressed rather than tied to mutable Git HEAD, allowing
  generated-package drift checks after commits and in source archives. CI checks drift.
- Installation/onboarding docs cover both hosts and consistently distinguish practice
  manuscripts from real results; tests no longer pin an obsolete plugin version.

### Verification and limits

- Synthetic research acceptance A1-A11 met **after correction**: 12 completed Luna/medium
  dialogue calls and 141 distinct targeted tests at acceptance closure. Earlier failures,
  prompted repairs and the partial pilot remain disclosed in
  [the acceptance record](docs/acceptance-0.6.0.md).
- Packaging and search follow-up tests are separate from that behavioral test count.
  The search/definition extension uses functional tests and one separate Grok adversarial
  review, not a repeated manuscript-generation experiment.
  See [search verification and live-service limits](docs/release-search-0.6.0.md).
- This is not validation of actual user satisfaction, all 13 real-study steps, every
  advanced estimator, automatic native skill discovery or journal submission readiness.
- PDF/DOCX output uses available host tooling; no universal publication renderer is bundled.
- The legacy six-source scoping helper remains capped; the new retrieval path is PubMed
  plus Europe PMC citation links, not complete indexing of all medical publications.
  Known-item recovery and completed API pages do not establish zero missed relevant
  papers or systematic-review compliance. See [remaining scope](BACKLOG.md).

## 0.5.0 - 2026-09-12

Plan-driven real/rehearsal analysis, cohort-aware methodology guidance, supported
Python/R execution contracts, source-bound claims and scoped runtime installation.
See the preserved [0.5.0 release record](docs/runtime-release-0.5.0.md).

Later documentation commits added the README hero and changed the 13-step journey
to a numbered text list. Both are preserved in 0.6.0.
