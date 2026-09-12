# Backlog

## Literature coverage after the 0.7.0 pilot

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
- Completed local0.7.0 pilot: three independently frozen review-based paper sets,
  known-set recovery9/30→29/30; see `docs/search-evaluation-0.7.0.md`. Continue broader
  independent evaluation, investigate unrecovered AUGUSTUS and reduce screening burden.
  Citation-provider failures and incomplete frontiers remain unresolved coverage limits.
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
- Exact Firth/GEE/numeric-covariate MICE routes are locally verified in0.7.0;
  see `docs/advanced-execution-0.7.0.md`. Other combinations, calibrated few-cluster
  inference, time-dependent/competing-risk estimators and broader MI remain unvalidated.
- A reusable publication renderer, if needed beyond the current host-tool workflow.
- Operational-definition checks are host reasoning, not automatic semantic validation.
  The earlier synthetic manuscript was not regenerated after these harness corrections.
