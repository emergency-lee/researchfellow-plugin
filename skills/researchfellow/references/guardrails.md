# Guardrails & Gate Rules

## Execution Modes

### Planning Mode (Steps 1-8)
- Synthetic/mock data only
- All outputs carry "NOT REAL DATA" watermark
- Results cannot be inserted into a real manuscript's Results, Conclusions, or Abstract.
  A complete watermarked practice manuscript is allowed only under `research/rehearsal/`
  following [synthetic-data.md](synthetic-data.md); it never satisfies real gates.

### Real-Data Mode (Steps 9-13)
- Step 9 requires feasibility/protocol; fitting real analyses requires all three gates,
  including QC. See state-machine.md for the exact entry rules.
- Gate approval is necessary, not sufficient for manuscript-ready results. Apply
  [execution-support.md](execution-support.md) and verify the actual run/outputs.
- Full audit trail required

## Gate Rules

### Required Real-Data Gates
These gates MUST all be approved before fitting real-data analyses:

| Gate | Purpose | Blocking Rule |
|------|---------|--------------|
| gate.feasibility | Feasibility | Required variable coverage met, time axis available |
| gate.protocol | Protocol Approval | Protocol reviewed and approved by PI |
| gate.qc | Data QC | No critical QC flags, data quality acceptable |

### Gate Approval Criteria

**gate.go-no-go (Go/No-Go)**
- Is the research question clinically meaningful?
- Is a retrospective time axis feasible?
- Is there a supported contribution (including replication/applicability), with bounded novelty?

**gate.novelty (Novelty)**
- Identified gap supported by checked source passages (PMID/DOI or other reliable citation)
- No novelty claims without supporting references

**gate.endpoint (Endpoint)**
- Primary endpoint clearly defined
- Measurement method specified
- Time window for outcome assessment defined

**gate.feasibility (Feasibility)**
- Required variable coverage >= threshold
- Index date and outcome timestamp available
- Cohort definition implementable in data

**gate.protocol (Protocol)**
- All methods sections complete
- Bias mitigation strategies defined
- Statistical analysis approach pre-specified

**gate.qc (Data QC)**
- Zero temporal violations (outcome before index) OR explained/excluded
- No critical coding errors
- Available information supports the planned analysis; fixed executable thresholds are
  operational policies, not universal statistical validity rules

**gate.results (Results)**
- Pre-specified vs exploratory analyses correctly labeled
- No multiple testing issues unexplained
- Effect estimates clinically plausible

**gate.manuscript (Manuscript)**
- Methods match the actual verified analysis; protocol/SAP departures are disclosed
- Numerical claims match actual output cells, units, denominators, horizons and intervals
- STROBE/RECORD checklist coverage adequate
- Limitations section includes required bias categories

## Safety Rules

### Never Do:
1. Insert synthetic/planning-mode results into a real manuscript's Results, Conclusions, or Abstract
2. Generate numeric claims without a source table/figure reference
3. Make novelty claims from absent search hits or citation identifiers alone
4. Allow real-data analysis without required gate approvals
5. Allow analysis when QC has critical flags
6. Claim causality merely from adjustment or a target-trial label. Use association wording
   unless an explicit causal estimand/design and defensible identifying assumptions support
   qualified causal interpretation (methods-causal.md).

### Always Do:
1. Label pre-specified vs exploratory analyses
2. Include bias/limitation discussion (selection bias, information bias, unmeasured confounding, generalizability)
3. Watermark synthetic data outputs
4. Version all documents (protocol, SAP, manuscript)
5. Append to audit log on every state change
6. Hash data snapshots for reproducibility

## QC Critical Flags (Analysis Blockers)

These are existing executable policy flags, not universal sample-size/missingness laws.
Do not waive a critical flag in prose; resolve it through corrected data/design and a fresh
QC report under the existing gates. The limited checker needs schema-specific supplementary
checks (see data-quality-and-sensitivity.md). Findings currently include:
- Outcome date before index date (temporal violation)
- Event count < 5 (model instability)
- Missing primary outcome > 50%
- Missing primary exposure > 50%
- Duplicate patient IDs with conflicting outcomes

## Retrospective Study Bias Checklist

The following biases must be addressed in protocol and discussed in manuscript:
1. **Immortal time bias** — assess the actual eligibility/assignment/follow-up timeline;
   DSL checks cannot establish its absence
2. **Confounding by indication** — require adjustment strategy in SAP
3. **Time-varying confounding** — treatment-confounder feedback can require longitudinal
   g-methods; time-dependent Cox alone is not a general solution
4. **Misclassification** — document coding definitions, sensitivity analysis
5. **Competing risks** — choose CIF, cause-specific hazard or subdistribution target
   explicitly; do not treat Fine–Gray as a universal preference
6. **Informative censoring** — document censoring assumptions
7. **Multiple testing** — pre-specify primary analysis, label exploratory

## FR-G5 — Imported Artifact Provenance

Claims based on imported artifacts must carry their provenance status; the host must
reflect unverified provenance in Limitations. This is not automatically guaranteed by
the mapper. A limitation statement does not make unverified Results valid.
