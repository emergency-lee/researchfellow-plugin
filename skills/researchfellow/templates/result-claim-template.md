# Result-to-claim binding — {{analysis_id}}

Host verification record, not a replacement for actual output tables or the audit trail.
Use only disclosure-safe aggregates; keep patient-level source data local.

Machine path (`claim_map.py --results` + `--bindings`): a claim is numerically
consistent only when it is a `numerical_render` of named `result_cells` values
(same rendered tokens and units). Causal or scientific assertions stay unverified
even if the numbers match. `results_sha256` matching is `integrity_consistent`
(accidental-tamper detection), not an authenticity signature.

## Binding JSON (`schema_version`: `"1"`)

Each binding records run/plan identity and the exact cells/tokens:

```json
{
  "schema_version": "1",
  "bindings": [
    {
      "claim_id": "primary-hr",
      "kind": "numerical_render",
      "run_id": "<provenance.run_id>",
      "plan_sha256": "<provenance.plan_sha256>",
      "cells": [
        {"name": "primary_estimate", "rendered": "0.72", "unit": "HR"},
        {"name": "primary_ci_lower", "rendered": "0.61", "unit": "HR"},
        {"name": "primary_ci_upper", "rendered": "0.85", "unit": "HR"}
      ]
    }
  ]
}
```

Manuscript comment next to the sentence that contains those tokens:

```
The IPTW-adjusted hazard ratio was 0.72 (95% CI 0.61-0.85).
<!-- claim: table:2 #primary-hr -->
```

`result_cells.primary_estimate` (and CI cells) are `{value, unit, label}`.
`source` must be `real` and `execution_status` `complete`. Do not put literal
unbound numbers in the manuscript and expect table-name verification.

Optional `--plan path/to/plan.json` hashes the plan file bytes (`sha256-file`,
the same algorithm A stores in `provenance.plan_sha256`) and compares that
digest. Pretty-printed or UTF-8 JSON is hashed as written, not canonicalized.
`results_sha256` remains `sha256-canonical-json`. Direct hash check only.

- SAP / protocol / data snapshot / cohort versions:
- Script and configuration identity / package versions / run ID and completion evidence:
- Analysis population, independent unit, N/events, exposure reference:
- Estimand, scale, units, horizon, uncertainty method, prespecified/post-hoc status:
- Numerical validation and diagnostic evidence; unresolved conditions:

| Claim location | Output file / table | Row / column or derivation | Actual value / CI / denominator | Rounding / units | Verified match or unresolved reason |
|---|---|---|---|---|---|

- Cross-surface reconciliation: abstract / Results / table / figure / Discussion / supplement
- Verifier, date, evidence locations:
- Changed dependencies requiring this binding to be rechecked:
