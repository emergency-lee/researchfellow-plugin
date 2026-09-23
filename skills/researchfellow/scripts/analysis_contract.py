#!/usr/bin/env python3
"""Plan validation, supported-combination dispatch, and result integrity.

Python executes a narrow whitelist. R execution is owned by r_backend (B);
binary coding and cohort aggregates are owned by binary_values / cohort_profile (C).
This module wires those APIs and does not reimplement them.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import uuid
import warnings
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


class AnalysisContractError(Exception):
    """PHI-safe analysis failure. Messages must never echo raw cell values."""


# ---------------------------------------------------------------------------
# Whitelists
# ---------------------------------------------------------------------------

# Python-engine plan keys. R-engine keys are B's whitelist (imported when present).
ALLOWED_PLAN_KEYS = frozenset({
    "estimand", "design", "primary_method", "confounding_strategy", "covariates",
    "missing_data", "missingness", "competing_risks", "sensitivity",
    "engine", "model_engine", "analysis_engine",
    "notes", "title", "version", "description",
    "id_var", "cluster_var",
    "outcome", "group", "group_labels", "strata", "standard",
})

ALLOWED_ESTIMAND_KEYS = frozenset({
    "population", "exposure_var", "outcome_var", "time_var", "measure",
    "comparator", "strata_var",
})

UNSAFE_ALWAYS = frozenset({
    "formula", "r_code", "expression", "eval", "code", "model_code",
    "custom_r", "script", "r_source",
})

# Python forbids these even as nested execution controls. R receives them only
# through B's declared objects (uncertainty/weighting), never as top-level seed.
PYTHON_FORBIDDEN_EXEC = frozenset({
    "bootstrap_reps", "bootstrap", "seed", "truncate", "truncation", "ps_truncate",
    "mice", "imputation", "family", "link", "offset", "cluster_robust",
    "time_varying", "random_effects", "matching_caliper",
    "weights", "weight_var", "uncertainty", "weighting", "test_mode", "variance",
    "options",
})

# Fallback copy of B's published key sets (r_backend.py). Prefer live B attributes.
_B_TOP_FALLBACK = frozenset({
    "primary_method", "confounding_strategy", "covariates", "missing_data",
    "estimand", "sensitivity", "uncertainty", "weighting", "design",
    "competing_risks", "engine", "test_mode", "cluster_var", "id_var",
    "strata_var", "variance", "options", "title", "notes", "sap_version",
    "generated_at", "population", "label", "version", "name", "description",
    "author", "design_notes",
})
_B_ESTIMAND_FALLBACK = frozenset({
    "exposure_var", "outcome_var", "time_var", "measure", "target",
    "population", "comparator", "strata_var", "contrast",
})
_B_UNCERTAINTY_FALLBACK = frozenset({"method", "reps", "seed", "test_mode", "variance"})
_B_WEIGHTING_FALLBACK = frozenset({"stabilized", "truncation", "estimand", "target"})
_A_ENGINE_ALIASES = frozenset({"model_engine", "analysis_engine", "missingness"})

# Keys that look like executable options if they appear anywhere unexpected.
EXECUTION_OPTION_NAMES = UNSAFE_ALWAYS | PYTHON_FORBIDDEN_EXEC

PYTHON_METHODS = frozenset({
    "logistic", "cox_ph", "poisson_robust", "linear", "aggregate",
    "gee_logistic", "proportion_difference", "direct_standardization",
    "kitagawa_decomposition",
})
DESCRIPTIVE_METHODS = frozenset({
    "proportion_difference", "direct_standardization", "kitagawa_decomposition",
})
PYTHON_CONFOUNDING = frozenset({"none", "multivariable"})
PYTHON_MISSING = frozenset({"error", "complete_case"})
ENGINES = frozenset({"python", "r"})

# (primary_method, confounding_strategy) executed in this process.
PYTHON_SUPPORTED_COMBOS = frozenset({
    ("logistic", "none"),
    ("logistic", "multivariable"),
    ("cox_ph", "none"),
    ("cox_ph", "multivariable"),
    ("poisson_robust", "none"),
    ("poisson_robust", "multivariable"),
    ("linear", "none"),
    ("linear", "multivariable"),
    ("aggregate", "none"),
    ("gee_logistic", "none"),
    ("gee_logistic", "multivariable"),
})

_DEFAULT_MEASURE = {
    "logistic": "OR",
    "firth_logistic": "OR",
    "gee_logistic": "OR",
    "cox_ph": "HR",
    "poisson_robust": "RR",
    "linear": "MD",
    "aggregate": "OR",
}

_METHOD_FIT_KEY = {
    "logistic": "glm_binomial",
    "aggregate": "glm_binomial",
    "cox_ph": "cox",
    "poisson_robust": "poisson_robust",
    "linear": "linear",
    "gee_logistic": "gee_logistic",
}

GEE_ESTIMAND_KEYS = ALLOWED_ESTIMAND_KEYS | frozenset({"target"})


# ---------------------------------------------------------------------------
# Optional sibling APIs (B / C). Never copy their logic.
# ---------------------------------------------------------------------------

def _import_parse_binary():
    try:
        from binary_values import parse_binary  # type: ignore
        return parse_binary
    except ImportError:
        return None


def _import_profile_dataframe():
    try:
        from cohort_profile import profile_dataframe  # type: ignore
        return profile_dataframe
    except ImportError:
        return None


def _import_r_backend():
    try:
        import r_backend  # type: ignore
        return r_backend
    except ImportError:
        return None


def _import_gee_backend():
    try:
        import gee_backend  # type: ignore
        return gee_backend
    except ImportError:
        return None


def _b_keysets():
    """Live B whitelists when the module is importable; otherwise the synced fallback."""
    backend = _import_r_backend()
    top = est = unc = wgt = None
    if backend is not None:
        top = getattr(backend, "ALLOWED_TOP_KEYS", None)
        est = getattr(backend, "ALLOWED_ESTIMAND_KEYS", None)
        unc = getattr(backend, "ALLOWED_UNCERTAINTY_KEYS", None)
        wgt = getattr(backend, "ALLOWED_WEIGHTING_KEYS", None)
    top_set = frozenset(top) if top else _B_TOP_FALLBACK
    est_set = frozenset(est) if est else _B_ESTIMAND_FALLBACK
    unc_set = frozenset(unc) if unc else _B_UNCERTAINTY_FALLBACK
    wgt_set = frozenset(wgt) if wgt else _B_WEIGHTING_FALLBACK
    return top_set | _A_ENGINE_ALIASES, est_set, unc_set, wgt_set


# ---------------------------------------------------------------------------
# Canonical JSON / integrity
# ---------------------------------------------------------------------------

def canonical_dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_sources(paths: Sequence[str]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(os.path.basename(path).encode("utf-8"))
        digest.update(b"\0")
        with open(path, "rb") as handle:
            digest.update(handle.read())
        digest.update(b"\0")
    return digest.hexdigest()


def attach_results_sha256(result: Dict[str, Any]) -> Dict[str, Any]:
    """Canonical JSON sha256 excluding this field. Tamper detection, not authenticity."""
    body = {key: value for key, value in result.items() if key != "results_sha256"}
    result["results_sha256"] = sha256_text(canonical_dumps(body))
    return result


def require_finite(value: Any, what: str = "estimate") -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise AnalysisContractError(f"nonfinite {what}") from exc
    if not math.isfinite(number):
        raise AnalysisContractError(f"nonfinite {what}")
    return number


def cell(value: float, unit: str, label: str) -> Dict[str, Any]:
    return {"value": require_finite(value, label), "unit": unit, "label": label}


def jsonable(obj: Any) -> Any:
    """Convert numpy/pandas scalars so JSON allow_nan=False can serialize the envelope."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, dict):
        return {str(key): jsonable(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(item) for item in obj]
    if isinstance(obj, int) and not isinstance(obj, bool):
        return int(obj)
    if isinstance(obj, float):
        return require_finite(obj, "numeric_result")
    try:
        import numpy as np
        if isinstance(obj, np.generic):
            return jsonable(obj.item())
    except Exception:
        pass
    raise AnalysisContractError("result contains a non-JSON value")


# ---------------------------------------------------------------------------
# Plan validation
# ---------------------------------------------------------------------------

def load_plan(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            plan = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnalysisContractError("analysis plan is unreadable") from exc
    if not isinstance(plan, dict):
        raise AnalysisContractError("analysis plan must be a JSON object")
    return plan


def _reject_unknown_keys(mapping: Mapping[str, Any], allowed: frozenset, where: str) -> None:
    unknown = [key for key in mapping.keys() if key not in allowed]
    if not unknown:
        return
    execution_like = [key for key in unknown if key in EXECUTION_OPTION_NAMES or key.endswith("_var") or key.endswith("_option")]
    if execution_like or unknown:
        raise AnalysisContractError(f"unknown {where} keys are not executable")


def _as_str_list(value: Any, field: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise AnalysisContractError(f"{field} must be a list of names")
    return [item.strip() for item in value]


def _flag_true(value: Any) -> bool:
    if value is True:
        return True
    if isinstance(value, str) and value.strip().lower() in {"true", "yes"}:
        return True
    return False


def plan_enables_test_mode(plan: Optional[Mapping[str, Any]] = None, spec: Optional[Mapping[str, Any]] = None) -> bool:
    """True when plan.test_mode or plan.uncertainty.test_mode is enabled."""
    blobs: List[Any] = []
    if isinstance(spec, Mapping):
        blobs.append(spec)
        blobs.append(spec.get("uncertainty") or {})
    if isinstance(plan, Mapping):
        blobs.append(plan)
        blobs.append(plan.get("uncertainty") or {})
    for blob in blobs:
        if isinstance(blob, Mapping) and _flag_true(blob.get("test_mode")):
            return True
    return False


def normalize_engine(plan: Mapping[str, Any]) -> Optional[str]:
    present = []
    for key in ("engine", "model_engine", "analysis_engine"):
        if key in plan and plan[key] is not None:
            present.append((key, plan[key]))
    if not present:
        return None
    values = {str(item[1]).strip().lower() for item in present}
    if len(values) != 1:
        raise AnalysisContractError("conflicting model engine fields")
    engine = values.pop()
    if engine not in ENGINES and engine != "external":
        raise AnalysisContractError("unknown analysis engine")
    return engine


def validate_plan(plan: Mapping[str, Any], *, purpose: str = "execute") -> Dict[str, Any]:
    """Strict structural validation. External plans are structurally accepted only for registration."""
    if not isinstance(plan, Mapping):
        raise AnalysisContractError("analysis plan must be a JSON object")
    for key in UNSAFE_ALWAYS:
        if key in plan:
            raise AnalysisContractError("unsupported execution option")

    engine = normalize_engine(plan)
    if engine == "external" and purpose != "register":
        raise AnalysisContractError(
            "external analyses are not executed by analysis_runner.py; "
            "use external_analysis.py register"
        )
    estimand = plan.get("estimand") or {}
    if estimand is None:
        estimand = {}
    if not isinstance(estimand, Mapping):
        raise AnalysisContractError("estimand must be an object")
    if "formula" in estimand:
        raise AnalysisContractError("arbitrary formula evaluation is not allowed")

    method = plan.get("primary_method")
    if method is not None and not isinstance(method, str):
        raise AnalysisContractError("primary_method is invalid")

    if engine == "external":
        _reject_unknown_keys(plan, ALLOWED_PLAN_KEYS | frozenset({"external", "primary_cell"}), "plan")
        if not isinstance(plan.get("external"), Mapping):
            raise AnalysisContractError("external registration metadata is required")
        primary_cell = plan.get("primary_cell")
        if not isinstance(primary_cell, str) or not primary_cell.strip():
            raise AnalysisContractError("primary_cell is required for external registration")
        return {
            "primary_method": method,
            "confounding_strategy": "none",
            "covariates": [],
            "missing_data": "error",
            "estimand": {
                "exposure_var": "exposed", "outcome_var": "event", "time_var": "time",
                "measure": None, "target": None, "population": None,
                "comparator": None, "strata_var": None,
            },
            "engine": "external",
            "external": dict(plan["external"]),
            "primary_cell": primary_cell.strip(),
        }

    if method in DESCRIPTIVE_METHODS and engine not in (None, "python"):
        raise AnalysisContractError("descriptive estimators are supported only by the Python engine")

    if engine == "r":
        top_keys, est_keys, unc_keys, wgt_keys = _b_keysets()
        _reject_unknown_keys(plan, top_keys, "plan")
        _reject_unknown_keys(estimand, est_keys, "estimand")
        uncertainty = plan.get("uncertainty") or {}
        if uncertainty in (None, [], {}):
            uncertainty = {}
        elif not isinstance(uncertainty, Mapping):
            raise AnalysisContractError("uncertainty is invalid")
        else:
            _reject_unknown_keys(uncertainty, unc_keys, "uncertainty")
        weighting = plan.get("weighting") or {}
        if weighting in (None, [], {}):
            weighting = {}
        elif not isinstance(weighting, Mapping):
            raise AnalysisContractError("weighting is invalid")
        else:
            _reject_unknown_keys(weighting, wgt_keys, "weighting")
        for forbidden in ("seed", "bootstrap", "bootstrap_reps"):
            if forbidden in plan:
                raise AnalysisContractError("unsupported execution option")
    else:
        if method in DESCRIPTIVE_METHODS:
            if any(key in plan and plan.get(key) not in (None, {}, []) for key in ("weights", "weight_var", "weighting")):
                raise AnalysisContractError("descriptive estimators do not support analytic weights")
            if any(key in plan and plan.get(key) not in (None, {}, []) for key in ("imputation", "mice")):
                raise AnalysisContractError("descriptive estimators do not support imputation")
            if "clusters" in plan:
                raise AnalysisContractError("descriptive estimators do not support clusters")
        elif any(key in plan and plan.get(key) not in (None, {}, []) for key in ("outcome", "group", "group_labels", "strata", "standard")):
            raise AnalysisContractError("descriptive plan fields require a descriptive primary_method")
        _reject_unknown_keys(plan, ALLOWED_PLAN_KEYS, "plan")
        python_estimand_keys = GEE_ESTIMAND_KEYS if method == "gee_logistic" else ALLOWED_ESTIMAND_KEYS
        _reject_unknown_keys(estimand, python_estimand_keys, "estimand")
        for key in PYTHON_FORBIDDEN_EXEC:
            if key in plan and plan.get(key) not in (None, {}, []):
                raise AnalysisContractError("unsupported execution option")
        uncertainty, weighting = {}, {}

    strategy = plan.get("confounding_strategy")
    if strategy is not None and not isinstance(strategy, str):
        raise AnalysisContractError("confounding_strategy is invalid")
    covariates = _as_str_list(plan.get("covariates"), "covariates")

    missing_raw = plan.get("missing_data", plan.get("missingness"))
    if missing_raw is None:
        missing_data = "error"
    elif isinstance(missing_raw, str) and missing_raw.strip():
        missing_data = missing_raw.strip()
    else:
        raise AnalysisContractError("missing_data is invalid")

    competing = plan.get("competing_risks") or {}
    if competing in (None, {}):
        competing = {}
    elif not isinstance(competing, Mapping):
        raise AnalysisContractError("competing_risks is invalid")

    sensitivity = plan.get("sensitivity") or []
    if sensitivity in (None, []):
        sensitivity = []
    elif not isinstance(sensitivity, list) or any(not isinstance(item, str) for item in sensitivity):
        raise AnalysisContractError("sensitivity is invalid")

    cluster_var = plan.get("cluster_var")
    if cluster_var not in (None, "", False):
        if purpose == "execute" and (engine or "python") == "python" and method != "gee_logistic":
            raise AnalysisContractError("clustered analyses are unsupported in the Python engine")

    spec = {
        "primary_method": method,
        "confounding_strategy": strategy if strategy is not None else "none",
        "covariates": covariates,
        "missing_data": missing_data,
        "estimand": {
            "exposure_var": estimand.get("exposure_var") or "exposed",
            "outcome_var": estimand.get("outcome_var") or "event",
            "time_var": estimand.get("time_var") or "time",
            "measure": estimand.get("measure"),
            "target": estimand.get("target"),
            "population": estimand.get("population"),
            "comparator": estimand.get("comparator"),
            "strata_var": estimand.get("strata_var"),
        },
        "engine": engine,
        "sensitivity": list(sensitivity),
        "competing_risks": dict(competing),
        "id_var": plan.get("id_var"),
        "cluster_var": cluster_var if cluster_var not in (None, "", False) else None,
        "design": plan.get("design"),
        "uncertainty": dict(uncertainty) if isinstance(uncertainty, Mapping) else {},
        "weighting": dict(weighting) if isinstance(weighting, Mapping) else {},
        "test_mode": plan.get("test_mode"),
        "variance": plan.get("variance"),
    }

    if method in DESCRIPTIVE_METHODS:
        spec["outcome"] = plan.get("outcome")
        spec["group"] = plan.get("group")
        spec["group_labels"] = plan.get("group_labels")
        spec["strata"] = plan.get("strata")
        spec["standard"] = plan.get("standard")

    if purpose == "execute":
        _validate_executable(spec, plan)
    return spec


def _validate_executable(spec: Dict[str, Any], plan: Mapping[str, Any]) -> None:
    method = spec["primary_method"]
    if not method:
        raise AnalysisContractError("primary_method is required for execution")
    strategy = spec["confounding_strategy"] or "none"
    spec["confounding_strategy"] = strategy
    missing_data = spec["missing_data"]
    engine = spec["engine"]

    if spec["sensitivity"]:
        raise AnalysisContractError("unsupported sensitivity analysis")
    competing = spec.get("competing_risks") or {}
    if competing.get("present") and method != "cox_ph":
        raise AnalysisContractError("unsupported competing-risks combination")
    if competing.get("present") and competing.get("approach") not in (None, "cause_specific"):
        raise AnalysisContractError("unsupported competing-risks approach")

    if spec["covariates"] and strategy == "none":
        raise AnalysisContractError("covariates require confounding_strategy=multivariable")
    if strategy == "multivariable" and method == "aggregate":
        raise AnalysisContractError("aggregate count-only analysis cannot adjust for covariates")

    if engine == "r":
        backend = _import_r_backend()
        if backend is not None and hasattr(backend, "validate_plan"):
            try:
                cfg = backend.validate_plan(dict(plan))
            except AnalysisContractError:
                raise
            except Exception:
                raise AnalysisContractError("unsupported R analysis combination") from None
            else:
                _apply_r_validated_estimand(spec, cfg)
        spec["engine"] = "r"
        return
    if engine not in (None, "python"):
        raise AnalysisContractError("unknown analysis engine")

    if method in DESCRIPTIVE_METHODS:
        _validate_descriptive_plan(spec, plan)
        spec["engine"] = "python"
        return

    if method not in PYTHON_METHODS:
        raise AnalysisContractError("unsupported primary_method for the Python engine")
    if strategy not in PYTHON_CONFOUNDING:
        raise AnalysisContractError("unsupported confounding_strategy for the Python engine")
    if missing_data not in PYTHON_MISSING:
        raise AnalysisContractError("unsupported missing_data handling")
    if (method, strategy) not in PYTHON_SUPPORTED_COMBOS:
        raise AnalysisContractError("unsupported analysis combination")
    spec["engine"] = "python"
    if method == "gee_logistic":
        _validate_gee_executable(spec, plan)


def _validate_descriptive_plan(spec: Dict[str, Any], plan: Mapping[str, Any]) -> None:
    """Reject unsupported adjustments explicitly and validate descriptive inputs."""
    if spec.get("covariates"):
        raise AnalysisContractError("descriptive estimators do not support covariates")
    if spec.get("confounding_strategy") not in (None, "none"):
        raise AnalysisContractError("descriptive estimators do not support covariate adjustment")
    if plan.get("cluster_var") not in (None, "", False) or plan.get("id_var") not in (None, "", False) or "clusters" in plan:
        raise AnalysisContractError("descriptive estimators do not support clusters")
    outcome = spec.get("outcome")
    group = spec.get("group")
    if not isinstance(outcome, str) or not outcome.strip():
        raise AnalysisContractError("descriptive estimators require an outcome column")
    if not isinstance(group, str) or not group.strip():
        raise AnalysisContractError("descriptive estimators require a group column")
    spec["outcome"] = outcome.strip()
    spec["group"] = group.strip()

    if spec["primary_method"] == "direct_standardization":
        strata = _as_str_list(plan.get("strata"), "strata")
        if not strata:
            raise AnalysisContractError("direct_standardization requires strata columns")
        standard = plan.get("standard")
        if standard != "pooled" and not isinstance(standard, Mapping):
            raise AnalysisContractError("standard must be 'pooled' or an object with weights")
        if isinstance(standard, Mapping) and set(standard) != {"weights"}:
            raise AnalysisContractError("standard must contain only weights")
        if isinstance(standard, Mapping) and not isinstance(standard.get("weights"), Mapping):
            raise AnalysisContractError("standard.weights must be an object")
        if len(set(strata)) != len(strata) or outcome in strata or group in strata:
            raise AnalysisContractError("strata columns must be unique and distinct from outcome and group")
        spec["strata"] = strata
        spec["standard"] = dict(standard) if isinstance(standard, Mapping) else standard
    elif spec["primary_method"] == "kitagawa_decomposition":
        strata = _as_str_list(plan.get("strata"), "strata")
        if not strata:
            raise AnalysisContractError("kitagawa_decomposition requires strata columns")
        if len(set(strata)) != len(strata) or outcome in strata or group in strata:
            raise AnalysisContractError("strata columns must be unique and distinct from outcome and group")
        spec["strata"] = strata
        if "standard" in plan:
            raise AnalysisContractError("standard is only supported by direct_standardization")
    else:
        if "strata" in plan or "standard" in plan:
            raise AnalysisContractError("strata and standard are not used by proportion_difference")

    labels = plan.get("group_labels")
    if labels is not None and not (
        isinstance(labels, Mapping) and all(isinstance(k, str) and isinstance(v, str) for k, v in labels.items())
        or isinstance(labels, list) and len(labels) == 2 and all(isinstance(v, str) for v in labels)
    ):
        raise AnalysisContractError("group_labels must be a two-label mapping or list")
    spec["group_labels"] = dict(labels) if isinstance(labels, Mapping) else list(labels) if isinstance(labels, list) else None


def _apply_r_validated_estimand(spec: Dict[str, Any], cfg: Any) -> None:
    """Copy executed target/measure from B's validate_plan return shape.

    r_backend returns a flat config with top-level target and measure. Do not
    assume every R route is conditional.
    """
    if not isinstance(cfg, Mapping):
        return
    target = cfg.get("target") if "target" in cfg else None
    measure = cfg.get("measure") if "measure" in cfg else None
    if target not in (None, ""):
        spec["estimand"]["target"] = target
    if measure not in (None, ""):
        spec["estimand"]["measure"] = measure


def _validate_gee_executable(spec: Dict[str, Any], plan: Mapping[str, Any]) -> None:
    cluster_var = spec.get("cluster_var")
    if not isinstance(cluster_var, str) or not cluster_var.strip():
        raise AnalysisContractError("gee_logistic requires cluster_var")
    spec["cluster_var"] = cluster_var.strip()
    measure = spec["estimand"].get("measure") or _DEFAULT_MEASURE["gee_logistic"]
    if not isinstance(measure, str) or measure.strip().upper() != "OR":
        raise AnalysisContractError("gee_logistic reports a population-averaged OR")
    spec["estimand"]["measure"] = "OR"
    target = spec["estimand"].get("target")
    if target not in (None, "", "population_averaged"):
        raise AnalysisContractError("gee_logistic only supports estimand.target=population_averaged")
    spec["estimand"]["target"] = "population_averaged"
    raw_estimand = plan.get("estimand") or {}
    if isinstance(raw_estimand, Mapping):
        if raw_estimand.get("time_var") not in (None, ""):
            raise AnalysisContractError("gee_logistic does not support a time horizon")
        if raw_estimand.get("strata_var") not in (None, ""):
            raise AnalysisContractError("gee_logistic does not support strata")
    id_var = spec.get("id_var")
    if id_var in (None, "", False):
        spec["id_var"] = None
    elif not isinstance(id_var, str) or not id_var.strip():
        raise AnalysisContractError("id_var is invalid")
    else:
        spec["id_var"] = id_var.strip()


def default_legacy_spec(*, individual: bool) -> Dict[str, Any]:
    """Narrow legacy route when --plan-path is omitted."""
    method = "logistic" if individual else "aggregate"
    return {
        "primary_method": method,
        "confounding_strategy": "none",
        "covariates": [],
        "missing_data": "error",
        "estimand": {
            "exposure_var": "exposed",
            "outcome_var": "event",
            "time_var": "time",
            "measure": "OR",
            "target": None,
            "population": None,
            "comparator": None,
            "strata_var": None,
        },
        "engine": "python",
        "sensitivity": [],
        "competing_risks": {},
        "id_var": None,
        "cluster_var": None,
        "design": None,
        "route": "legacy_unadjusted_individual" if individual else "legacy_count_only",
    }


# ---------------------------------------------------------------------------
# Data coding (C owns parse_binary; fallback is numeric 0/1 only)
# ---------------------------------------------------------------------------

def _is_missing_token(value: Any) -> bool:
    if value is None:
        return True
    try:
        if value is getattr(__import__("pandas"), "NA", object()):
            return True
    except Exception:
        pass
    try:
        if isinstance(value, float) and math.isnan(value):
            return True
    except Exception:
        pass
    text = str(value).strip() if isinstance(value, str) else None
    if text == "":
        return True
    return False


def parse_binary_column(values: Iterable[Any], column: str) -> List[Optional[int]]:
    """Map a column through C.parse_binary when installed.

    Without C, only numeric/bool 0|1 and missing sentinels are accepted. String
    tokens such as yes/no are not interpreted here.
    """
    parse_binary = _import_parse_binary()
    out: List[Optional[int]] = []
    for value in values:
        try:
            if parse_binary is not None:
                parsed = parse_binary(value)
            else:
                parsed = _numeric_binary_only(value)
        except (ValueError, TypeError):
            raise AnalysisContractError("invalid binary value") from None
        if parsed is None:
            out.append(None)
            continue
        if parsed not in (0, 1):
            raise AnalysisContractError("invalid binary value")
        out.append(int(parsed))
    return out


def _import_is_missing():
    try:
        from binary_values import is_missing_value  # type: ignore
        return is_missing_value
    except ImportError:
        return _is_missing_token


def _cluster_identity(value: Any) -> Any:
    """Hashable cluster key. Non-numeric labels are not numeric-coerced."""
    is_missing = _import_is_missing()
    try:
        missing = bool(is_missing(value))
    except Exception:
        missing = _is_missing_token(value)
    if missing:
        return None
    if isinstance(value, str):
        return ("str", value)
    if isinstance(value, (bytes, bytearray)):
        return ("bytes", bytes(value))
    if isinstance(value, bool):
        return ("bool", bool(value))
    if isinstance(value, int) and not isinstance(value, bool):
        return ("int", int(value))
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        if value.is_integer() and abs(value) <= 2 ** 53:
            return ("int", int(value))
        return ("float", value)
    item = getattr(value, "item", None)
    if callable(item):
        try:
            inner = item()
        except Exception:
            inner = None
        if inner is not None and inner is not value and not hasattr(inner, "shape"):
            return _cluster_identity(inner)
    try:
        hash(value)
    except TypeError:
        raise AnalysisContractError("invalid cluster identifiers") from None
    return ("obj", type(value).__name__, value)


def cluster_identities(values: Iterable[Any]) -> List[Any]:
    """Map cluster labels to equality-preserving keys. Missing IDs fail."""
    return _identifier_keys(values, missing_message="missing cluster identifiers")


def _identifier_keys(values: Iterable[Any], *, missing_message: str) -> List[Any]:
    keys: List[Any] = []
    for value in values:
        key = _cluster_identity(value)
        if key is None:
            raise AnalysisContractError(missing_message)
        keys.append(key)
    return keys


def _cluster_codes(keys: Sequence[Any]) -> List[int]:
    mapping: Dict[Any, int] = {}
    codes: List[int] = []
    for key in keys:
        code = mapping.get(key)
        if code is None:
            code = len(mapping)
            mapping[key] = code
        codes.append(code)
    return codes


def check_iid_identifiers(df: Any, spec: Dict[str, Any]) -> None:
    """iid Python fits: explicit id_var must be unique and non-missing.

    Duplicate IDs are unsupported dependence. Missing IDs are invalid.
    Absence of id_var is recorded as independence_assumed/not_verified — rows
    are not asserted to be unique persons.
    """
    id_var = spec.get("id_var")
    if not id_var:
        spec["independence"] = "independence_assumed/not_verified"
        return
    if df is None:
        raise AnalysisContractError("id_var requires individual-level records")
    columns = getattr(df, "columns", [])
    if id_var not in columns:
        raise AnalysisContractError("id_var is missing from the extract")
    is_missing = _import_is_missing()
    counts: Dict[Any, int] = {}
    n_missing = 0
    for value in df[id_var].tolist():
        try:
            missing = bool(is_missing(value))
        except Exception:
            missing = _is_missing_token(value)
        if missing:
            n_missing += 1
            continue
        try:
            counts[value] = counts.get(value, 0) + 1
        except TypeError:
            raise AnalysisContractError("invalid IDs") from None
    if n_missing:
        raise AnalysisContractError("invalid IDs")
    if any(n > 1 for n in counts.values()):
        raise AnalysisContractError("unsupported dependence")
    spec["independence"] = "unique_id_var"


def _check_gee_id_var(df: Any, spec: Mapping[str, Any], analysis_cols: Sequence[str]) -> None:
    """Honor a declared GEE id_var without nested repeated-person modeling."""
    id_var = spec.get("id_var")
    if not id_var:
        return
    columns = getattr(df, "columns", [])
    if id_var not in columns:
        raise AnalysisContractError("id_var is missing from the extract")
    if id_var in analysis_cols:
        raise AnalysisContractError("id_var cannot be an analysis column")
    keys = _identifier_keys(df[id_var].tolist(), missing_message="invalid IDs")
    if id_var != spec.get("cluster_var") and len(keys) != len(set(keys)):
        raise AnalysisContractError("unsupported dependence")


def _analytic_id_count(df: Any, spec: Mapping[str, Any]) -> Optional[int]:
    id_var = spec.get("id_var")
    if not id_var:
        return None
    columns = getattr(df, "columns", [])
    if id_var not in columns:
        raise AnalysisContractError("id_var is missing from the extract")
    keys = _identifier_keys(df[id_var].tolist(), missing_message="invalid IDs")
    return len(set(keys))


def counts_from_individual(df: Any, exposure_col: str = "exposed", outcome_col: str = "event") -> Dict[str, int]:
    """2x2 counts via C.parse_binary. Missing is neither exposed nor an event."""
    total = int(len(df))
    columns = getattr(df, "columns", [])
    if exposure_col not in columns:
        return {
            "total": total, "exposed": 0, "unexposed": 0,
            "events_exposed": 0, "events_unexposed": 0,
        }
    exp = parse_binary_column(df[exposure_col].tolist(), exposure_col)
    if outcome_col in columns:
        outc = parse_binary_column(df[outcome_col].tolist(), outcome_col)
    else:
        outc = [None] * len(exp)
    n_exp = n_unexp = ev_exp = ev_unexp = 0
    for exposed, event in zip(exp, outc):
        if exposed == 1:
            n_exp += 1
            if event == 1:
                ev_exp += 1
        elif exposed == 0:
            n_unexp += 1
            if event == 1:
                ev_unexp += 1
    return {
        "total": total,
        "exposed": n_exp,
        "unexposed": n_unexp,
        "events_exposed": ev_exp,
        "events_unexposed": ev_unexp,
    }


def _numeric_binary_only(value: Any) -> Optional[int]:
    if _is_missing_token(value):
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        if value == 0:
            return 0
        if value == 1:
            return 1
        raise ValueError("invalid binary value")
    # Strings and other tokens require C. Do not guess; do not echo.
    if _import_parse_binary() is None:
        raise AnalysisContractError("binary_values parser is not installed")
    raise ValueError("invalid binary value")


def _numeric_column(series: Any, label: str) -> Any:
    try:
        import pandas as pd
    except ImportError as exc:
        raise AnalysisContractError("pandas is required") from exc
    try:
        converted = pd.to_numeric(series, errors="raise")
    except Exception as exc:
        raise AnalysisContractError("non-numeric covariate values") from exc
    finite = converted.dropna()
    if len(finite) and not bool(finite.map(math.isfinite).all()):
        raise AnalysisContractError("nonfinite covariate values")
    return converted


def apply_missing_policy(df: Any, columns: Sequence[str], policy: str) -> Tuple[Any, Dict[str, int]]:
    n_original = int(len(df))
    if not columns:
        return df, {"n_original": n_original, "n_analyzed": n_original, "n_excluded": 0}
    missing_mask = df[list(columns)].isna().any(axis=1)
    n_excluded = int(missing_mask.sum())
    if n_excluded and policy == "error":
        raise AnalysisContractError(
            "missing values in analysis columns; use missing_data=complete_case or fix the extract"
        )
    if policy == "complete_case":
        df = df.loc[~missing_mask].copy()
    elif n_excluded:
        raise AnalysisContractError("unsupported missing_data handling")
    n_analyzed = int(len(df))
    if n_analyzed <= 0:
        raise AnalysisContractError("no rows remaining after missing-data handling")
    return df, {"n_original": n_original, "n_analyzed": n_analyzed, "n_excluded": n_original - n_analyzed}


def validate_aggregate_counts(counts: Mapping[str, Any]) -> Dict[str, int]:
    required = ("exposed", "unexposed", "events_exposed", "events_unexposed")
    clean: Dict[str, int] = {}
    for key in required:
        value = counts.get(key, 0) if key in counts or key in ("exposed", "unexposed") else None
        if key not in counts:
            raise AnalysisContractError("aggregate counts are incomplete")
        value = counts[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AnalysisContractError("invalid aggregate counts")
        if not math.isfinite(float(value)) or float(value) < 0 or float(value) != int(value):
            raise AnalysisContractError("invalid aggregate counts")
        clean[key] = int(value)
    if clean["events_exposed"] > clean["exposed"] or clean["events_unexposed"] > clean["unexposed"]:
        raise AnalysisContractError("invalid aggregate counts")
    clean["total"] = clean["exposed"] + clean["unexposed"]
    return clean


# ---------------------------------------------------------------------------
# Model fits (Python engine)
# ---------------------------------------------------------------------------

def _design_matrix(df: Any, exposure: str, covariates: Sequence[str]) -> Any:
    import statsmodels.api as sm
    cols = [exposure, *covariates]
    missing = [name for name in cols if name not in df.columns]
    if missing:
        raise AnalysisContractError("required analysis columns are missing")
    frame = df[cols].copy()
    frame[exposure] = _numeric_column(frame[exposure], exposure)
    for name in covariates:
        frame[name] = _numeric_column(frame[name], name)
    if frame.isna().any().any():
        raise AnalysisContractError("missing values in analysis columns")
    return sm.add_constant(frame.astype(float), has_constant="add")


def _check_fit(result: Any, exposure: str) -> Tuple[float, float, float, float]:
    params = result.params
    pvalues = result.pvalues
    conf = result.conf_int()
    if hasattr(params, "get"):
        if exposure not in getattr(params, "index", []):
            raise AnalysisContractError("exposure coefficient is missing")
        beta = float(params[exposure])
        p_value = float(pvalues[exposure])
        lo, hi = (float(conf.loc[exposure, 0]), float(conf.loc[exposure, 1])) if hasattr(conf, "loc") else (float(conf[exposure][0]), float(conf[exposure][1]))
    else:
        names = list(result.model.exog_names)
        if exposure not in names:
            raise AnalysisContractError("exposure coefficient is missing")
        idx = names.index(exposure)
        beta = float(params[idx])
        p_value = float(pvalues[idx])
        lo, hi = float(conf[idx][0]), float(conf[idx][1])
    if not all(math.isfinite(v) for v in (beta, lo, hi, p_value)):
        raise AnalysisContractError("nonfinite model results")
    if getattr(result, "mle_retvals", None) and result.mle_retvals.get("converged") is False:
        raise AnalysisContractError("model did not converge")
    return beta, lo, hi, p_value


def fit_logistic(df: Any, outcome: str, exposure: str, covariates: Sequence[str]) -> Dict[str, Any]:
    import statsmodels.api as sm
    y = _numeric_column(df[outcome], outcome).astype(float)
    if set(y.dropna().unique()) - {0.0, 1.0}:
        raise AnalysisContractError("logistic outcome must be binary")
    x = _design_matrix(df, exposure, covariates)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fitted = sm.Logit(y, x).fit(disp=0, maxiter=200)
    except Exception as exc:
        name = type(exc).__name__
        if "separat" in name.lower() or "singular" in name.lower():
            raise AnalysisContractError("separation or singular fit") from None
        raise AnalysisContractError("logistic fit failed") from None
    if not bool(getattr(fitted, "mle_retvals", {}).get("converged", True)):
        raise AnalysisContractError("model did not converge")
    beta, lo, hi, p_value = _check_fit(fitted, exposure)
    or_est = math.exp(beta)
    return {
        "status": "ok",
        "method": "Logistic (individual-level)",
        "n": int(len(df)),
        "adjusted_for": list(covariates),
        "coef": beta,
        "odds_ratio": or_est,
        "or_ci95": [math.exp(lo), math.exp(hi)],
        "p_value": p_value,
        "effect_measure": "OR",
        "estimate": or_est,
        "ci_lower": math.exp(lo),
        "ci_upper": math.exp(hi),
    }


def fit_poisson_robust(df: Any, outcome: str, exposure: str, covariates: Sequence[str]) -> Dict[str, Any]:
    import statsmodels.api as sm
    y = _numeric_column(df[outcome], outcome).astype(float)
    if (y < 0).any():
        raise AnalysisContractError("poisson outcome must be nonnegative")
    x = _design_matrix(df, exposure, covariates)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fitted = sm.GLM(y, x, family=sm.families.Poisson()).fit(
                disp=0, maxiter=200, cov_type="HC0"
            )
    except Exception:
        raise AnalysisContractError("poisson fit failed") from None
    beta, lo, hi, p_value = _check_fit(fitted, exposure)
    rr = math.exp(beta)
    return {
        "status": "ok",
        "method": "Poisson GLM (robust HC0)",
        "n": int(len(df)),
        "adjusted_for": list(covariates),
        "coef": beta,
        "risk_ratio": rr,
        "rr_ci95": [math.exp(lo), math.exp(hi)],
        "p_value": p_value,
        "effect_measure": "RR",
        "estimate": rr,
        "ci_lower": math.exp(lo),
        "ci_upper": math.exp(hi),
    }


def fit_linear(df: Any, outcome: str, exposure: str, covariates: Sequence[str]) -> Dict[str, Any]:
    import statsmodels.api as sm
    y = _numeric_column(df[outcome], outcome).astype(float)
    uniq = set(y.dropna().unique())
    if uniq <= {0.0, 1.0}:
        raise AnalysisContractError("linear model is not offered for binary outcomes")
    x = _design_matrix(df, exposure, covariates)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fitted = sm.OLS(y, x).fit()
    except Exception:
        raise AnalysisContractError("linear fit failed") from None
    beta, lo, hi, p_value = _check_fit(fitted, exposure)
    return {
        "status": "ok",
        "method": "OLS linear",
        "n": int(len(df)),
        "adjusted_for": list(covariates),
        "coef": beta,
        "mean_difference": beta,
        "md_ci95": [lo, hi],
        "p_value": p_value,
        "effect_measure": "MD",
        "estimate": beta,
        "ci_lower": lo,
        "ci_upper": hi,
    }


def fit_gee_logistic(
    df: Any,
    outcome: str,
    exposure: str,
    covariates: Sequence[str],
    cluster_codes: Sequence[int],
) -> Dict[str, Any]:
    backend = _import_gee_backend()
    if backend is None or not hasattr(backend, "fit_exchangeable_logit_gee"):
        raise AnalysisContractError("gee_backend is not installed")
    y = _numeric_column(df[outcome], outcome).astype(float)
    uniq_y = set(y.dropna().unique())
    if uniq_y - {0.0, 1.0}:
        raise AnalysisContractError("logistic outcome must be binary")
    if not ({0.0, 1.0} <= uniq_y):
        raise AnalysisContractError("outcome has no variation")
    x = _design_matrix(df, exposure, covariates)
    exp_col = _numeric_column(df[exposure], exposure)
    uniq_x = set(exp_col.dropna().unique())
    if not ({0.0, 1.0} <= {float(v) for v in uniq_x}):
        raise AnalysisContractError("empty exposure arm")
    names = list(getattr(x, "columns", []))
    if exposure not in names:
        raise AnalysisContractError("exposure coefficient is missing")
    exposure_index = names.index(exposure)
    try:
        fit = backend.fit_exchangeable_logit_gee(
            y.to_numpy() if hasattr(y, "to_numpy") else y,
            x.to_numpy() if hasattr(x, "to_numpy") else x,
            list(cluster_codes),
            exposure_index=exposure_index,
        )
    except Exception as exc:
        gee_err = getattr(backend, "GEEFitError", None)
        if gee_err is not None and isinstance(exc, gee_err):
            raise AnalysisContractError(str(exc) or "GEE fit failed") from None
        if isinstance(exc, AnalysisContractError):
            raise
        raise AnalysisContractError("GEE fit failed") from None
    if not isinstance(fit, dict) or fit.get("status") != "ok":
        raise AnalysisContractError("GEE fit failed")
    fit = dict(fit)
    fit["adjusted_for"] = list(covariates)
    fit.pop("params", None)
    return fit


def fit_cox_explicit(
    df: Any,
    time_col: str,
    event_col: str,
    exposure: str,
    covariates: Sequence[str],
) -> Dict[str, Any]:
    try:
        from lifelines import CoxPHFitter
    except ImportError as exc:
        raise AnalysisContractError("lifelines is required for Cox PH") from exc
    keep = [time_col, event_col, exposure, *covariates]
    missing = [name for name in keep if name not in df.columns]
    if missing:
        raise AnalysisContractError("required analysis columns are missing")
    frame = df.loc[:, keep].copy()
    frame[time_col] = _numeric_column(frame[time_col], time_col)
    frame[event_col] = _numeric_column(frame[event_col], event_col)
    frame[exposure] = _numeric_column(frame[exposure], exposure)
    for name in covariates:
        frame[name] = _numeric_column(frame[name], name)
    if (frame[time_col] <= 0).any():
        raise AnalysisContractError("non-positive follow-up time")
    cph = CoxPHFitter()
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            cph.fit(frame, duration_col=time_col, event_col=event_col)
    except Exception as exc:
        name = type(exc).__name__.lower()
        if "converg" in name:
            raise AnalysisContractError("Cox PH did not converge") from None
        raise AnalysisContractError("Cox PH fit failed") from None
    for warning in caught:
        text = f"{getattr(warning.category, '__name__', '')} {warning.message}".lower()
        if "converg" in text or "newton-raphson" in text or "did not converge" in text:
            raise AnalysisContractError("Cox PH did not converge")
    summary = cph.summary
    if exposure not in summary.index:
        raise AnalysisContractError("exposure coefficient is missing")
    row = summary.loc[exposure]
    hr = require_finite(row["exp(coef)"], "hazard_ratio")
    lo = require_finite(row["exp(coef) lower 95%"], "hr_ci")
    hi = require_finite(row["exp(coef) upper 95%"], "hr_ci")
    p_value = require_finite(row["p"], "p_value")
    return {
        "status": "ok",
        "method": "CoxPH",
        "n": int(len(frame)),
        "adjusted_for": list(covariates),
        "hazard_ratio": hr,
        "hr_ci95": [lo, hi],
        "p_value": p_value,
        "effect_measure": "HR",
        "estimate": hr,
        "ci_lower": lo,
        "ci_upper": hi,
    }


# ---------------------------------------------------------------------------
# Result envelope
# ---------------------------------------------------------------------------

def _software(engine: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "engine": engine,
        "python": sys.version.split()[0],
    }
    for mod_name, key in (("pandas", "pandas"), ("statsmodels", "statsmodels"), ("lifelines", "lifelines"), ("numpy", "numpy")):
        try:
            mod = __import__(mod_name)
            info[key] = getattr(mod, "__version__", "unknown")
        except ImportError:
            continue
    return info


def _code_sha256(engine: str = "python") -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    paths = [
        os.path.join(here, "analysis_contract.py"),
        os.path.join(here, "analysis_runner.py"),
        os.path.join(here, "binary_values.py"),
        os.path.join(here, "cohort_profile.py"),
        os.path.join(here, "gee_backend.py"),
    ]
    if engine == "python_descriptive":
        paths.append(os.path.join(here, "descriptive.py"))
    if engine == "r":
        backend = _import_r_backend()
        backend_file = getattr(backend, "__file__", None) if backend is not None else None
        if backend_file and os.path.isfile(backend_file):
            paths.append(backend_file)
            r_dir = os.path.join(os.path.dirname(backend_file), "r")
            if os.path.isdir(r_dir):
                for name in sorted(os.listdir(r_dir)):
                    if not name.endswith(".R"):
                        continue
                    full = os.path.join(r_dir, name)
                    if os.path.isfile(full):
                        paths.append(full)
    existing = [path for path in paths if os.path.isfile(path)]
    return sha256_sources(existing) if existing else sha256_text("analysis_contract")


def make_result_cells(fit: Mapping[str, Any], sample_sizes: Mapping[str, Any], measure: str) -> Dict[str, Any]:
    """n_total is original input rows. n_analyzed / n_excluded are explicit."""
    unit = measure
    estimate = require_finite(fit["estimate"], "primary_estimate")
    n_original = int(sample_sizes.get("n_original") or 0)
    if fit.get("ci_available") is False:
        cells: Dict[str, Any] = {
            "primary_estimate": cell(estimate, unit, "primary_estimate"),
            "n_total": {"value": require_finite(n_original, "n_total"), "unit": "rows", "label": "original input rows"},
        }
    else:
        lo = require_finite(fit["ci_lower"], "primary_ci_lower")
        hi = require_finite(fit["ci_upper"], "primary_ci_upper")
        cells = {
            "primary_estimate": cell(estimate, unit, "primary_estimate"),
            "primary_ci_lower": cell(lo, unit, "primary_ci_lower"),
            "primary_ci_upper": cell(hi, unit, "primary_ci_upper"),
            "n_total": {"value": require_finite(n_original, "n_total"), "unit": "rows", "label": "original input rows"},
        }
    n_analyzed = sample_sizes.get("n_analyzed")
    if n_analyzed is not None:
        cells["n_analyzed"] = {
            "value": require_finite(int(n_analyzed), "n_analyzed"),
            "unit": "rows",
            "label": "analyzed rows",
        }
    n_excluded = sample_sizes.get("n_excluded")
    if n_excluded is not None:
        cells["n_excluded"] = {
            "value": require_finite(int(n_excluded), "n_excluded"),
            "unit": "rows",
            "label": "excluded rows",
        }
    return cells


def build_envelope(
    *,
    source: str,
    sap_version: str,
    spec: Mapping[str, Any],
    fit: Mapping[str, Any],
    counts: Mapping[str, Any],
    effects: Mapping[str, Any],
    sample_sizes: Mapping[str, int],
    data_path: Optional[str],
    plan_path: Optional[str],
    watermark: Optional[str] = None,
    result_cells: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    measure = fit.get("effect_measure") or spec["estimand"].get("measure") or _DEFAULT_MEASURE.get(spec["primary_method"], "OR")
    fit_key = _METHOD_FIT_KEY.get(spec["primary_method"], spec["primary_method"])
    n_original = sample_sizes.get("n_original")
    if n_original is None:
        n_original = counts.get("total") or fit.get("n") or 0
    n_analyzed = sample_sizes.get("n_analyzed")
    n_excluded = sample_sizes.get("n_excluded")
    sizes_for_cells = {
        "n_original": n_original,
        "n_analyzed": n_analyzed,
        "n_excluded": n_excluded,
    }
    provenance = {
        "run_id": uuid.uuid4().hex,
        "data_sha256": sha256_file(data_path) if data_path and os.path.isfile(data_path) else None,
        "plan_sha256": sha256_file(plan_path) if plan_path and os.path.isfile(plan_path) else sha256_text(canonical_dumps(dict(spec))),
        "code_sha256": _code_sha256(
            "python_descriptive" if spec.get("primary_method") in DESCRIPTIVE_METHODS
            else spec.get("engine") or "python"
        ),
        "software": _software(spec.get("engine") or "python"),
        "data_source_mode": source,
        "scientific_validation": "not_claimed",
        "irb_approval": "not_claimed",
        "adjustment": spec.get("confounding_strategy") or "none",
        "route": spec.get("route") or spec["primary_method"],
        "independence": spec.get("independence") or "independence_assumed/not_verified",
        "n_original": n_original,
        "n_analyzed": n_analyzed,
        "n_excluded": n_excluded,
    }
    if data_path:
        provenance["data_path"] = os.path.abspath(os.path.normpath(data_path))
    if plan_path:
        provenance["plan_path"] = os.path.abspath(os.path.normpath(plan_path))

    fit_for_envelope = {key: value for key, value in fit.items() if not key.startswith("_")}
    cells = dict(result_cells) if result_cells is not None else make_result_cells(fit, sizes_for_cells, measure)
    if result_cells is not None:
        for key, value, label in (
            ("n_total", n_original, "original input rows"),
            ("n_analyzed", n_analyzed, "analyzed rows"),
            ("n_excluded", n_excluded, "excluded rows"),
        ):
            if value is not None:
                cells.setdefault(key, {
                    "value": require_finite(int(value), key), "unit": "rows", "label": label,
                })

    result: Dict[str, Any] = {
        "source": source,
        "sap_version": sap_version,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "table1": dict(counts),
        "model_summary": dict(effects),
        "model_fits": {fit_key: fit_for_envelope},
        "analysis_spec": {
            "primary_method": spec["primary_method"],
            "confounding_strategy": spec["confounding_strategy"],
            "covariates": list(spec.get("covariates") or []),
            "missing_data": spec.get("missing_data"),
            "estimand": {
                "exposure_var": spec["estimand"]["exposure_var"],
                "outcome_var": spec["estimand"]["outcome_var"],
                "time_var": spec["estimand"].get("time_var"),
                "measure": measure,
                "target": spec["estimand"].get("target"),
            },
            "engine": spec.get("engine") or "python",
            "route": spec.get("route"),
        },
        "execution_status": "complete",
        "provenance": provenance,
        "result_cells": cells,
    }
    if fit.get("not_estimable"):
        result["not_estimable"] = dict(fit["not_estimable"])
    if fit.get("ci_available") is False and fit.get("ci_reason"):
        result["ci_available"] = False
        result["ci_reason"] = fit["ci_reason"]
    if spec.get("cluster_var"):
        result["analysis_spec"]["cluster_var"] = spec["cluster_var"]
    if spec.get("id_var"):
        result["analysis_spec"]["id_var"] = spec["id_var"]
    if spec.get("primary_method") in DESCRIPTIVE_METHODS:
        result["analysis_spec"].update({
            "outcome": spec.get("outcome"),
            "group": spec.get("group"),
            "group_labels": spec.get("group_labels"),
        })
        if spec.get("strata"):
            result["analysis_spec"]["strata"] = list(spec["strata"])
        if spec.get("standard") is not None:
            result["analysis_spec"]["standard"] = spec["standard"]
    if watermark:
        result["watermark"] = watermark
    return attach_results_sha256(jsonable(result))


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def _two_by_two(df: Any, exposure: str, outcome: str) -> Dict[str, int]:
    exposed = df[exposure] == 1
    event = df[outcome] == 1
    return {
        "total": int(len(df)),
        "exposed": int(exposed.sum()),
        "unexposed": int((~exposed).sum()),
        "events_exposed": int((exposed & event).sum()),
        "events_unexposed": int((~exposed & event).sum()),
    }


def _prepare_individual_frame(df: Any, spec: Mapping[str, Any]) -> Tuple[Any, List[str]]:
    exposure = spec["estimand"]["exposure_var"]
    outcome = spec["estimand"]["outcome_var"]
    method = spec["primary_method"]
    time_col = spec["estimand"].get("time_var") or "time"
    covariates = list(spec.get("covariates") or [])
    df = df.copy()
    binary_cols = [exposure]
    if method in ("logistic", "cox_ph", "gee_logistic"):
        binary_cols.append(outcome)
    for column in binary_cols:
        if column not in df.columns:
            raise AnalysisContractError("required analysis columns are missing")
        df[column] = parse_binary_column(df[column].tolist(), column)
    analysis_cols = [exposure, outcome, *covariates]
    if method == "cox_ph":
        if time_col not in df.columns:
            raise AnalysisContractError("required analysis columns are missing")
        analysis_cols.append(time_col)
    for name in covariates:
        if name not in df.columns:
            raise AnalysisContractError("required analysis columns are missing")
        df[name] = _numeric_column(df[name], name)
    if method in ("poisson_robust", "linear") and outcome in df.columns:
        df[outcome] = _numeric_column(df[outcome], outcome)
    return df, analysis_cols


def execute_python(
    *,
    spec: Dict[str, Any],
    individual_df: Any,
    counts: Mapping[str, Any],
    effects_fn,
    aggregate_fn,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, int]]:
    method = spec["primary_method"]
    covariates = list(spec.get("covariates") or [])
    if method in DESCRIPTIVE_METHODS:
        if individual_df is None:
            raise AnalysisContractError("descriptive estimators require individual-level CSV data")
        try:
            import descriptive as descriptive_engine
        except ImportError as exc:
            raise AnalysisContractError("descriptive estimators are unavailable") from exc
        outcome = descriptive_engine.estimate(
            individual_df,
            method=method,
            outcome=spec["outcome"],
            group=spec["group"],
            group_labels=spec.get("group_labels"),
            strata=spec.get("strata") or [],
            standard=spec.get("standard"),
            missing_data=spec.get("missing_data") or "error",
        )
        spec["route"] = method
        return outcome["fit"], outcome["counts"], outcome["sample_sizes"]
    if method == "gee_logistic":
        if individual_df is None:
            raise AnalysisContractError("gee_logistic requires individual-level records")
        spec["independence"] = "clustered_exchangeable_gee"
    elif individual_df is not None:
        check_iid_identifiers(individual_df, spec)
    elif spec.get("id_var"):
        raise AnalysisContractError("id_var requires individual-level records")
    else:
        spec["independence"] = spec.get("independence") or "independence_assumed/not_verified"
    count_only = individual_df is None or method == "aggregate"
    if count_only:
        if covariates or spec["confounding_strategy"] not in ("none", None):
            raise AnalysisContractError("count-only analysis cannot include covariates")
        if method not in ("aggregate", "logistic"):
            raise AnalysisContractError("count-only analysis supports unadjusted OR/RR only")
        clean = validate_aggregate_counts(counts)
        fit = aggregate_fn(clean)
        if fit.get("status") != "aggregate_only":
            raise AnalysisContractError("aggregate effect is unavailable")
        if fit.get("ci_available") is not True or fit.get("or_ci95") is None:
            raise AnalysisContractError("aggregate effect is unavailable")
        or_est = require_finite(fit.get("odds_ratio"), "odds_ratio")
        rr_est = require_finite(fit.get("risk_ratio"), "risk_ratio")
        measure = (spec["estimand"].get("measure") or "OR").upper()
        if measure == "RR":
            lo, hi = fit["rr_ci95"]
            estimate, effect_measure = rr_est, "RR"
        elif measure == "OR":
            lo, hi = fit["or_ci95"]
            estimate, effect_measure = or_est, "OR"
        else:
            raise AnalysisContractError("count-only analysis supports unadjusted OR/RR only")
        fit = dict(fit)
        fit.update({
            "estimate": estimate,
            "ci_lower": require_finite(lo, "ci"),
            "ci_upper": require_finite(hi, "ci"),
            "effect_measure": effect_measure,
            "adjusted_for": [],
            "n": clean["total"],
        })
        spec["route"] = spec.get("route") or "count_only_unadjusted"
        spec["confounding_strategy"] = "none"
        sizes = {"n_original": clean["total"], "n_analyzed": clean["total"], "n_excluded": 0}
        return fit, clean, sizes

    df, analysis_cols = _prepare_individual_frame(individual_df, spec)
    if method == "gee_logistic":
        cluster_var = spec.get("cluster_var")
        columns = getattr(df, "columns", [])
        if cluster_var not in columns:
            raise AnalysisContractError("cluster_var is missing from the extract")
        if cluster_var in analysis_cols:
            raise AnalysisContractError("cluster_var cannot be an analysis column")
        identities = cluster_identities(df[cluster_var].tolist())
        df = df.copy()
        df["__rf_gee_cluster__"] = identities
        _check_gee_id_var(df, spec, analysis_cols)
    df, sizes = apply_missing_policy(df, analysis_cols, spec["missing_data"])
    cluster_codes: Optional[List[int]] = None
    gee_n_ids: Optional[int] = None
    if method == "gee_logistic":
        cluster_codes = _cluster_codes(df["__rf_gee_cluster__"].tolist())
        df = df.drop(columns=["__rf_gee_cluster__"])
        gee_n_ids = _analytic_id_count(df, spec)
    exposure = spec["estimand"]["exposure_var"]
    outcome = spec["estimand"]["outcome_var"]
    if method == "linear":
        counts = {
            "total": int(len(df)),
            "exposed": int((df[exposure] == 1).sum()) if exposure in df.columns else 0,
            "unexposed": int((df[exposure] == 0).sum()) if exposure in df.columns else 0,
            "outcome_type": "continuous",
            "binary_outcome_summaries": "omitted",
        }
    else:
        try:
            counts = _two_by_two(df, exposure, outcome)
        except Exception:
            counts = dict(counts)
        profile_dataframe = _import_profile_dataframe()
        if profile_dataframe is not None:
            try:
                profile = profile_dataframe(df, plan=spec)
                if isinstance(profile, dict) and profile:
                    counts = {**dict(counts), **{k: v for k, v in profile.items() if k not in ("rows", "records", "ids")}}
            except Exception:
                pass
    if method == "logistic":
        fit = fit_logistic(df, outcome, exposure, covariates)
    elif method == "gee_logistic":
        fit = fit_gee_logistic(df, outcome, exposure, covariates, cluster_codes or [])
        if spec.get("id_var"):
            diag = dict(fit.get("diagnostics") or {})
            diag["id_var"] = spec["id_var"]
            if gee_n_ids is not None:
                diag["n_ids"] = gee_n_ids
            fit["diagnostics"] = diag
    elif method == "poisson_robust":
        fit = fit_poisson_robust(df, outcome, exposure, covariates)
    elif method == "linear":
        fit = fit_linear(df, outcome, exposure, covariates)
    elif method == "cox_ph":
        fit = fit_cox_explicit(df, spec["estimand"]["time_var"], outcome, exposure, covariates)
    else:
        raise AnalysisContractError("unsupported primary_method for the Python engine")
    requested = (spec["estimand"].get("measure") or fit["effect_measure"]).upper()
    if requested != fit["effect_measure"] and not (method == "logistic" and requested == "OR"):
        if method == "logistic" and requested in {"RR", "RD"}:
            raise AnalysisContractError("logistic Python path reports a conditional OR, not RR/RD")
        if method == "gee_logistic" and requested in {"RR", "RD"}:
            raise AnalysisContractError("gee_logistic reports a population-averaged OR, not RR/RD")
        if requested != fit["effect_measure"]:
            raise AnalysisContractError("estimand measure does not match the fitted model")
    return fit, dict(counts), sizes


def _optional_int(*values: Any) -> Optional[int]:
    for value in values:
        if value is None or isinstance(value, bool):
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _r_sample_sizes(fit: Mapping[str, Any]) -> Dict[str, Optional[int]]:
    """Use B diagnostics. Do not invent n_original = n_analyzed when exclusions are unknown."""
    diag = fit.get("diagnostics") if isinstance(fit.get("diagnostics"), dict) else {}
    n_analyzed = _optional_int(diag.get("n_analyzed"), fit.get("n"))
    n_original = _optional_int(diag.get("n_original"))
    n_excluded = _optional_int(diag.get("n_excluded_missing"), diag.get("n_excluded"))
    if n_original is None and n_excluded is not None and n_analyzed is not None:
        n_original = n_analyzed + n_excluded
    return {
        "n_original": n_original,
        "n_analyzed": n_analyzed,
        "n_excluded": n_excluded,
    }


def execute_r(spec: Mapping[str, Any], plan: Mapping[str, Any], data_path: str, output_dir: str) -> Dict[str, Any]:
    backend = _import_r_backend()
    if backend is None or not hasattr(backend, "run_r_analysis"):
        raise AnalysisContractError("R engine requested but r_backend is not installed")
    raw = backend.run_r_analysis(dict(plan), data_path, output_dir)
    if not isinstance(raw, dict):
        raise AnalysisContractError("R backend returned an invalid payload")
    primary = raw.get("primary") if isinstance(raw.get("primary"), dict) else raw
    status = primary.get("status")
    if status != "ok":
        raise AnalysisContractError("R analysis did not complete")
    estimate = require_finite(primary.get("estimate"), "estimate")
    lo = require_finite(primary.get("ci_lower"), "ci")
    hi = require_finite(primary.get("ci_upper"), "ci")
    measure = str(primary.get("effect_measure") or spec["estimand"].get("measure") or "OR")
    n = int(primary.get("n") or 0)
    fit = {
        "status": "ok",
        "method": f"R:{spec.get('primary_method')}",
        "n": n,
        "adjusted_for": list(spec.get("covariates") or []),
        "estimate": estimate,
        "ci_lower": lo,
        "ci_upper": hi,
        "effect_measure": measure,
        "events": primary.get("events"),
        "diagnostics": raw.get("diagnostics") or primary.get("diagnostics") or {},
        "p_value": primary.get("p_value"),
    }
    if measure == "OR":
        fit["odds_ratio"] = estimate
        fit["or_ci95"] = [lo, hi]
    elif measure == "HR":
        fit["hazard_ratio"] = estimate
        fit["hr_ci95"] = [lo, hi]
    elif measure == "RR":
        fit["risk_ratio"] = estimate
        fit["rr_ci95"] = [lo, hi]
    elif measure == "RD":
        fit["risk_difference"] = estimate
        fit["rd_ci95"] = [lo, hi]
    extra_cells = raw.get("result_cells") if isinstance(raw.get("result_cells"), dict) else None
    extra_software = raw.get("software") if isinstance(raw.get("software"), dict) else None
    extra_diag = raw.get("diagnostics") if isinstance(raw.get("diagnostics"), dict) else None
    if extra_diag:
        merged = dict(fit["diagnostics"] or {})
        merged.update(extra_diag)
        fit["diagnostics"] = merged
    fit["_r_result_cells"] = extra_cells
    fit["_r_software"] = extra_software
    return fit


def emit_script_via_backend_or_none(plan: Mapping[str, Any]) -> Optional[str]:
    backend = _import_r_backend()
    if backend is None or not hasattr(backend, "emit_r_script"):
        return None
    try:
        script = backend.emit_r_script(dict(plan))
    except AnalysisContractError:
        raise
    except Exception as exc:
        code = getattr(exc, "code", None)
        if code or type(exc).__name__ == "UnsupportedRAnalysis":
            raise AnalysisContractError("unsupported analysis combination") from None
        raise AnalysisContractError("R script emitter failed") from None
    if not isinstance(script, str) or not script.strip():
        raise AnalysisContractError("R script emitter returned an empty script")
    return script


def execute_analysis(
    *,
    source: str,
    sap_version: str,
    spec: Dict[str, Any],
    plan: Optional[Mapping[str, Any]],
    individual_df: Any,
    counts: Mapping[str, Any],
    data_path: str,
    plan_path: Optional[str],
    output_dir: str,
    effects_fn,
    aggregate_fn,
    watermark: Optional[str] = None,
) -> Dict[str, Any]:
    if source == "real" and plan_enables_test_mode(plan, spec):
        raise AnalysisContractError("test_mode is not allowed for real analysis")
    engine = spec.get("engine") or "python"
    if engine == "r":
        if not plan:
            raise AnalysisContractError("R engine requires an analysis plan")
        fit = execute_r(spec, plan, data_path, output_dir)
        sizes = _r_sample_sizes(fit)
        clean_counts = dict(counts)
        try:
            import analysis_runner as ar
            effects = ar.compute_effects(clean_counts) if clean_counts else {}
        except Exception:
            effects = {}
        if fit.get("_r_software"):
            pass
        envelope = build_envelope(
            source=source,
            sap_version=sap_version,
            spec=spec,
            fit=fit,
            counts=clean_counts,
            effects=effects,
            sample_sizes=sizes,
            data_path=data_path,
            plan_path=plan_path,
            watermark=watermark,
        )
        if fit.get("_r_result_cells"):
            extra = dict(fit["_r_result_cells"])
            canonical = envelope["result_cells"]
            merged = {**canonical, **extra}
            for key in ("n_total", "n_analyzed", "n_excluded"):
                if key in canonical:
                    merged[key] = canonical[key]
            envelope["result_cells"] = merged
        if fit.get("_r_software"):
            envelope["provenance"]["software"] = {
                **envelope["provenance"]["software"],
                **fit["_r_software"],
            }
        fit.pop("_r_result_cells", None)
        fit.pop("_r_software", None)
        return attach_results_sha256(envelope)

    fit, clean_counts, sizes = execute_python(
        spec=spec,
        individual_df=individual_df,
        counts=counts,
        effects_fn=effects_fn,
        aggregate_fn=aggregate_fn,
    )
    custom_result_cells = fit.get("_result_cells")
    if spec.get("primary_method") in DESCRIPTIVE_METHODS:
        effects = {
            "descriptive_method": spec["primary_method"],
            "outcome": spec.get("outcome"),
            "group": spec.get("group"),
        }
    elif spec.get("primary_method") == "linear":
        effects = {"outcome_type": "continuous", "binary_event_effects": "omitted"}
    else:
        effects = effects_fn(clean_counts)
    return build_envelope(
        source=source,
        sap_version=sap_version,
        spec=spec,
        fit=fit,
        counts=clean_counts,
        effects=effects,
        sample_sizes=sizes,
        data_path=data_path,
        plan_path=plan_path,
        watermark=watermark,
        result_cells=custom_result_cells,
    )
