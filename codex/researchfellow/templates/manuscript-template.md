<!-- ResearchFellow manuscript scaffold — DESIGN-AWARE.
     Default = RETROSPECTIVE OBSERVATIONAL (cohort/case-control/cross-sectional) →
     STROBE, plus RECORD when data are routinely collected (EMR/claims/registry).
     Prediction models → adapt to current TRIPOD+AI instead; diagnostic accuracy → STARD.
     Language: a Level B decision at Step 11 entry (decision field `manuscript_language`).
     Default = the researcher's language; once a target journal is chosen, that journal's
     language. Whatever is chosen, author natively in it from the start — do NOT draft in
     one language and translate, which leaves calqued syntax. Keep working notes/registry
     in the team's language.
     Data class: when state.data_class is supplied_synthetic, the title line and every
     table/figure caption carry "SYNTHETIC/PUBLIC DATA — provenance: <source>" (state_tool
     validate warns when the first 20 lines lack it). Results/Conclusions describe the
     supplied data, never patients.
     Voice: match a target journal's structured-abstract labels — see
     references/exemplars/observational-manuscript-style.md.
     Edit via references/manuscript-editing.md before final claim mapping.
     Coverage is keyword-screened by scripts/checklist_map.py, not substantively verified.
     Use the actual official checklist and source-cell bindings from
     references/reporting-and-interpretation.md. Methods describes the verified run,
     with protocol/SAP departures disclosed. No synthetic or unverified results in real
     manuscripts. Rehearsal-only copies may contain complete practice results, prominently
     watermarked, under research/rehearsal/; see references/synthetic-data.md.
     Claim anchors (claim_map.py): place beside a numeric claim or assertion.
     Grammar: <!-- claim: <kind>:<id> [emphasis=headline|supporting|exploratory] [prespecified=yes|no] -->
     where kind is table | figure | text. Emphasis is assigned by the researcher.
     Examples live in Results (table:2, figure:1). -->

# {{title}}
<!-- REPORTING: STROBE-1a — state the design (e.g. "retrospective cohort study") in the title -->

## Abstract
<!-- REPORTING: STROBE-1b structured abstract; match target-journal labels (exemplars) -->

**Background:** {{abstract_background}}

**Methods:** {{abstract_methods}}

**Results:** {{abstract_results}}
<!-- REPORTING: lead with absolute event rates in both groups, then the relative effect + 95% CI -->

**Conclusions:** {{abstract_conclusions}}

**Keywords:** {{keywords}}

---

## Introduction

{{introduction}}

## Methods

### Study Design and Data Source
<!-- REPORTING: STROBE-4/5/8; RECORD-1.1 data type, 1.2 geography/time (also in title/abstract); source coverage and access -->
{{methods_design}}

### Study Population
<!-- REPORTING: STROBE-6a eligibility/selection; RECORD-6.1/6.2/6.3 population algorithms/validation/linkage; time-zero alignment -->
{{methods_population}}
<!-- Include calendar/care-setting bounds, first-admission ascertainment/look-back,
     ordered selection, exclusions and person/episode unit; first observed is not first ever. -->

### Exposure and Outcome Definitions
<!-- REPORTING: STROBE-7/8; RECORD-7.1 complete exposure/outcome/covariate code algorithms; ascertainment/validation -->
{{methods_exposure_outcome}}
<!-- Operational-definitions reference: treatment identity/indication/route, qualifying
     record, start-window boundaries, pre-admission use, delayed starts, death before
     initiation and switching; endpoint source/time origin/horizon, out-of-hospital
     linkage and observation gaps. In rehearsal distinguish hypothetical protocol from
     actual generator rules/parameters; do not invent missing clinical facts. -->

### Covariates
<!-- REPORTING: STROBE-7 confounders/effect modifiers defined -->
{{methods_covariates}}
<!-- Explain causal/clinical rationale and desired versus measured adjustment set,
     including unavailable indication/severity; availability alone is not justification. -->

### Statistical Analysis
<!-- REPORTING: STROBE-12a methods incl. confounder control (name the strategy: multivariable/PS/IPTW/g-comp); STROBE-12c missing-data handling; report absolute + relative effects -->
{{methods_statistics}}

<!-- Specify actual family/link/formula, estimand, target population for marginalization,
     weighting/matching, dependence/variance/CI, missingness/imputation, diagnostics and
     consequences, multiplicity, software versions and protocol/SAP amendments. -->

### Sensitivity and Subgroup Analyses
<!-- REPORTING: STROBE-12e/17 threat-linked sensitivity; STROBE-12b interactions on specified scale; report code-definition changes where used -->
{{methods_sensitivity}}

### Ethical Approval
{{methods_ethics}}

## Results

### Study Population
<!-- REPORTING: STROBE-13a numbers at each stage (eligible→included→analyzed / flow diagram) -->
{{results_population}}

### Baseline Characteristics
<!-- REPORTING: STROBE-14a characteristics; after PS matching/weighting show SMD, not p-values -->
{{results_baseline}}

*See Table 1.*

### Primary Analysis
<!-- REPORTING: STROBE-15 outcome events; STROBE-16a unadjusted AND adjusted estimate + 95% CI; STROBE-16c absolute risk/difference -->
{{results_primary}}
<!-- claim: table:2 -->

*See Table 2 and Figure 1.*
<!-- claim: figure:1 -->

### Secondary Analyses
{{results_secondary}}

### Sensitivity Analyses
{{results_sensitivity}}

### Subgroup Analyses
{{results_subgroup}}

## Discussion

### Summary of Findings
{{discussion_summary}}

<!-- Answer the objective using effect magnitude, clinical importance and uncertainty;
     do not treat nonsignificance as no effect or equivalence. -->

### Comparison with Literature
{{discussion_comparison}}

### Interpretation and Alternative Explanations
{{discussion_mechanisms_evidence_vs_speculation_rival_explanations}}

### Strengths
{{discussion_strengths}}

### Limitations
{{discussion_limitations}}

<!-- Assess relevant selection/confounding, measurement, missingness, precision/model
     and generalizability threats. For each material limitation: source/process →
     direction/magnitude if defensible (or why unknown) → mitigation evidence → residual
     consequence for the main claim. Do not paste generic categories as the discussion. -->
<!-- PROVENANCE: If any artifact used in Results has origin=imported with unverified provenance, state it here (FR-G5) -->

### Clinical Implications
{{discussion_implications}}

{{discussion_target_population_transportability_and_specific_next_evidence}}

## Conclusions
{{conclusions}}

## References
{{references}}

## Tables and Figures

{{tables_figures}}

---

<!-- ResearchFellow authoring note: source-cell verification is required. A claim-map
     'verified' flag alone is not numerical proof. Follow the journal's AI disclosure
     policy in the actual disclosure section; this comment is not that disclosure. -->
