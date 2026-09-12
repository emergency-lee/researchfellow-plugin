# Changelog

## Unreleased

- Documented the AUGUSTUS outcome-block omission with frozen AF query comparisons,
  complete ID evidence and60 screening entries (59 papers). Added known-miss block
  diagnostics and screening-priority guidance. No runtime change or global recall claim;
  see docs/search-followup-2026-09-13.md.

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
