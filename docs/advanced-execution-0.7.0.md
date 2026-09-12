# Advanced execution verification — 0.7.0

Firth, GEE and MICE/Rubin are implemented only for the exact combinations in
`skills/researchfellow/references/execution-support.md`. All three were executed through
`analysis_runner.py --mode rehearsal` on synthetic cases, with result cells, provenance
and rehearsal labels preserved. No actual patient analysis or clinical coverage claim
is made by these checks.

| Method | Public-runner estimate | 95% interval | Independent check |
|---|---:|---:|---|
| Firth | 441 | 19.33973012–141577.3467 | Separated 2×2 OR441; independent SciPy Jeffreys penalized likelihood/profile roots agreed with logistf to <1e-12 relative for CI endpoints. |
| GEE | 2.482023794 | 1.490503051–4.133129489 | Independent cluster score root and bread/meat sandwich; beta0.9090742733, robust SE0.2601887567, alpha0.1182893135. |
| MICE/Rubin | 1.003406552 | 0.2127429625–4.732587613 | Direct mice completed datasets, statsmodels logistic fits and manual Rubin/Barnard–Rubin pooling; logOR agreement about1e-15, CI upper absolute difference1.2e-4 due to within-variance numerical fit differences. |

The Firth interval is penalized profile likelihood, not Wald. Ordinary logistic still
rejects separation. GEE uses an exchangeable working correlation and empirical cluster
sandwich with an asymptotic normal interval; no calibrated few-cluster inference is
claimed. MICE is restricted to incomplete numeric covariates with observed binary
exposure/outcome; pooling is on log coefficients with a t interval, not averaged ORs.
The example MICE run uses m=5/maxit=5 for verification; production defaults are20/10,
and neither choice establishes imputation adequacy or MAR.

Failure tests cover convergence/profile failures, singular designs, invalid/missing
binary values, missing and duplicate identifier roles, unsupported controls and failed
imputations. GEE preserves CSV leading-zero cluster/subject labels; repeated id_var is
allowed only when it is the declared cluster. MICE verifies variable labels as well as
method/predictor values and never silently drops failed imputations. Raw values are not
included in safe failure diagnostics. R-normalized target/measure reach the public
analysis specification while the original plan hash is retained.

All764 integrated tests passed in145.97s with no skips. The scoped environment included
R4.6.1, jsonlite2.0.0, sandwich3.1.3, logistf1.26.1 and mice3.19.0. The source builder,
Codex drift check and `git diff --check` passed. Optional R manifests remain separate
from the core installation; CI installs and checks the declared package names.

Grok4.6/high implemented the source through the unified sub CLI. Native Codex
Luna/medium reviewed separate contexts after the user selected that route when
Cursor/Sol hit its usage limit. Final review findings are resolved; ignored test caches
that caused integrity violations were directly audited. One search run's envelope
reported gate/grok.capacity after writes; it was not accepted as a successful envelope.
The host audited its scope, reran tests, and resumed the same unit for the accepted fix;
the final search envelope was ok/integrity ok. No backend was silently substituted.

Source0.7.0 passed local release verification and is being recorded in Git under the
user’s subsequent commit instruction. At verification time, no push, active-skill
replacement, production deployment or global dependency installation occurred.
MCP and web source trees were unchanged by the0.7.0 plugin implementation.
