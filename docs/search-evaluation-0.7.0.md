# Search evaluation — 0.7.0

On 2026-09-12, the corrected helper recovered 29 of 30 eligible papers in three frozen, selected review-based reference sets, compared with 9 of 30 at baseline. This is known-set recovery, not global recall. Primary retrieval completed for all three corrected runs; citation retrieval remained incomplete.

| Question | Listed / eligible | Baseline eligible hits | Corrected primary hits | New eligible citation hits | Corrected primary IDs |
|---|---:|---:|---:|---:|---:|
| Sepsis / vasopressor timing | 13 / 13 | 0 | 13 | 0 | 2316 |
| AF / oral anticoagulation | 12 / 10 | 9 | 9 | 0 | 3368 |
| ED / high-sensitivity troponin | 7 / 7 | 0 | 7 | 0 | 2198 |

## Design and provenance

- Reference: 32 papers, of which 30 met the declared scope. RIVER and ENVISAGE-TAVI AF remain explicitly out of scope, not erased. The AF all-reference recovery is 11/12; its eligible recovery is 9/10. Papers are the counting unit, not independent clinical studies.
- Five selected reviews supplied included-study lists. The reference curator and query author worked in separate contexts; the query author received questions and dates, not reference IDs/titles. The host cross-checked all 32 PMID–DOI pairs. No external clinical expert adjudication was performed.
- Reference SHA-256: `a6a144e5bbdda68494e9180385d4e2676f12a4ec6ab60aba20b16df1f558c35a`. Query plans were independently frozen before the baseline run. The date scope was 1900-01-01 through 2025-12-31.
- The first two questions guided two implementation repairs. Troponin results were hidden until the corrected search source was frozen and independently reviewed. No further query tuning followed the held-out result. These are a small convenience sample, not an externally validated benchmark.
- The search plans were unchanged. Descriptor resolution changes the compiled fielded query in sepsis/AF; the corrected run records that exact compiled query separately. Old checkpoints were not resumed. Live before/after observations also share possible index/time effects.
- Each citation run was a new run, seeded with the numerically smallest five primary PMIDs. Only connected citation edges count as additional retrieval. Seeds and second-run-only primary IDs do not count as new citations. No reference IDs were injected into search/seeds.
- A separate post-search NCBI esummary batch per question confirmed all 32 listed PMIDs were indexed. Index probes never augment the retrieval set. The eligible denominator remains 30.

## Repairs and residual limitations

Long NCBI Eutils requests now use form POST; the former GET failed with HTTP 414 on the sepsis query. The same query succeeded with POST in a direct diagnostic. MeSH resolution now selects a unique exact descriptor even when a same-name qualifier or pharmacological-action record appears first. Nondescriptors and ambiguous descriptor matches remain rejected. PHI checks, API-key redaction, retries, date scope and request accounting are preserved. A get-only transport cannot silently downgrade a required POST.

AUGUSTUS (PMID [30883055](https://pubmed.ncbi.nlm.nih.gov/30883055/)) remained unrecovered in AF despite confirmed index presence and completed primary retrieval. The precise query-block/NCBI-interpretation cause was not established; it is not classified as absent from PubMed. This residual query investigation belongs in the next evaluation cycle.

Citation runs collected 62, 1,254 and 261 edges, respectively, but recovered no additional eligible reference papers. Europe PMC 5xx failures and bounded unfinished work remain explicit. No claim of complete citation coverage or zero relevant citations follows.

## Request accounting

The original plan allowed 200 search HTTP requests per question. Initial failed/incomplete baseline runs consumed part of that allowance. Before corrected execution, the plan explicitly added one repair pass: baseline primary ≤80 plus corrected primary ≤80 and new citation run ≤120, total ≤280 per question. Citation-provider requests are capped at40 within the latter120. No further search pass was made.

| Question | Baseline primary | Corrected primary | Corrected citation (including repeated primary) | Total |
|---|---:|---:|---:|---:|
| Sepsis / vasopressor timing | 33 | 69 | 109 | 211 |
| AF / oral anticoagulation | 75 | 79 | 118 | 272 |
| ED / high-sensitivity troponin | 27 | 63 | 100 | 190 |

Search HTTP total: 673. Post-search index probes: 3 separate HTTP requests. Reference curation and the earlier transport/MeSH diagnostics are separate preparation records, not hidden primary hits. Every final search was within its declared cap.

## Sample relevance

Ten primary IDs per question were drawn without replacement from numerically sorted IDs using seed20260912; the protocol was fixed before sample inspection. Title/abstract screening was performed by the host model. Uncertain rows remain unresolved.

| Question | Relevant | Not relevant | Unresolved | Sample N |
|---|---:|---:|---:|---:|
| Sepsis / vasopressor timing | 0 | 10 | 0 | 10 |
| AF / oral anticoagulation | 1 | 9 | 0 | 10 |
| ED / high-sensitivity troponin | 1 | 5 | 4 | 10 |

These small samples reveal substantial screening burden. They do not estimate global precision. For troponin, four abstracts did not establish the required assay or index-MI accuracy separately from composite follow-up outcomes; they were not silently dropped or labeled irrelevant.

## Reproduction and verification

Use the delivered evidence folder from its own working directory:

```sh
python evaluate_search.py --reference reference-frozen.json --runs corrected-runs.json --output recomputed.json
```

The evidence bundle retains IDs, exact queries, dates, seeds, citation edges, completion/failure states and request ledgers. Abstract text and contact fields are omitted from the handoff copy; artifact hashes and manifests are regenerated for that copy, with original-file hashes preserved separately. Raw review XML is not bundled. Source URLs and reviewed bibliographic facts remain available.

Parent verification: search92 tests; evaluator28 tests; full integrated suite764 tests, no skips. Final independent reviews used native Codex Luna/medium in separate contexts from Grok4.6/high implementation. The generated Codex evaluator successfully processed all three real cases with stdlib Python and rejected malformed input (exit1, no new output). Manual ID-set counts matched the evaluator. Artifact hashes establish file consistency; `helper_sha` is explicitly caller-declared, not authenticated execution provenance.

## Review sources

- [Early norepinephrine for patients with septic shock: an updated systematic review and meta-analysis with trial sequential analysis](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12057179/fullTextXML)
- [Extremely early initiation of vasopressors might not decrease short-term mortality for adults with septic shock: a systematic review and meta-analysis](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11769887/fullTextXML)
- [Comparative Analysis of the Net Clinical Benefit of Direct Oral Anticoagulants in Atrial Fibrillation: Systematic Review and Network Meta-analysis of Randomised Controlled Trials](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12090073/fullTextXML)
- [Efficacy and Safety of Direct Oral Anticoagulants for Stroke Prevention in Older Patients With Atrial Fibrillation: A Network Meta-Analysis of Randomized Controlled Trials](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC10727327/fullTextXML)
- [Performance of the 0-Hour/1-Hour Algorithm for Diagnosing Myocardial Infarction in Patients With Chest Pain in the Emergency Department — A Systematic Review and Meta-Analysis](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC9168511/fullTextXML)

## Followup — 2026-09-13

The [separate AF followup](search-followup-2026-09-13.md) isolated the AUGUSTUS miss to
the required outcome block and compared recovery with screening burden. The figures
above remain the historical0.7.0 results; the post-hoc followup is not a new independent
three-question validation.
