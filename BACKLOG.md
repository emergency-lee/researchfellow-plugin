# Backlog

## Literature coverage beyond 0.6.0

The new `literature_search.py` provides MeSH-assisted PubMed search, pagination/date
partitioning, coverage/checkpoint records, known-paper recovery checks and bounded
Europe PMC citation chasing. The legacy six-source `pubmed_search.py` remains a
lightweight capped scoping tool. Neither promises global zero missed papers.

- Extend database-specific retrieval to other relevant indexes where access permits
  (for example Embase, CENTRAL or discipline-specific sources). PubMed syntax cannot
  be reused unchanged. The old medRxiv first-page token filter is not corpus-wide search;
  other old adapters are also capped.
- Broaden citation-provider coverage and supported identifiers. Europe PMC has index
  gaps and service failures; a failed/empty index must not be taken as no relevant papers.
  Review unexpanded citation frontiers.
- Evaluate clinical recall on independent relevant-paper sets across varied questions,
  not just frozen functional fixtures and API smoke checks. No repeated manuscript-
  generation experiment is needed for this work.
- Add a separately scoped systematic-review workflow if requested: protocol/registration
  as applicable, screening adjudication/exclusions, multiple reports per study, full-text
  access and retraction/correction/update audit. Host guidance is not automatic PRESS,
  PRISMA-S or evidence-sufficiency certification.
- Very large PubMed sets need defensible date scope; an unsplittable over-limit day
  remains explicitly incomplete. Budgets and provider indexes always bound retrieval.

A PubMed MCP is optional infrastructure, not a solution to search quality/completeness.
The built-in direct APIs do not require it.

## Other unvalidated surfaces

- Native automatic Codex skill discovery, as distinct from explicit-path test runs.
- Actual user satisfaction and real-data13-step studies/journal submission.
- Separate numerical execution fixtures for advanced estimators currently unsupported;
  knowledge-based recommendations are not execution validation.
- A reusable publication renderer, if needed beyond the current host-tool workflow.
- Operational-definition checks are host reasoning, not automatic semantic validation.
  The earlier synthetic manuscript was not regenerated after these harness corrections.
