#!/usr/bin/env python3
"""Statistical analysis runner for the Research Assistant skill.

Runs analysis in synthetic or real mode. Computes effect measures (RR, OR),
fits GLM binomial and Cox PH models when dependencies are available.

Usage:
    python3 analysis_runner.py --mode synthetic --project-dir research/ --sap-version v0.1
    python3 analysis_runner.py --mode real --project-dir research/ --data-path data.csv --sap-version v0.1
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import tempfile
import warnings
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

# Real-data gate check shares the SAME function state_tool.py uses, so an LLM
# cannot bypass the gate by editing prose (FR-G4 last line of defense).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analysis_contract import (
    AnalysisContractError,
    attach_results_sha256,
    counts_from_individual,
    default_legacy_spec,
    emit_script_via_backend_or_none,
    execute_analysis,
    load_plan,
    plan_enables_test_mode,
    validate_aggregate_counts,
    validate_plan,
)
try:
    import state_tool
    from state_tool import check_real_data_gates, detect_schema
    from rf_paths import (
        resolve_analysis_output_dir,
        resolve_analysis_plan_report_path,
        resolve_analysis_scripts_dir,
        resolve_qc_report_path,
        resolve_rehearsal_analysis_dir,
        resolve_state_path,
    )
except ImportError:  # pragma: no cover - fallback to legacy gates.json path
    state_tool = None
    check_real_data_gates = None
    detect_schema = None
    resolve_analysis_output_dir = None
    resolve_analysis_plan_report_path = None
    resolve_analysis_scripts_dir = None
    resolve_qc_report_path = None
    resolve_rehearsal_analysis_dir = None
    resolve_state_path = None


class MissingDependency(Exception):
    """Raised when a REAL-mode model fit needs a stats package that is absent.

    In real mode this is fatal (the runner exits 1). We never downgrade a real
    analysis to a partial result — see requirements.txt policy note.
    """

    def __init__(self, dep: str) -> None:
        self.dep = dep
        super().__init__(dep)


def _safe_div(numerator: float, denominator: float) -> Optional[float]:
    if denominator == 0:
        return None
    return numerator / denominator


def compute_effects(row_counts: Dict[str, Any]) -> Dict[str, Optional[float]]:
    n_exposed = float(row_counts.get("exposed", 0) or 0)
    n_unexposed = float(row_counts.get("unexposed", 0) or 0)
    ev_exposed = float(row_counts.get("events_exposed", 0) or 0)
    ev_unexposed = float(row_counts.get("events_unexposed", 0) or 0)

    risk_exposed = _safe_div(ev_exposed, n_exposed)
    risk_unexposed = _safe_div(ev_unexposed, n_unexposed)

    rr = None
    if risk_exposed is not None and risk_unexposed not in (None, 0):
        rr = risk_exposed / risk_unexposed

    odds_exposed = _safe_div(ev_exposed, max(n_exposed - ev_exposed, 0))
    odds_unexposed = _safe_div(ev_unexposed, max(n_unexposed - ev_unexposed, 0))

    or_est = None
    if odds_exposed is not None and odds_unexposed not in (None, 0):
        or_est = odds_exposed / odds_unexposed

    return {
        "risk_exposed": risk_exposed,
        "risk_unexposed": risk_unexposed,
        "risk_ratio": rr,
        "odds_ratio": or_est,
    }


def effect_from_counts(row_counts: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate 2x2 effect estimate with Woolf (log-method) 95% CI.

    Four positive cells yield OR/RR point estimates and a Woolf log-method 95%
    CI. A GLM fit on two aggregated rows would be saturated, so that model's
    CI/p-value would be artefacts — but Woolf does not use that GLM. No
    p-value is computed from counts; individual-level data (and the emitted
    analysis script) are required for model-based inference.
    """
    n_exposed = int(row_counts.get("exposed", 0) or 0)
    n_unexposed = int(row_counts.get("unexposed", 0) or 0)
    if n_exposed <= 0 or n_unexposed <= 0:
        return {"status": "skipped", "reason": "insufficient_group_counts"}

    a = int(row_counts.get("events_exposed", 0) or 0)
    c = int(row_counts.get("events_unexposed", 0) or 0)
    b = n_exposed - a
    d = n_unexposed - c

    effects = compute_effects(row_counts)
    result: Dict[str, Any] = {
        "status": "aggregate_only",
        "method": "2x2_effect_estimate",
        "odds_ratio": effects["odds_ratio"],
        "risk_ratio": effects["risk_ratio"],
        "p_value_available": False,
        "note": (
            "OR/RR point estimates from a 2x2 table with Woolf (log-method) 95% CI. "
            "No p-value is computed from aggregate counts; run the emitted analysis "
            "script on individual records for model-based inference."
        ),
    }

    if min(a, b, c, d) <= 0:
        result["ci_available"] = False
        result["ci_reason"] = "zero_cell"
        result["or_ci95"] = None
        result["rr_ci95"] = None
        return result

    z = 1.96
    or_est = (a * d) / (b * c)
    rr_est = (a / (a + b)) / (c / (c + d))
    se_log_or = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    se_log_rr = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    ln_or = math.log(or_est)
    ln_rr = math.log(rr_est)
    result["ci_available"] = True
    result["ci_method"] = "woolf_log"
    result["or_ci95"] = [math.exp(ln_or - z * se_log_or), math.exp(ln_or + z * se_log_or)]
    result["rr_ci95"] = [math.exp(ln_rr - z * se_log_rr), math.exp(ln_rr + z * se_log_rr)]
    return result


def fit_glm_individual(
    df: Any,
    outcome_col: str = "event",
    exposure_col: str = "exposed",
    covariates: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Real per-record logistic regression (REAL mode). Raises MissingDependency
    when statsmodels/pandas are absent — real analysis must not silently skip."""
    try:
        import numpy as np  # noqa: F401  (statsmodels needs it)
        import statsmodels.api as sm
    except ImportError as exc:
        raise MissingDependency("statsmodels") from exc

    cols = [exposure_col] + list(covariates or [])
    missing_cols = [c for c in cols + [outcome_col] if c not in df.columns]
    if missing_cols:
        return {"status": "failed", "reason": f"missing_columns:{missing_cols}"}

    # Explicit design matrix (no formula strings — avoids column-name injection).
    x = sm.add_constant(df[cols].astype(float), has_constant="add")
    y = df[outcome_col].astype(float)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = sm.Logit(y, x).fit(disp=0)
    except Exception as exc:  # PerfectSeparation, singular matrix, non-convergence
        return {"status": "failed", "reason": type(exc).__name__}

    beta = float(fit.params.get(exposure_col, float("nan")))
    conf_int = fit.conf_int().loc[exposure_col].tolist()
    lo, hi = float(conf_int[0]), float(conf_int[1])
    if not (math.isfinite(beta) and math.isfinite(lo) and math.isfinite(hi)):
        return {"status": "failed", "reason": "unstable_estimate_perfect_separation"}

    return {
        "status": "ok",
        "method": "Logistic (individual-level)",
        "n": int(df.shape[0]),
        "adjusted_for": list(covariates or []),
        "coef": beta,
        "odds_ratio": math.exp(beta),
        "or_ci95": [math.exp(lo), math.exp(hi)],
        "p_value": float(fit.pvalues.get(exposure_col, 1.0)),
    }


def fit_cox(
    survival_records: List[Dict],
    time_varying_records: Optional[List[Dict]] = None,
    *,
    covariates: Optional[List[str]] = None,
    time_col: str = "time",
    event_col: str = "event",
    exposure_col: str = "exposed",
) -> Dict[str, Any]:
    """Cox PH on an explicit column list — extra numeric CSV columns are not covariates."""
    if time_varying_records:
        return _fit_cox_time_varying(time_varying_records)

    if not survival_records:
        return {"status": "skipped", "reason": "no_survival_records"}

    try:
        import pandas as pd
        from lifelines import CoxPHFitter
    except ImportError as exc:  # real-mode caller: fatal, never a silent skip
        raise MissingDependency("lifelines") from exc

    df = pd.DataFrame(survival_records)
    keep = [time_col, event_col, exposure_col] + list(covariates or [])
    missing = [name for name in keep if name not in df.columns]
    if missing:
        return {"status": "failed", "reason": "survival_records_missing_columns"}
    df = df.loc[:, keep]

    cph = CoxPHFitter()
    try:
        cph.fit(df, duration_col=time_col, event_col=event_col)
    except Exception as exc:
        return {"status": "failed", "reason": type(exc).__name__}

    summary = cph.summary
    if exposure_col not in summary.index:
        return {"status": "failed", "reason": "exposed_covariate_not_in_model"}

    row = summary.loc[exposure_col]
    return {
        "status": "ok",
        "method": "CoxPH",
        "adjusted_for": list(covariates or []),
        "hazard_ratio": float(row["exp(coef)"]),
        "hr_ci95": [float(row["exp(coef) lower 95%"]), float(row["exp(coef) upper 95%"])],
        "p_value": float(row["p"]),
    }


def _fit_cox_time_varying(records: List[Dict]) -> Dict[str, Any]:
    try:
        import pandas as pd
        from lifelines import CoxTimeVaryingFitter
    except ImportError as exc:  # real-mode caller: fatal, never a silent skip
        raise MissingDependency("lifelines") from exc

    df = pd.DataFrame(records)
    required = {"id", "start", "stop", "event", "exposed"}
    if not required.issubset(set(df.columns)):
        return {"status": "failed", "reason": "time_varying_records_missing_columns"}

    ctv = CoxTimeVaryingFitter()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ctv.fit(df, id_col="id", start_col="start", stop_col="stop", event_col="event")
    except Exception as exc:
        return {"status": "failed", "reason": str(exc)}

    summary = ctv.summary
    if "exposed" not in summary.index:
        return {"status": "failed", "reason": "exposed_covariate_not_in_model"}

    row = summary.loc["exposed"]
    return {
        "status": "ok",
        "method": "CoxTimeVarying",
        "hazard_ratio": float(row["exp(coef)"]),
        "hr_ci95": [float(row["exp(coef) lower 95%"]), float(row["exp(coef) upper 95%"])],
        "p_value": float(row["p"]),
    }


def run_synthetic(project_dir: str, sap_version: str) -> dict:
    state_path = resolve_state_path(project_dir) if resolve_state_path else os.path.join(project_dir, "state.json")
    project_id = "unknown"
    if os.path.exists(state_path):
        with open(state_path) as f:
            project_id = json.load(f).get("project_name", "unknown")

    seed = abs(hash(f"{project_id}:{sap_version}")) % 10_000
    rng = random.Random(seed)

    total = 800 + rng.randint(0, 400)
    exposed = int(total * (0.3 + rng.random() * 0.3))
    unexposed = total - exposed
    events_exposed = int(exposed * (0.05 + rng.random() * 0.08))
    events_unexposed = int(unexposed * (0.03 + rng.random() * 0.05))

    counts = {
        "total": total,
        "exposed": exposed,
        "unexposed": unexposed,
        "events_exposed": events_exposed,
        "events_unexposed": events_unexposed,
    }

    return {
        "source": "synthetic",
        "watermark": "NOT REAL DATA",
        "sap_version": sap_version,
        "generated_at": datetime.now().isoformat(),
        "table1": counts,
        "model_summary": compute_effects(counts),
        "model_fits": {
            # Synthetic data is aggregate mock — never dress it as inference.
            "glm_binomial": effect_from_counts(counts),
            "cox": {"status": "skipped", "reason": "planning_mode_no_real_survival_data"},
        },
    }


# ---------------------------------------------------------------------------
# Reproducible-script emission (`plan` mode). The tool does NOT compute numbers
# here — it emits an auditable R script the user runs in their own stats env, and
# checks preconditions. This is how methodology breadth (IPTW, Fine-Gray, MICE,
# ...) is covered without re-implementing every method in Python.
# ---------------------------------------------------------------------------

# method key -> (R packages, model snippet builder). Snippets are templates keyed
# on the analysis_plan artifact (see references/methodology.md §8).
_R_PACKAGES = {
    "logistic": ["sandwich", "lmtest"],
    "log_binomial": ["sandwich", "lmtest"],
    "poisson_robust": ["sandwich", "lmtest"],
    "cox_ph": ["survival"],
    "fine_gray": ["cmprsk", "survival"],
    "conditional_logistic": ["survival"],
}

_CONFOUNDING_PACKAGES = {
    "iptw": ["WeightIt", "cobalt", "survey"],
    "ps_match": ["MatchIt", "cobalt"],
    "gcomp": ["marginaleffects"],
    "doubly_robust": ["WeightIt", "marginaleffects"],
}


def _r_covariate_formula(covariates: List[str]) -> str:
    return " + ".join(covariates) if covariates else "1"


def emit_analysis_script(method_spec: Dict[str, Any]) -> str:
    """Build a candidate R analysis script from an analysis_plan artifact.

    Prefer B's r_backend.emit_r_script when installed. The returned script is
    candidate code, never validated by generation alone. Unknown method keys
    degrade to a clearly flagged TODO block rather than a silent omission.
    """
    routed = emit_script_via_backend_or_none(method_spec)
    if routed is not None:
        return routed
    return _legacy_emit_analysis_script(method_spec)


def _legacy_emit_analysis_script(method_spec: Dict[str, Any]) -> str:
    """Fallback emitter used only when r_backend is not installed."""
    est = method_spec.get("estimand", {}) or {}
    method = method_spec.get("primary_method", "logistic")
    strategy = method_spec.get("confounding_strategy", "multivariable")
    covariates = list(method_spec.get("covariates", []) or [])
    exposure = est.get("exposure_var", "exposed")
    outcome = est.get("outcome_var", "event")
    measure = est.get("measure", "OR")

    pkgs = sorted(set(_R_PACKAGES.get(method, []) + _CONFOUNDING_PACKAGES.get(strategy, [])))
    cov_formula = _r_covariate_formula(covariates)

    lines: List[str] = []
    lines.append("# ============================================================")
    lines.append("# ResearchFellow — candidate analysis script (not validated by generation).")
    lines.append("# Generated from analysis-plan.json. Run in your own R env on")
    lines.append("# individual-level data. This tool does NOT fabricate results.")
    lines.append("# ============================================================")
    lines.append(f"# Estimand : {est.get('population','?')} | exposure={exposure} "
                 f"vs {est.get('comparator','?')} | outcome={outcome} | measure={measure}")
    lines.append(f"# Method   : primary={method}, confounding={strategy}")
    lines.append(f"# Adjusted : {', '.join(covariates) if covariates else '(none)'}")
    lines.append("")
    if pkgs:
        lines.append(f"# install.packages(c({', '.join(repr(p) for p in pkgs)}))")
        for p in pkgs:
            lines.append(f"library({p})")
    lines.append("")
    lines.append('df <- read.csv("data.csv")  # <- your individual-level extract')
    lines.append("")

    # --- confounding-control setup ---
    if strategy == "ps_match":
        lines.append("# Propensity-score matching (report SMD balance, cobalt::love.plot)")
        lines.append(f"m <- matchit({exposure} ~ {cov_formula}, data = df, method = \"nearest\")")
        lines.append("summary(m); love.plot(m)")
        lines.append("adf <- match.data(m)")
        data_obj, weights = "adf", None
    elif strategy in ("iptw", "doubly_robust"):
        lines.append("# IPTW: stabilized weights; inspect extremes before fitting")
        lines.append(f"w <- weightit({exposure} ~ {cov_formula}, data = df, "
                     "method = \"ps\", estimand = \"ATE\", stabilize = TRUE)")
        lines.append("bal.tab(w, un = TRUE)  # standardized mean differences (< 0.1)")
        data_obj, weights = "df", "w$weights"
    else:
        data_obj, weights = "df", None

    lines.append("")
    lines.append("# --- primary model ---")
    rhs = f"{exposure} + {cov_formula}" if strategy in ("multivariable", "none") and covariates else exposure
    warg = f", weights = {weights}" if weights else ""
    if method == "cox_ph":
        time = est.get("time_var", "time")
        lines.append(f"fit <- coxph(Surv({time}, {outcome}) ~ {rhs}, data = {data_obj}{warg})")
        lines.append("cox.zph(fit)  # proportional-hazards assumption check")
        lines.append("summary(fit)  # HR + 95% CI")
    elif method == "fine_gray":
        time = est.get("time_var", "time")
        lines.append("# Competing risks: subdistribution hazard (event coded 1=event, 2=competing)")
        lines.append(f"fg <- crr({data_obj}${time}, {data_obj}${outcome}, "
                     f"cov1 = model.matrix(~ {rhs}, {data_obj})[,-1])")
        lines.append("summary(fg)")
    elif method == "log_binomial":
        lines.append(f"fit <- glm({outcome} ~ {rhs}, data = {data_obj}, "
                     f"family = binomial(link = \"log\"){warg})")
        lines.append("coeftest(fit, vcov = sandwich)  # robust SE -> risk ratio")
    elif method == "poisson_robust":
        lines.append(f"fit <- glm({outcome} ~ {rhs}, data = {data_obj}, "
                     f"family = poisson(){warg})")
        lines.append("coeftest(fit, vcov = sandwich)  # robust SE -> rate/risk ratio")
    elif method == "conditional_logistic":
        strata = est.get("strata_var", "match_id")
        lines.append(f"fit <- clogit({outcome} ~ {exposure} + {cov_formula} + strata({strata}), data = {data_obj})")
        lines.append("summary(fit)")
    elif method == "logistic":
        lines.append(f"fit <- glm({outcome} ~ {rhs}, data = {data_obj}, "
                     f"family = binomial(){warg})")
        lines.append("if (exists(\"sandwich\")) coeftest(fit, vcov = sandwich) else summary(fit)")
        lines.append("# NOTE: OR approximates RR only for a RARE outcome (methodology.md §1)")
    else:
        lines.append(f"# TODO(unknown primary_method={method!r}): no template — specify the model.")

    lines.append("")
    lines.append("# --- sensitivity analyses ---")
    for s in method_spec.get("sensitivity", []) or []:
        if s == "e_value":
            lines.append("# E-value: install.packages('EValue'); EValue::evalues.OR(<est>, <lo>, <hi>)")
        else:
            lines.append(f"# sensitivity: {s} (see methodology.md §6)")
    lines.append("")
    lines.append("# --- report both relative and absolute effects (STROBE 16a/16c) ---")
    return "\n".join(lines) + "\n"


def check_preconditions(counts: Dict[str, Any], method_spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Thin, deterministic precondition warnings (methodology.md §5). Warns only;
    never fits a model."""
    warnings_out: List[Dict[str, Any]] = []
    n_cov = len(method_spec.get("covariates", []) or [])
    events = int(counts.get("events_exposed", 0) or 0) + int(counts.get("events_unexposed", 0) or 0)
    n_exposed = int(counts.get("exposed", 0) or 0)
    n_unexposed = int(counts.get("unexposed", 0) or 0)

    if n_cov and events / max(n_cov, 1) < 10:
        warnings_out.append({
            "check": "epv",
            "severity": "warning",
            "detail": f"~{events} events for {n_cov} covariates (EPV {events / n_cov:.1f} < 10). "
                      "Prefer PS-on-exposure, penalization, or fewer covariates.",
        })
    if n_exposed == 0 or n_unexposed == 0:
        warnings_out.append({
            "check": "positivity",
            "severity": "critical",
            "detail": "one exposure group is empty — no overlap; effect not estimable.",
        })
    if method_spec.get("primary_method") == "cox_ph":
        warnings_out.append({
            "check": "ph_assumption",
            "severity": "info",
            "detail": "Cox chosen — verify proportional hazards (cox.zph) in the emitted script.",
        })
    if method_spec.get("competing_risks", {}).get("present") and \
            method_spec.get("competing_risks", {}).get("approach") not in ("fine_gray", "cause_specific"):
        warnings_out.append({
            "check": "competing_risks",
            "severity": "warning",
            "detail": "competing risks present but approach is not fine_gray/cause_specific (methodology.md §4).",
        })
    return warnings_out


def run_plan(project_dir: str, plan_path: str, data_path: Optional[str] = None) -> dict:
    """Emit a candidate R script + precondition report from an analysis plan.
    Planning activity — no gates, stdlib-only (data preconditions optional)."""
    method_spec = load_plan(plan_path)
    validate_plan(method_spec, purpose="emit")

    script = emit_analysis_script(method_spec)
    scripts_dir = (resolve_analysis_scripts_dir(project_dir) if resolve_analysis_scripts_dir
                   else os.path.join(project_dir, "analysis", "scripts"))
    os.makedirs(scripts_dir, exist_ok=True)
    script_path = os.path.join(scripts_dir, "analysis.R")
    with open(script_path, "w") as f:
        f.write(script)

    preconditions: List[Dict[str, Any]] = []
    counts: Optional[Dict[str, Any]] = None
    if data_path and os.path.exists(data_path):
        try:
            if data_path.endswith(".json"):
                with open(data_path) as f:
                    data = json.load(f)
                counts = data.get("row_counts", data)
            else:
                counts = _counts_from_df(_read_csv_df(data_path))
        except MissingDependency:
            counts = None  # preconditions are best-effort in planning
        if counts:
            preconditions = check_preconditions(counts, method_spec)

    return {
        "mode": "plan",
        "script_path": script_path,
        "script_status": "candidate_not_validated_by_generation",
        "authoritative": False,
        "method": {
            "primary_method": method_spec.get("primary_method"),
            "confounding_strategy": method_spec.get("confounding_strategy"),
            "covariates": method_spec.get("covariates", []),
        },
        "preconditions": preconditions,
        "generated_at": datetime.now().isoformat(),
    }


def _require_pandas():
    try:
        import pandas as pd
    except ImportError as exc:
        raise MissingDependency("pandas") from exc
    return pd


def _gee_cluster_csv_dtype(spec: Optional[Mapping[str, Any]]) -> Optional[Dict[str, type]]:
    """String dtype for declared GEE cluster/id columns. Other methods unchanged."""
    if not isinstance(spec, Mapping):
        return None
    if spec.get("primary_method") != "gee_logistic":
        return None
    dtype: Dict[str, type] = {}
    for key in ("cluster_var", "id_var"):
        name = spec.get(key)
        if isinstance(name, str) and name.strip():
            dtype[name.strip()] = str
    return dtype or None


def _read_csv_df(path: str, dtype: Optional[Dict[str, type]] = None):
    pandas = _require_pandas()
    if dtype:
        return pandas.read_csv(path, dtype=dtype)
    return pandas.read_csv(path)


def _load_records_df(records: List[Dict]):
    return _require_pandas().DataFrame(records)


def _counts_from_df(df) -> Dict[str, int]:
    """Aggregate a 2x2 count table from an individual-level frame via C's parser."""
    return counts_from_individual(df)


def _load_data(
    data_path: str,
    dtype: Optional[Dict[str, type]] = None,
    *,
    descriptive: bool = False,
):
    """Load individual records or aggregate counts. Does not fit models."""
    individual_df = None
    try:
        if data_path.endswith(".json"):
            with open(data_path) as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise AnalysisContractError("data JSON must be an object")
            records = data.get("records")
            if records:
                individual_df = _load_records_df(records)
                counts = {"total": int(len(individual_df))} if descriptive else _counts_from_df(individual_df)
            else:
                raw_counts = data.get("row_counts", data)
                if not isinstance(raw_counts, dict):
                    raise AnalysisContractError("aggregate counts are invalid")
                counts = raw_counts
        else:
            individual_df = _read_csv_df(data_path, dtype=dtype)
            counts = {"total": int(len(individual_df))} if descriptive else _counts_from_df(individual_df)
    except MissingDependency as exc:
        print(
            f"ERROR: this analysis requires '{exc.dep}' but it is not installed. "
            "Install runtime deps (pip install -r requirements.txt) and re-run — "
            "an analysis must not be reported as a partial/skipped result.",
            file=sys.stderr,
        )
        sys.exit(1)
    return individual_df, counts


def _load_and_fit(data_path: str, plan: Optional[Dict[str, Any]] = None):
    """Legacy helper: load data and fit only the requested (or legacy default) model.

    Plan is required for covariates, Cox column lists, and engine selection.
    Without a plan this is the unadjusted logistic / count-only route.
    """
    spec = validate_plan(plan, purpose="execute") if plan else None
    individual_df, counts = _load_data(data_path, dtype=_gee_cluster_csv_dtype(spec))
    if spec is None:
        spec = default_legacy_spec(individual=individual_df is not None)
    if spec["primary_method"] == "cox_ph":
        if individual_df is None:
            raise AnalysisContractError("Cox PH requires individual-level records")
        cov = list(spec.get("covariates") or [])
        est = spec["estimand"]
        cox_fit = fit_cox(
            individual_df.to_dict("records"),
            covariates=cov,
            time_col=est.get("time_var") or "time",
            event_col=est.get("outcome_var") or "event",
            exposure_col=est.get("exposure_var") or "exposed",
        )
        return counts, None, cox_fit
    if spec["primary_method"] == "aggregate" or individual_df is None:
        if spec.get("covariates"):
            raise AnalysisContractError("count-only analysis cannot include covariates")
        validate_aggregate_counts(counts)
        return counts, effect_from_counts(counts), None
    glm_fit = fit_glm_individual(
        individual_df,
        outcome_col=spec["estimand"]["outcome_var"],
        exposure_col=spec["estimand"]["exposure_var"],
        covariates=list(spec.get("covariates") or []),
    )
    return counts, glm_fit, None


def _carries_synthetic_watermark(data_path: str) -> bool:
    """True when the input carries synth_builder's in-band watermark. Real-data
    analysis refuses such input outright (guardrail #1, enforced in code)."""
    try:
        if data_path.lower().endswith(".json"):
            with open(data_path, encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                if data.get("is_synthetic"):
                    return True
                records = data.get("records") or data.get("survival_records") or []
                return isinstance(records, list) and any(
                    isinstance(record, dict) and record.get("is_synthetic")
                    for record in records
                )
            if isinstance(data, list):
                return any(
                    isinstance(record, dict) and record.get("is_synthetic")
                    for record in data
                )
            return False
        pandas = _require_pandas()
        columns = pandas.read_csv(data_path, nrows=0).columns
        return any(str(column).strip().casefold() == "is_synthetic" for column in columns)
    except (OSError, UnicodeError, ValueError):
        return False


def validate_real_project_for_registration(project_dir: str) -> Tuple[Optional[dict], str]:
    """Run the runner's shared state/gate/QC checks without executing an analysis."""
    state_path = resolve_state_path(project_dir) if resolve_state_path else os.path.join(project_dir, "state.json")
    gates_path = os.path.join(project_dir, "gates.json")
    state: Optional[dict] = None
    if os.path.exists(state_path):
        try:
            with open(state_path, encoding="utf-8") as handle:
                state = json.load(handle)
        except (json.JSONDecodeError, OSError, UnicodeError):
            raise AnalysisContractError("state.json exists but is unreadable") from None
        if not isinstance(state, dict):
            raise AnalysisContractError("state.json must be a JSON object")
        data_class = "real" if state.get("data_class") is None else state.get("data_class")
        if data_class == "generated_fake":
            raise AnalysisContractError("data_class generated_fake cannot be registered as real analysis")
        if data_class not in ("real", "supplied_synthetic"):
            raise AnalysisContractError("state data_class is invalid")
        if check_real_data_gates is None or detect_schema is None:
            raise AnalysisContractError("shared real-data gate validation is unavailable")
        try:
            ok, missing = check_real_data_gates(state, project_dir)
        except (TypeError, AttributeError, ValueError):
            raise AnalysisContractError("state.json has an invalid shape") from None
        if not ok:
            if "state_integrity" in missing:
                raise AnalysisContractError("state integrity violations block real analysis")
            raise AnalysisContractError(f"missing required real-data gate approvals: {missing}")
    elif os.path.exists(gates_path):
        data_class = "real"
        try:
            with open(gates_path, encoding="utf-8") as handle:
                gates = json.load(handle)
        except (json.JSONDecodeError, OSError, UnicodeError):
            raise AnalysisContractError("gates.json exists but is unreadable") from None
        required = {"4", "5", "9"}
        if not isinstance(gates, dict) or any(gates.get(k) is not None and not isinstance(gates.get(k), dict) for k in required):
            raise AnalysisContractError("gates.json has an invalid shape")
        missing = {g for g in required if not isinstance(gates.get(g), dict) or gates[g].get("status") != "approved"}
        if missing:
            raise AnalysisContractError(f"missing required real-data gate approvals: {sorted(missing)}")
    else:
        raise AnalysisContractError("no gate approval record found")

    qc_path = (resolve_qc_report_path(project_dir) if resolve_qc_report_path
               else os.path.join(project_dir, "qc-report.json"))
    if not os.path.exists(qc_path):
        raise AnalysisContractError("QC report not found")
    try:
        with open(qc_path, encoding="utf-8") as handle:
            qc = json.load(handle)
    except (json.JSONDecodeError, OSError, UnicodeError):
        raise AnalysisContractError("QC report is unreadable") from None
    if not isinstance(qc, dict) or qc.get("has_critical") is not False:
        raise AnalysisContractError("QC report must contain has_critical:false")
    return state, data_class


def run_rehearsal(
    project_dir: str,
    data_path: str,
    sap_version: str,
    plan_path: Optional[str] = None,
    output_dir: Optional[str] = None,
) -> dict:
    """Rehearsal analysis: the same fitting pipeline as real mode, NO gate
    checks (rehearsal is practice, not evidence). Output is watermarked and the
    caller stores it under research/rehearsal/ — physically separated from
    real artifacts; state.json steps/artifacts/execution_mode are untouched."""
    return _execute_mode(
        source="rehearsal",
        project_dir=project_dir,
        data_path=data_path,
        sap_version=sap_version,
        plan_path=plan_path,
        output_dir=output_dir,
        watermark="NOT REAL DATA — REHEARSAL ONLY",
    )


def run_real(
    project_dir: str,
    data_path: str,
    sap_version: str,
    plan_path: Optional[str] = None,
    output_dir: Optional[str] = None,
) -> dict:
    # Refuse synthetic input before anything else — a rehearsal file must never
    # masquerade as real evidence, however the gates stand.
    if _carries_synthetic_watermark(data_path):
        print("ERROR: input data carries an is_synthetic watermark — real-data "
              "analysis refuses synthetic input. Use --mode rehearsal instead.",
              file=sys.stderr)
        sys.exit(1)

    # Check real-data gates. Any existing state.json is authoritative and is
    # judged by the shared check_real_data_gates (v1/v2/v3, including hybrid
    # and unsupported). Never fall through to gates.json when state is present
    # — including wrong top-level JSON shapes and missing shared imports.
    # Legacy gates.json is accepted only when state is genuinely absent.
    state_path = resolve_state_path(project_dir) if resolve_state_path else os.path.join(project_dir, "state.json")
    gates_path = os.path.join(project_dir, "gates.json")
    state: Optional[dict] = None
    data_class = "real"

    if os.path.exists(state_path):
        try:
            with open(state_path, encoding="utf-8") as f:
                state = json.load(f)
        except (json.JSONDecodeError, OSError, UnicodeError):
            # Corrupted / non-UTF-8 state must block, never traceback (FR-G4).
            print("ERROR: state.json exists but is unreadable. Fix it before real analysis.", file=sys.stderr)
            sys.exit(1)
        if not isinstance(state, dict):
            print("ERROR: state.json must be a JSON object. Fix it before real analysis.", file=sys.stderr)
            sys.exit(1)
        data_class = "real" if state.get("data_class") is None else state.get("data_class")
        if data_class == "generated_fake":
            print("ERROR: data_class generated_fake cannot be used for real analysis.", file=sys.stderr)
            sys.exit(1)
        if data_class not in ("real", "supplied_synthetic"):
            print("ERROR: state data_class is invalid. Fix it before real analysis.", file=sys.stderr)
            sys.exit(1)
        if check_real_data_gates is None or detect_schema is None:
            print("ERROR: shared real-data gate validation is unavailable. "
                  "Cannot run real analysis against existing state.", file=sys.stderr)
            sys.exit(1)
        # Last physical line of defence: re-runs do_validate via check_real_data_gates
        # (v1/v2/v3) and also requires on-disk qc_report when project_dir is provided.
        # Nested malformed gates/steps raise parse-type errors inside the shared
        # validator; fail closed here so we do not rewrite state_tool.
        try:
            ok, missing = check_real_data_gates(state, project_dir)
        except (TypeError, AttributeError, ValueError):
            print("ERROR: state.json has an invalid shape. Fix it before real analysis.", file=sys.stderr)
            sys.exit(1)
        if not ok:
            if missing == ["state_integrity"] or "state_integrity" in missing:
                print("ERROR: State integrity violations block real analysis. "
                      "Run state_tool.py validate and repair before retrying.", file=sys.stderr)
            else:
                detail = ""
                if state_tool is not None:
                    try:
                        gate_report, _gate_exit = state_tool.do_gate_check(
                            state, "real-analysis", project_dir,
                        )
                    except (TypeError, AttributeError, ValueError):
                        gate_report = {}
                    problems = gate_report.get("gate_problems", []) if isinstance(gate_report, dict) else []
                    labels = [
                        f"{item.get('gate')}:{item.get('reason')}"
                        for item in problems
                        if isinstance(item, dict)
                        and isinstance(item.get("gate"), str)
                        and isinstance(item.get("reason"), str)
                    ]
                    if labels:
                        detail = f" (gate problems: {', '.join(labels)})"
                print(
                    f"ERROR: Missing required real-data gate approvals: {missing}{detail}",
                    file=sys.stderr,
                )
            sys.exit(1)
    elif os.path.exists(gates_path):
        try:
            with open(gates_path, encoding="utf-8") as f:
                gates = json.load(f)
        except (json.JSONDecodeError, OSError, UnicodeError):
            print("ERROR: gates.json exists but is unreadable. Fix it before real analysis.", file=sys.stderr)
            sys.exit(1)
        required = {"4", "5", "9"}
        if not isinstance(gates, dict):
            print("ERROR: gates.json must be a JSON object of gate records.", file=sys.stderr)
            sys.exit(1)
        for key in required:
            info = gates.get(key)
            if info is not None and not isinstance(info, dict):
                print("ERROR: gates.json gate records must be objects.", file=sys.stderr)
                sys.exit(1)
        approved = {g for g in required if isinstance(gates.get(g), dict) and gates[g].get("status") == "approved"}
        missing = required - approved
        if missing:
            print(f"ERROR: Missing required gate approvals: {sorted(missing)}", file=sys.stderr)
            sys.exit(1)
    else:
        # No approval evidence at all (no state.json, no legacy gates.json):
        # real-data analysis is gated, so absence of gates means blocked.
        print("ERROR: No gate approval record found (state.json or gates.json). "
              "Real analysis requires gate.feasibility, gate.protocol and gate.qc approvals.", file=sys.stderr)
        sys.exit(1)

    # Check QC — fail-closed: missing file, unreadable file, non-object payload,
    # missing has_critical key (legacy reports), or anything other than explicit
    # boolean has_critical:false all block. Messages are static (no raw echo).
    qc_path = (resolve_qc_report_path(project_dir) if resolve_qc_report_path
               else os.path.join(project_dir, "qc-report.json"))
    if not os.path.exists(qc_path):
        print("ERROR: QC report not found. Run QC and produce qc-report.json "
              "with has_critical:false before real analysis.", file=sys.stderr)
        sys.exit(1)
    try:
        with open(qc_path, encoding="utf-8") as f:
            qc = json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeError):
        print("ERROR: qc-report.json exists but is unreadable. Resolve before real analysis.", file=sys.stderr)
        sys.exit(1)
    if not isinstance(qc, dict):
        print("ERROR: QC report must be a JSON object with an explicit boolean "
              "has_critical:false.", file=sys.stderr)
        sys.exit(1)
    if "has_critical" not in qc:
        print("ERROR: QC report is missing required has_critical key "
              "(legacy report shape). Re-run QC before real analysis.", file=sys.stderr)
        sys.exit(1)
    # Explicit boolean False only — null/0/""/non-bool must not fail-open.
    has_critical = qc.get("has_critical")
    if has_critical is True:
        print("ERROR: QC has critical flags. Resolve before running real analysis.", file=sys.stderr)
        sys.exit(1)
    if has_critical is not False:
        print("ERROR: QC report has invalid/ambiguous has_critical value; "
              "require explicit boolean false.", file=sys.stderr)
        sys.exit(1)

    result = _execute_mode(
        source="real",
        project_dir=project_dir,
        data_path=data_path,
        sap_version=sap_version,
        plan_path=plan_path,
        output_dir=output_dir,
        watermark=None,
    )
    result["data_class"] = data_class
    if data_class == "supplied_synthetic":
        provenance = state.get("data_provenance") if isinstance(state, dict) else None
        source_description = provenance.get("source_description") if isinstance(provenance, dict) else None
        if not isinstance(source_description, str) or not source_description.strip():
            print("ERROR: supplied_synthetic state is missing data provenance source_description.", file=sys.stderr)
            sys.exit(1)
        result["watermark"] = f"SYNTHETIC/PUBLIC DATA — provenance: {source_description.strip()}"
    return attach_results_sha256(result)


def _execute_mode(
    *,
    source: str,
    project_dir: str,
    data_path: str,
    sap_version: str,
    plan_path: Optional[str],
    output_dir: Optional[str],
    watermark: Optional[str],
) -> dict:
    try:
        raw_plan = load_plan(plan_path) if plan_path else None
        spec = validate_plan(raw_plan, purpose="execute") if raw_plan else None
        if source == "real" and plan_enables_test_mode(raw_plan, spec):
            raise AnalysisContractError("test_mode is not allowed for real analysis")
        is_descriptive = bool(spec and spec.get("primary_method") in {
            "proportion_difference", "direct_standardization", "kitagawa_decomposition",
        })
        if is_descriptive and not data_path.lower().endswith(".csv"):
            raise AnalysisContractError("descriptive estimators require individual-level CSV input")
        individual_df, counts = _load_data(
            data_path,
            dtype=_gee_cluster_csv_dtype(spec),
            descriptive=is_descriptive,
        )
        if spec is None:
            spec = default_legacy_spec(individual=individual_df is not None)
            if spec["primary_method"] == "aggregate":
                validate_aggregate_counts(counts)
        dest = output_dir or os.path.join(project_dir, "analysis", source)
        os.makedirs(dest, exist_ok=True)
        return execute_analysis(
            source=source,
            sap_version=sap_version,
            spec=spec,
            plan=raw_plan,
            individual_df=individual_df,
            counts=counts,
            data_path=data_path,
            plan_path=plan_path,
            output_dir=dest,
            effects_fn=compute_effects,
            aggregate_fn=effect_from_counts,
            watermark=watermark,
        )
    except AnalysisContractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    except MissingDependency as exc:
        print(
            f"ERROR: this analysis requires '{exc.dep}' but it is not installed. "
            "Install runtime deps (pip install -r requirements.txt) and re-run — "
            "an analysis must not be reported as a partial/skipped result.",
            file=sys.stderr,
        )
        sys.exit(1)


def _atomic_write_json(path: str, payload: dict) -> None:
    """Replace path only after a complete JSON document is on disk."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".results.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def main():
    parser = argparse.ArgumentParser(description="Run statistical analysis")
    parser.add_argument("--mode", required=True, choices=["synthetic", "real", "plan", "rehearsal"])
    parser.add_argument("--project-dir", required=True, help="Path to the project directory")
    parser.add_argument("--sap-version", default="v0.1")
    parser.add_argument("--data-path", help="Path to real data (required for real mode)")
    parser.add_argument("--plan-path", help="Path to analysis-plan.json (required for plan mode; used by real/rehearsal)")
    args = parser.parse_args()

    if args.mode in ("real", "rehearsal") and not args.data_path:
        print(f"ERROR: --data-path required for {args.mode} mode", file=sys.stderr)
        sys.exit(1)
    if args.mode == "synthetic" and args.plan_path and not args.data_path:
        print("ERROR: --data-path required for planned synthetic analysis mode", file=sys.stderr)
        sys.exit(1)

    # plan mode: emit a candidate R script + precondition report. No gates
    # (planning). Data is optional (used only for preconditions).
    if args.mode == "plan":
        if not args.plan_path:
            print("ERROR: --plan-path required for plan mode", file=sys.stderr)
            sys.exit(1)
        try:
            report = run_plan(args.project_dir, args.plan_path, args.data_path)
        except AnalysisContractError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(1)
        report_path = (resolve_analysis_plan_report_path(args.project_dir) if resolve_analysis_plan_report_path
                       else os.path.join(args.project_dir, "analysis", "plan-report.json"))
        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        _atomic_write_json(report_path, report)
        print(f"Analysis plan emitted.\n  Script (candidate, run in R): {report['script_path']}")
        print(f"  Plan report: {report_path}")
        for w in report["preconditions"]:
            print(f"  [{w['severity'].upper()}] {w['check']}: {w['detail']}")
        sys.exit(0)

    if args.mode == "rehearsal":
        # Physically separated tree — rehearsal outputs can never collide with
        # real artifacts (state-machine.md "Outside the DAG").
        output_dir = (resolve_rehearsal_analysis_dir(args.project_dir) if resolve_rehearsal_analysis_dir
                      else os.path.join(args.project_dir, "rehearsal", "analysis"))
    elif resolve_analysis_output_dir is not None:
        output_dir = resolve_analysis_output_dir(args.project_dir, args.mode)
    else:
        output_dir = os.path.join(args.project_dir, "analysis", args.mode)
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, "results.json")

    print(f"Running {args.mode} analysis...")

    if args.mode == "synthetic" and args.plan_path:
        result = _execute_mode(
            source="synthetic",
            project_dir=args.project_dir,
            data_path=args.data_path,
            sap_version=args.sap_version,
            plan_path=args.plan_path,
            output_dir=output_dir,
            watermark="NOT REAL DATA — SYNTHETIC MODE",
        )
    elif args.mode == "synthetic":
        result = run_synthetic(args.project_dir, args.sap_version)
    elif args.mode == "rehearsal":
        result = run_rehearsal(
            args.project_dir, args.data_path, args.sap_version,
            plan_path=args.plan_path, output_dir=output_dir,
        )
    else:
        result = run_real(
            args.project_dir, args.data_path, args.sap_version,
            plan_path=args.plan_path, output_dir=output_dir,
        )

    if args.mode != "synthetic":
        if result.get("execution_status") != "complete":
            print("ERROR: analysis did not complete", file=sys.stderr)
            sys.exit(1)

    _atomic_write_json(output_path, result)

    # Print summary
    effects = result.get("model_summary", {})
    print(f"\n--- Summary ---")
    print(f"  Risk Ratio: {effects.get('risk_ratio')}")
    print(f"  Odds Ratio: {effects.get('odds_ratio')}")
    for name, fit in result.get("model_fits", {}).items():
        if fit.get("status") == "ok":
            print(f"  {name}: {fit}")
    if result.get("watermark"):
        print(f"\n  *** {result['watermark']} ***")


if __name__ == "__main__":
    main()
