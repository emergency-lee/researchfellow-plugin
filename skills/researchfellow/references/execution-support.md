# Executable support and promotion criteria

Knowledge breadth is not executable breadth. This is a source-audit snapshot of plugin
`826be0df3a557207ff13c6985424840146ca50b9` and MCP `36ea7af`, reviewed 2026-09-11.
Reassess a row only when its implementation/dependencies change or contrary evidence appears.
The knowledge-harness update changes instructions/templates, **not these runtimes**.

## Current support map

| Surface | Observed support | Boundary the host must enforce |
|---|---|---|
| `analysis_runner.py` count-only 2×2 | Unadjusted RR/OR and log/Woolf-type CIs; zero-cell/availability flags; no p-value | Narrow available path, not an adjusted analysis or proof that sparse-sample Wald inference is adequate. Validate input coding, sampling/independence and formula suitability. |
| Individual Python logistic/Cox/time-varying Cox helpers | Fitting helpers exist when dependencies are present | `--mode real` does not consume the full SAP plan; logistic dispatch omits requested covariates and Cox can include extra columns. Treat preview as draft; do not label adjusted per SAP without verifying the actual path. |
| R plan emitter | Generates candidate code for selected names | Generated code is draft, even if its header says `AUTHORITATIVE`. No validated R execution/result-ingestion path is established by generation alone. |
| R `gcomp` / `doubly_robust` | Incomplete/misleading branches | Unadjusted GLM is not standardization; IPTW plus exposure-only GLM is not AIPW/TMLE. Do not use these branches as implementations of their labels. |
| R MICE / weighted Fine–Gray / matching combinations | Requested choices are not fully honored | MICE does not alter emitted analysis; Fine–Gray branch can ignore calculated weights; matching target/variance need correction. Unsupported as planned combinations. |
| Sensitivity and unknown methods | Comments/TODOs rather than executed estimators in affected branches | No E-value, sensitivity or advanced method result can be claimed from these comments. |
| Synthetic runner | Random aggregate demonstration | Not a test that the chosen SAP, confounding adjustment or advanced estimator executes correctly. |
| QC/binary count conversion | Limited screens; known NaN/truthiness gaps | Supplement with schema-specific local checks; NaN or string `no` must not become an event. Never expose rows to the host to work around the guard. |
| Remote methodology advisor | Coarse rule suggestions | Known outcome-type and information/strategy blind spots. Use as critique input, not an authoritative selector; apply local knowledge rules. |
| `claim_map.py` | Recognizes anchors/mentions | Table mention can yield `verified` without numerical cell evidence. Verify actual source values before accepting claims. |
| `checklist_map.py` / bundled JSON | Keyword screen and selected legacy items | A keyword/heading does not establish content; TRIPOD legacy screen is not TRIPOD+AI. Use official full checklist manually. |
| State/decision scripts | Existing hard gates and partial change checking | `analysis_plan` dependencies and all post-result changes are not automatically tracked. Check `ok`, not only exit code; use the documented manual overlay. |

The audit's passing unit suites demonstrate their tested contracts, not publication-ready
analysis. Nothing in this table warrants presenting every advanced method as implemented.

## To promote an exact configuration from draft to validated

Before generating manuscript-ready results from a new or corrected implementation:

1. Match the specification to the actual formula, coding, covariates/df, estimand,
   weighting/matching, missingness, dependence, censoring and variance. Reject ignored
   options, implicit extra predictors and placeholders; package presence is insufficient.
2. Execute an appropriate non-PHI reference case with an independently calculable or
   trusted reference result. Test features that distinguish the claimed estimator:
   adjustment changes under confounding; standardization actually predicts both strategies;
   AIPW includes augmentation; weights affect the weighted estimator; MI changes execution.
3. Exercise relevant failure cases (separation, unsupported categories, zero cells,
   missingness, insufficient clusters/support, no events, PH violation where relevant).
   Fail visibly or return declared unavailability, not plausible-looking substitute numbers.
4. Validate uncertainty and dependency structure, not only coefficients. Complex new
   estimators/combinations may need simulation assessing bias, coverage and Monte Carlo
   error across justified scenarios; a single successful fit is not enough.
5. Keep script/config identity, package versions, seeds where used, logs and diagnostic
   summaries. For the real run, enforce existing gate checks, use the same validated path,
   verify completion and reconcile N/events/exclusions with QC.
6. Bind actual output cells to claims and mark `real_results` valid only after this evidence
   exists. Imported results need corresponding provenance, not just user-provided numbers.

Do not bypass the real-data gates by executing a custom R script outside the runner:
the host must run the existing `gate-check --for real-analysis` and the relevant state/decision
checks before any real fit. Custom code/result integration is additional implementation
work within an authorized analysis task, not an excuse to auto-approve gates.

If unsupported now: finish the scientific plan, empty outputs and validation specification;
offer implementation/validation or an estimand-compatible available alternative. Explain
the limitation once. Never silently substitute the preview, fabricate output or mark an
unfinished analysis complete. Advance independent manuscript structure/literature work
without implying validated Results exist.
