# AF search omission and screening burden — 2026-09-13

AUGUSTUS (PMID30883055) was excluded by the required outcome block, not missing from PubMed and not lost during paging. Removing that block recovered all10 eligible AF reference papers instead of9, at a cost of632 more records. A publication-type-only alternative retained these10 but missed a relevant original ROCKET AF subgroup report found in the screening sample. It is not a safe replacement for broader retrieval.

## Frozen comparison

This is a post-hoc development cycle following the0.7.0 evaluation, authorized by the user's `search_followup` decision. The12 listed/10 eligible AF reference papers and their eligibility stayed unchanged. The existing32-paper reference file is preserved with its original SHA. The source was plugin commit `d4b0d7294649b7a4c92798b504333ad37473cf30`; no runtime repair was needed.

Before any followup requests, [the protocol](search-followup-2026-09-13/protocol-frozen.json) fixed two candidates, the original date scope (PubMed pdat1900-01-01 through2025-12-31), a maximum80 HTTP attempts, and random20-paper samples per arm (numeric ID ordering, seed20260913). Queries contain no study names or reference PMIDs. No query tuning followed these results.

| Query | Unique IDs / reported Count | Eligible reference hits | All reference hits | Sample relevant / not relevant / unresolved |
|---|---:|---:|---:|---:|
| Existing P AND I AND O AND D | 3368 / 3368 | 9/10 | 11/12 | 2 / 17 / 1 |
| P AND I AND D, outcome removed | 4000 / 4000 | 10/10 | 12/12 | 2 / 18 / 0 |
| P AND I AND indexed RCT/CCT, outcome removed | 1326 / 1326 | 10/10 | 12/12 | 3 / 13 / 4 |

P and I retain the prior population and intervention expressions. D retains the original free-text/MeSH design expression. The third arm replaces D with `"Randomized Controlled Trial"[Publication Type] OR "Controlled Clinical Trial"[Publication Type]`. It is an exploratory screening-priority candidate, not a validated search filter. All3 current queries completed ID retrieval and returned no warning/error lists. The same-day baseline IDs also matched all3368 IDs in the prior corrected AF checkpoint (symmetric difference0); this equality was checked, not assumed.

## Why AUGUSTUS was missed

Diagnostic requests intersected PMID30883055 with each unchanged block under the same dates. Index-only, population, intervention and design each returned1; outcome and full query each returned0. These diagnostic IDs never enter candidate retrieval counts.

The retrieved abstract names major/clinically relevant nonmajor bleeding as the primary outcome and a composite of ischemic events among secondary outcomes. Neither its title/abstract nor its returned MeSH descriptors supplies the required stroke/systemic-embolism terms. This explains the observed block exclusion; a successful full search cannot compensate for an overly restrictive strategy. The prior report's29/30 remains the historical result. This followup establishes10/10 for AF only; sepsis and troponin were not rerun, so no new three-question30/30 validation is claimed.

## What the burden comparison does and does not support

The broader candidate contains every baseline ID and632 additional IDs (+18.8%). Its20-paper sample did not show better relevance than the baseline. Removing an outcome gate repairs the known omission while increasing the reading queue; it does not solve screening burden.

The indexed candidate has1326 records, but is not a subset of the broader candidate:970 overlap,356 occur only in the indexed arm, and their union has4356 unique IDs. These are post-retrieval set comparisons, not an additional tuned search. In particular, PMID27595682 (ROCKET AF aspirin subgroup analysis) is present in the baseline/broader sets and absent from the indexed set. Its abstract retains the rivaroxaban-versus-warfarin stroke/systemic-embolism contrast, so the host classified it relevant under the frozen question. Ten-of-ten reference recovery did not protect against this missed original subgroup report.

Determine inclusion from the actual ESearch ID set, not just a literal list of publication types: indexing hierarchy/expansion matters. For example, PMID39225267 (OCEANIC-AF) was present in all3 searches even though its fetched metadata did not literally list Randomized Controlled Trial. It is not a missed-paper example.

False positives included rhythm management, device/monitoring studies, reviews, protocols and unrelated populations. PMID16019795 describes aflatoxins (AFs), illustrating acronym ambiguity; a standalone Administration, Oral term also fails to constrain the intervention to anticoagulants. These are vocabulary-review leads, not retrospectively tuned and retested improvements in this cycle.

Sampling produced60 arm entries representing59 unique papers. The host screened20 baseline records; Grok4.6/medium screened40 candidate records without arm identities, then the host read all59 and reconciled classifications. Two candidate decisions became unresolved (PMID25925842 and31806216) because thromboembolic outcomes were insufficiently specified for the declared stroke/systemic-embolism endpoint. Missing abstracts and vague ischemic composites remain unresolved. Original randomized subgroup treatment comparisons can qualify; protocols, risk prediction without a treatment contrast, and same-drug initiation-time comparisons do not answer the declared comparator question. This interpretation is recorded, not disguised as external expert adjudication.

The samples are small and have different membership. Their counts do not establish global precision or a statistically demonstrated improvement. No full-text adjudication, independent clinical expert certification or broad screening validation occurred. Reference papers count as reports, not independent trials or participants.

## Use and reproduction

For this AF question, the outcome-removed candidate is a documented recovery option. Keep broader results and use publication-type information to prioritize screening; never discard the remainder solely because a small known set is recovered. Review acronyms and generic terms in a future separately frozen cycle. Do not silently promote these exploratory queries to global defaults.

[The evidence folder](search-followup-2026-09-13/) contains the exact3 query strings, a reusable outcome-removed JSON plan, full ID responses/translations, the fixed reference, per-block diagnostic responses, request ledger, sample selection and all59 final screening rows with reasons/source links. Raw abstracts/XML are retained locally with hashes, excluded from the committed/handoff copy. Saved data can be checked without live APIs:

```python
import json
from pathlib import Path
r = Path("docs/search-followup-2026-09-13")
ref = json.loads((r / "reference-frozen.json").read_text())
af = next(c for c in ref["cases"] if c["case_id"] == "af_anticoag")
known = {x["pmid"] for x in af["reference_items"] if x["eligibility"] == "eligible"}
for arm in ("baseline", "sensitive_no_outcome", "indexed_rct_no_outcome"):
    result = json.loads((r / f"retrieval-{arm}.json").read_text())["esearchresult"]
    ids = set(result["idlist"])
    assert len(ids) == int(result["count"])
    print(arm, len(ids), len(ids & known))
```

Exactly11 HTTP attempts were made:6 diagnostic ESearch,1 AUGUSTUS metadata fetch,3 candidate ESearch and1 metadata batch for all59 sample papers. No retries or citation requests were required. This direct Eutils strategy experiment is not another full `literature_search.py` integration run. Live replay may change with indexing; archived response hashes preserve this observation.

Verification: parent recomputed every ID count, sample and response hash; independent
native Codex Luna/medium evidence review passed all6 declared axes. Generated Codex
content drift and diff checks passed. Changes are documentation/evidence only; the
previous764-test runtime result is retained and was not rerun for this followup.
