# Medical reporting, interpretation and revision

Read for shells, actual outputs, Methods, Discussion and reviewer work (K13–K16).
Standards improve transparent reporting; checklist completion cannot validate a design
or analysis. Use [method-sources.md](method-sources.md) for official starting points and
[execution-support.md](execution-support.md) for current tool limits.

## K13 — Bind analysis to output to claim

The analysis record must identify data/cohort version, SAP version, exact script/config,
environment, run ID, analyzed population, effect measure/scale, horizon and uncertainty
method. Keep raw/derived patient data local; the host sees only disclosure-safe output.

For each primary or other decision-bearing numerical claim, use
[result-claim-template.md](../templates/result-claim-template.md) or equivalent fields:
run → source file/table → row/column → value/units/precision → manuscript location.
Check actual values, direction, comparison reference, denominator, CI order and scale,
not only the existence of “Table 2.” Derived percentages/rounding need the source cells
and reproducible transformation. Copy estimates from verified output, never infer them
from a p-value, code comment, image label or synthetic example.

Use `claim_map.py --results <results.json> --bindings <bindings.json> --plan <plan.json>`
for numerical verification. In plugin 0.5.0 a table-name mention alone remains unverified;
the binding must match the completed real-mode run, plan identity and actual source cells.
Use the result-claim template for supported rendering/rounding. This checks numeric
consistency, not data authenticity or scientific/causal support. Checklist keyword hits,
a “Limitations” heading and a signature likewise do not establish substantive coverage.
Report unresolved or ineligible mappings honestly; do not promote them to assurance.

## Tables and figures: choose for the estimand

| Output | Required content and safeguards |
|---|---|
| Cohort flow | Eligible → included → analysis populations; exclusions with reasons; overlapping exclusions distinguished; patient vs episode units; missing/weighted/matched subsets reconciled |
| Table 1 | Group n/N, units, mean (SD) or median (Q1–Q3), missing n; baseline windows; pre/post weighting/matching balance and original N; see cohort-information.md. No p-based confounder selection. |
| Primary results table | Analysis population, N/events or appropriate outcome summary; unadjusted and adjusted estimates where meaningful; effect measure, reference, horizon, CI level/method, covariates/model footnote and status label |
| Absolute and relative effects | Same population/horizon when compared; observed risks labeled separately from standardized risks. OR/HR is not a percentage reduction in risk. Survival risks require censoring-aware estimates. |
| Sensitivity/subgroup table | Named threat or modifier, target retained/changed, model N/events, effect/CI, prespecified vs post hoc; interaction rather than comparing subgroup p-values |
| Forest plot | Label each effect/scale/reference and CI; log axis with null 1 for positive ratio measures, null 0 for differences; honest truncated intervals; no mixing incompatible estimands on one unlabeled axis |
| Survival/CIF curves | Correct estimator (KM vs CIF), time origin/unit, CI, group labels, numbers at risk; censoring marks when useful; late unsupported tails not highlighted as precision |
| Continuous association plot | Outcome/exposure units, support over range, reference for relative effects, functional form and CI; no extrapolated tail as observed evidence |
| Balance/weight diagnostics | Before/after covariate balance, meaningful distribution differences, weight tails/PS overlap and armwise ESS; label thresholds as conventions |
| Prediction plots | Calibration over supported risk ranges with uncertainty/data distribution; discrimination separately; decision curve only with defensible clinical thresholds and comparator strategies |

Use journal-appropriate typography, colorblind-safe colors, readable grayscale and labels,
units, footnotes and complete captions. No decorative 3D, smoothing that conceals events,
or misleading axis truncation. Show individual data only when authorized and disclosure-safe;
small-cell suppression and complementary disclosure risks apply to graphics too.

Generate plots/tables from the verified analysis rather than manually transcribing values.
Check the rendered export at submission size for clipping, legibility, axis scale, interval
visibility and cell/label alignment. Prefer vector graphics where accepted; use the target
journal's current raster resolution/format requirements. Don't invent a universal 300-DPI
rule for every asset. A visual check does not replace numerical reconciliation.

## Methods must describe the analysis that actually ran

Start with design, setting/data origin and dates. Cover source/target/analytic populations,
eligibility, exposure/comparator, time zero, follow-up, outcomes, ascertainment/validation,
covariate roles/windows, missingness and exclusions. State sampling, matching, weighting,
clustering and censoring. Explain how study size arose or was planned.

Apply [operational-definitions.md](operational-definitions.md) to the four reproducibility
checks: cohort boundaries/selection, treatment and comparator assignment over time,
endpoint ascertainment, and the desired versus available adjustment set. Cite the
actual definition/code source, not merely a protocol's heading. In rehearsal, separate
the hypothetical clinical setting from the generator's actual assignment/outcome rules;
do not invent clinical facts to make an underspecified synthetic study look complete.

For statistics name the estimand, model family/link, complete covariate functional forms,
contrast/reference, target distribution for standardization, variance/CI method, diagnostics
and their consequences, sensitivity/subgroups/multiplicity, software/package versions and
analysis status. Add route-specific details (weights, imputation, prior, knots, time scale,
validation/tuning) from the selected pack. “Multivariate analysis was performed” is not
an adequate account of an adjusted single-outcome regression.

Protocol/SAP are intended methods; run artifacts show actual methods. If they differ,
resolve coding errors or report an amendment, its timing/reason and effect on interpretation.
Never write MICE because it was planned if only complete cases were analyzed. Do not claim
the data meet assumptions simply because diagnostics were listed in a plan.

Draft Methods with empty placeholders before results if useful; never fill unknown IRB,
sample counts, package versions or verification claims with plausible text. The manuscript
language is a Level B decision at Step 11 entry (`manuscript_language`). Default to
English regardless of input language. Record and honor explicit choices. Surface any
conflict with the target journal's language requirements and retain those constraints.
Write natively in the chosen language. Journal example styles are starting points,
not a substitute for the current article-type instructions.

## Statistical expression

- Report effect size and uncertainty, not just significance. State percentage points for
  risk differences and the unit/time horizon for rates, mean differences and RMST.
- Use appropriate significant digits and consistent rounding from the same source. Exact
  p-values where useful/supported, `p<0.001` rather than `p=0.000`; no p-values fabricated
  from the count-only runner. State two-/one-sided procedure and alpha when relevant.
- A 95% CI is not a 95% posterior probability for this parameter. Credible intervals and
  Bayesian probabilities need their prior/model context. Do not label one as the other.
- A CI crossing the null may include clinically important benefit and harm. Say that,
  rather than “no effect,” “equivalent,” or “a trend” based on a near-threshold p-value.
- “Independent predictor” can obscure residual confounding and model dependence. Prefer
  the exact adjusted association/prediction claim. Model discrimination is not clinical utility.
- Absolute effects from an OR/HR require the appropriate baseline risk/model, population
  and horizon; do not multiply an HR by a crude risk. NNT needs an interpretable causal
  risk difference and horizon; association-derived values need clear qualification.

## K14 — Discussion with scientific insight

Build the reasoning before polishing prose. Use the following chain for the primary finding:

1. **Answer:** what was estimated, for whom, over what horizon, with what uncertainty?
   Connect magnitude to a justified clinical threshold, not only p<.05.
2. **Evidence comparison:** which comparable studies agree/disagree? Check population,
   comparator, era, measurement, estimand and precision before explaining disagreement.
   Avoid vote counting and unsupported “first/largest” claims.
3. **Explanations:** distinguish measured evidence, plausible mechanism and alternative
   explanations (confounding, selection, reverse causation, measurement, chance).
   Ask what observation would distinguish them; mark speculation as such. Statistical
   adjustment or mediation coefficient attenuation is not mechanistic confirmation.
4. **Strengths:** name a design/measurement/analysis feature and the concrete threat it
   reduces; don't use “large sample” or “real world” as a blanket guarantee.
5. **Limitations:** explain consequence for the central inference, not a checklist of nouns.
6. **Implication:** what the evidence supports now, what it does not, and which specific
   next study or measurement would resolve the dominant uncertainty. Avoid reflexive
   “more prospective studies are needed” without a reason or target.

For each material limitation write:
`source/process → bias or imprecision → likely direction/magnitude if defensible →
what mitigation/sensitivity showed → residual consequence for the claim`.

Example structure, **not study findings**: “Treatment may preferentially have been given
to sicker patients, potentially shifting the estimate toward worse outcomes in the treated
group. Adjustment addressed recorded severity, but unrecorded treatment indications remain.
The direction and size of the net residual bias cannot be established from these data.”
Use that directional argument only if the actual assignment/outcome mechanism supports it.
Do not assert all misclassification is toward the null, or that a sensitivity analysis
eliminated bias. If magnitude/direction is unknown, explain why.

Separate internal-validity threats, limited precision, measurement/phenotype uncertainty,
model/analysis limitations and transportability. Compare target vs included populations,
including patients lost through matching, complete-case selection or lack of overlap.
Identify care setting, severity, treatment era, access and exclusions that limit applicability.
Do not claim generalizability to groups absent from the data. Handle imported/unverified
evidence explicitly, but a limitations paragraph cannot make an unverified result valid.

Causal wording requires a justified causal design and transparent assumptions, not simply
an observational ban or target-trial label. Use conditional causal interpretation only
where identification is defensible; otherwise association wording. Conclusions/abstract
must not become stronger than Results and Discussion. No invented novelty, mechanism or
clinical recommendation to make a weak result sound important.

## K15 — Submission and contribution

Use current official STROBE (+ RECORD), TRIPOD+AI or STARD as appropriate; extensions need
their own guidance. Complete a page/section-specific crosswalk with evidence of actual
content, partial/missing/not-applicable status and reasons. Local checklists are machine
item mappings, not full official compliance certification. Address SAMPL and journal requirements
for statistical presentation. Preserve protocol/SAP amendments and code/data availability
constraints; do not fabricate “available on request” access commitments.

At the existing submission compliance advisory, surface unresolved ethics, consent/waiver,
registration where applicable, funding/conflicts, authorship contributions and AI-use
disclosure as appropriate to the journal. The user confirms human authorship and approval;
the assistant is not an author. Do not add unsolicited PHI/IRB interrogation to earlier
steps or submit/contact anyone without authorization. Signing a provenance summary attests
to that record's integrity, not scientific correctness or regulatory approval.

### Manuscript delivery in PDF or DOCX

Resolve the requested artifact from the conversation. A request for the study's
results or manuscript means the research output, not the skill's validation report.
When manuscript format is requested, preserve the existing manuscript language and
use title, abstract, IMRAD, references, tables/figure legends and applicable supplements.
Do not insert a translated executive summary, promotional cover or dashboard unless
requested. Follow a named journal's current article-type rules; otherwise use a
readable general manuscript layout, without claiming journal-specific compliance.

Typeset the accepted source manuscript and include the actual tables and figures,
not merely local-file links. Keep denominators, effect scales, interval methods and
reported values unchanged; layout alone is not a reason to rerun analysis. Preserve
the editable source and identify its version. Move implementation troubleshooting
to a clearly labeled practice appendix, not scientific Methods. Do not invent author
identities, affiliations, citations or declarations to fill a template.

Use an available host PDF/document skill or local renderer; do not assume a bundled
ResearchFellow PDF engine or install new dependencies silently. Check font embedding
rights, render the delivered file, inspect every page for clipping and table/figure
legibility, and reconcile extracted decision-bearing values with the source. Hand
off the actual file at the user's requested destination. Report missing tooling or
incomplete checks rather than calling a file publication-ready.

Rehearsal exports retain prominent synthetic labels, including page headers and
standalone tables/figures, and remain separate from real-study artifacts. Exporting
or copying an authorized labeled practice deliverable does not promote real gates
or authorize journal submission. No watermark removal to suggest human evidence.

## K16 — Reviewer responses and collaborative resume

Classify each request as clarification, correction, additional analysis, changed estimand,
new data or unreasonable/out-of-scope. Recommend comply / partial alternative / reasoned
rebuttal with scientific rationale. Do not automatically perform every requested statistic.
Map issue → response → actual changed location → supporting run/table/decision. New analyses
are labeled post hoc/exploratory where appropriate; preserve the prespecified primary result.
Changing the primary question/population is a C decision, even when a reviewer asked for it.

Reconcile any changed primary value across abstract, Results, tables, figures, Discussion
and supplements. Preserve closed rounds and previous versions. Resume with current accepted
decisions, evidence versions, unresolved questions and one next useful action; don't repeat
the whole interview or re-search unchanged literature. Use dependency-based reassessment
from knowledge-harness.md; no claim that this manual reasoning is already automatic in code.
