# Native evidence review — 2026-09-13

**Result: PASS.** I found no actionable scientific or internal-consistency error in the frozen followup report and its declared local evidence.

Checks completed:

1. Recomputed from the frozen reference and retrieval JSON: baseline `3368` IDs with `9/10` eligible and `11/12` total reference hits; outcome-removed `4000` with `10/10` and `12/12`; indexed publication-type arm `1326` with `10/10` and `12/12`. The indexed/outcome-removed comparison is `970` overlap, `356` indexed-only, and `4356` union. Baseline is a subset of the outcome-removed arm, consistent with the stated `+632` records.

2. The AUGUSTUS diagnostic has PMID `30883055` in index, population, intervention, and design blocks, but zero IDs in the outcome and full-query responses. The retained XML abstract describes bleeding and a composite of ischemic events, without the required stroke/systemic-embolism terms; the exclusion is therefore attributable to the outcome block and is not an injected retrieval result.

3. The frozen sample-selection file has 20 IDs per arm and 59 unique IDs. The final rows contain 59 complete PMID/title/reason/evidence/url records, and the summaries reconcile to baseline `2/17/1`, sensitive `2/18/0`, and indexed `3/13/4` (relevant/not relevant/unresolved). Borderline records are handled consistently with the declared metadata-only uncertainty rule: `25925842`, `31806216`, `39918467`, and `29129251` remain unresolved where the abstract does not establish the specified stroke/systemic-embolism endpoint; `27595682` is relevant with an explicit stroke/systemic-embolism treatment contrast; `21172721` is not relevant because its randomized study reports feasibility/safety endpoints rather than the declared outcome. No full-text conclusion is required by the frozen scope.

4. Actual ID-set checks confirm PMID `27595682` is absent from the indexed arm while present in baseline and outcome-removed arms. PMID `39225267` is present in all three arms, and its local metadata publication types omit the literal `Randomized Controlled Trial` label (`Clinical Trial, Phase III`, `Equivalence Trial`, etc.); the report correctly makes no OCEANIC missed-paper claim.

5. The limitations are accurately bounded: post-hoc known-reference work rather than independent holdout, no new 3-case/30-per-case/global-precision claim, and a direct E-utilities experiment rather than a runtime/helper integration. I found no runtime-change claim.

6. The request ledger has 11 actual attempts against the frozen 80-attempt cap. The four provenance hashes for locally retained raw files match `test-runs/search-followup-20260913/`, and the retrieval, selection, screening, diagnostic, and provenance artifacts agree on IDs and counts.

No minimum fix is indicated. This review does not infer evidence beyond the declared abstract/metadata and archived-response scope.
