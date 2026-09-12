# Search and protocol harness verification — 0.6.0

2026-09-12. This extension was checked without regenerating the previous synthetic
manuscript. It does not retroactively repair that manuscript's operational definitions.

## Adversarial review and corrections

One separate Grok 4.6/high review session completed. Its findings were not a pass:
four high-priority issues concerned lost date-partition progress, distinct IDs below
Count, absent metadata reported complete, and skipped citation directions after a
crash. MeSH entry-term mapping and the requirements tool/network list also needed
correction. The implementation session was resumed to fix these; no second LLM
review or manuscript experiment was run. The host directly inspected the changes
and executed the regression tests rather than accepting worker-reported success.

The corrected helper retains pending ranges and direction/page checkpoints, checks
distinct IDs per partition, retries pending metadata, resolves validated MeSH entry
terms, and reports genuine truncation or unresolved headings as incomplete. Budgets
count actual HTTP attempts including lookup and retries. Native Europe PMC MED IDs
are mapped to PMIDs; other source identifiers are not mislabeled as PubMed records.

## Observed evidence

- Release regression: 629 distinct tests passed. The first full run passed 613 and
  failed 16 R tests because the host omitted its scoped `R_LIBS_USER`; all 16 passed
  when rerun with the existing jsonlite/sandwich library. No test was skipped or
  weakened to obtain this result. Codex build/check, three skill validators and
  `git diff --check` also passed.
- `python -m pytest -q tests/test_literature_search.py tests/test_pubmed_search.py`:
  74 passed (43 new-helper tests and 31 legacy-search tests). Fixtures exercise
  interrupted date/citation traversal, retries, count mismatch, metadata omission,
  native identifier shapes, scope compatibility, query validation and secret redaction.
- Live NCBI MeSH JSON: entry term `Septicemia` resolved to `Sepsis`, descriptor
  `D018805`, NCBI record `68018805`.
- Live PubMed one-PMID connectivity probe: Count 1, unique ID 1, metadata 1,
  known-item recovery 1, four HTTP attempts. A query containing the known PMID is
  deliberately trivial and is **not** an independent clinical recall evaluation.
- Live Europe PMC forward endpoint: HTTP 200, hitCount 159, first page 100 records.
  Parsing that native response recovered 91 MED PMIDs; non-MED records remained
  provider-specific. The backward endpoint returned HTTP 503. Backward traversal
  and failure handling have fixture coverage, but live backward success is unverified.

## Scientific and service boundaries

Retrieval completion applies to the declared query, available index and requested
depth, not all relevant medical literature. PubMed history is not a durable corpus
freeze. Independent known-paper sets, clinical relevance screening, additional
databases and citation-provider gaps remain research decisions. Neither this helper
nor an optional PubMed MCP guarantees zero missed papers or systematic-review compliance.

The four operational-definition areas—cohort entry, treatment assignment/timing,
outcome ascertainment, and scientifically desired versus available adjustment sets—
are routed host reasoning requirements. They are not automatic semantic gates or
newly supported advanced estimators. Unknown clinical facts stay unknown; hypothetical
protocols and executed synthetic generation rules stay separate.
