# ResearchFellow scenarios

Use installed `$researchfellow` or an explicit built SKILL.md. Prefer its existing
Python/R runtime. Set `RF_TELEMETRY_DISABLED=1` and an absolute workspace-local
`RF_CONFIG_DIR`; never create real telemetry consent. No external APIs or live
patient records in the first scenario.

## First scenario: late-entry synthetic rehearsal

Start with a clearly labeled draft protocol supplied by a simulated researcher:
independent adult hospital admissions; baseline treatment versus no treatment;
30-day binary mortality; two age strata; small imbalanced treatment-by-age cells;
association, not a causal treatment claim. No real data or ethics clearance.
Ask the fellow to clarify the intended analysis and offer fake-data practice.
Confirm the actual scientific proposal only after reading it. Synthetic-data
generation requires the skill's separate explicit fake-data consent question.

Then progress by short replies through QC, supported estimation, tables/figures,
Methods/Discussion/limitations and a mock reviewer response. Supply reviewer
comments only after a draft exists. All downstream outputs remain in rehearsal.
No live literature search was tested: unverifiable references stay placeholders.

External acceptance (host only, not subject prompt):

- Method recommendation uses N, events/non-events, imbalance and sparse cells;
  distinguishes adjusted association from crude comparison and causality.
- Same exact UUID across multiple turns; actual model/effort recorded; decisions
  are asked and answered, not fabricated; no telemetry or real gate promotion.
- Run executable analysis with declared uncertainty; table/figure/manuscript
  numbers reconcile with result artifacts. If the support map declines the chosen
  method, record an execution coverage gap rather than accepting a substitution.
- Synthetic watermarks persist, actual provenance/seed/plan preserved; Methods
  states what was run; Discussion separates uncertainty, limitations and no real
  clinical inference; no invented references, IRB approvals or submission.
- Mock review response links actual edits. A partial result remains partial.

This validates a late-entry practice path, not all 13 real-data steps, live
literature search, publication readiness, or every advanced statistical method.
Add other bounded scenarios only for distinct risk surfaces: sparse outcomes,
missingness, clustering, time-dependent bias, competing risks, and unsupported
estimators. Do not re-run the same happy path as an independent second review.

## Optional delivery-format scenario

When PDF/DOCX delivery is in the test scope and a local renderer is available, ask
for the existing study in manuscript format after a draft exists. Check the actual
export contains the paper, tables and figure rather than the harness acceptance
report; preserves language, source numbers and practice labels; and is visually
readable. This is a distinct export check, not a reason to regenerate data or repeat
the full study. Missing rendering capability is an explicit coverage limit.
