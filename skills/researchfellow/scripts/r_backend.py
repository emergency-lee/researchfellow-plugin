#!/usr/bin/env python3
"""Standalone validated_core R backend for binary-outcome analyses.

Public API (shared contract):
  emit_r_script(plan) -> str
  run_r_analysis(plan, data_path, output_dir) -> dict

Python validates options. R reads JSON config files (jsonlite) and writes JSON.
Plan strings are never executed as R source. Caller enforces real-data gates.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

ENGINE_DIR = Path(__file__).resolve().parent / "r"
ENGINE_PATH = ENGINE_DIR / "rf_binary_analysis.R"
LOCAL_R_LIB = ENGINE_DIR / "library"
DEFAULT_RSCRIPT = "/opt/homebrew/bin/Rscript"
IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
DEFAULT_TIMEOUT_SEC = 180
DEFAULT_BOOTSTRAP_REPS = 2000
MIN_TEST_BOOTSTRAP_REPS = 40
DEFAULT_BOOTSTRAP_SEED = 20260911
USER_R_LIB = Path.home() / ".researchfellow" / "r-library"
ENGINE_RELEASE = "validated_core"

STRATEGY_ALIASES = {
    "g_computation": "gcomp",
    "g-computation": "gcomp",
    "standardization": "gcomp",
    "gcomputation": "gcomp",
    "overlap_weights": "overlap",
    "overlap_weighting": "overlap",
    "aipw": "doubly_robust",
    "doubly-robust": "doubly_robust",
}

MISSING_ALIASES = {
    None: "error",
    "": "error",
    "none": "error",
    "error": "error",
    "complete_case": "complete_case",
    "complete-case": "complete_case",
    "completecases": "complete_case",
    "mice": "mice",
}

VARIANCE_ALIASES = {
    None: None,
    "": None,
    "wald": "glm_wald",
    "glm_wald": "glm_wald",
    "model": "glm_wald",
    "sandwich": "sandwich_hc0",
    "sandwich_hc0": "sandwich_hc0",
    "hc0": "sandwich_hc0",
    "bootstrap": "bootstrap_iid_refit_nuisance",
    "bootstrap_iid": "bootstrap_iid_refit_nuisance",
    "bootstrap_iid_refit_nuisance": "bootstrap_iid_refit_nuisance",
    "firth_profile_likelihood": "firth_profile_likelihood",
    "rubin_barnard_rubin": "rubin_barnard_rubin",
}

FIRTH_METHOD = "firth_logistic"
FIRTH_VARIANCE = "firth_profile_likelihood"
FIRTH_STRATEGIES = {"none", "multivariable"}
MICE_MISSING = "mice"
MICE_VARIANCE = "rubin_barnard_rubin"
MICE_METHOD = "logistic"
MICE_STRATEGY = "multivariable"
DEFAULT_IMPUTATION_METHOD = "pmm"
DEFAULT_IMPUTATION_M = 20
DEFAULT_IMPUTATION_MAXIT = 10
DEFAULT_IMPUTATION_SEED = 20260912
IMPUTATION_M_MIN = 2
IMPUTATION_M_MAX = 100
IMPUTATION_MAXIT_MIN = 1
IMPUTATION_MAXIT_MAX = 100

UNSAFE_PLAN_KEYS = {
    "formula",
    "r_code",
    "model_code",
    "custom_r",
    "source",
    "eval",
    "script",
    "r_source",
    "code",
}

ALLOWED_TOP_KEYS = {
    "primary_method",
    "confounding_strategy",
    "covariates",
    "categorical_covariates",
    "missing_data",
    "estimand",
    "sensitivity",
    "uncertainty",
    "weighting",
    "design",
    "competing_risks",
    "engine",
    "test_mode",
    "cluster_var",
    "id_var",
    "strata_var",
    "variance",
    "options",
    "title",
    "notes",
    "sap_version",
    "generated_at",
    "population",
    "label",
    "version",
    "name",
    "description",
    "author",
    "design_notes",
    "imputation",
}

ALLOWED_ESTIMAND_KEYS = {
    "exposure_var",
    "outcome_var",
    "time_var",
    "measure",
    "target",
    "population",
    "comparator",
    "strata_var",
    "contrast",
}

ALLOWED_UNCERTAINTY_KEYS = {"method", "reps", "seed", "test_mode", "variance"}
ALLOWED_WEIGHTING_KEYS = {"stabilized", "truncation", "estimand", "target"}
ALLOWED_IMPUTATION_KEYS = {"method", "m", "maxit", "seed"}

# Exact validated_core combinations. missingness error == refuse NA; complete_case drops NA with N reported.
SUPPORTED_MATRIX: Tuple[Dict[str, str], ...] = (
    {"primary_method": "logistic", "confounding_strategy": "none", "missing_data": "error", "measure": "OR", "target": "conditional", "uncertainty": "glm_wald"},
    {"primary_method": "logistic", "confounding_strategy": "none", "missing_data": "complete_case", "measure": "OR", "target": "conditional", "uncertainty": "glm_wald"},
    {"primary_method": "logistic", "confounding_strategy": "none", "missing_data": "error", "measure": "OR", "target": "conditional", "uncertainty": "sandwich_hc0"},
    {"primary_method": "logistic", "confounding_strategy": "multivariable", "missing_data": "error", "measure": "OR", "target": "conditional", "uncertainty": "glm_wald"},
    {"primary_method": "logistic", "confounding_strategy": "multivariable", "missing_data": "complete_case", "measure": "OR", "target": "conditional", "uncertainty": "glm_wald"},
    {"primary_method": "logistic", "confounding_strategy": "multivariable", "missing_data": "error", "measure": "OR", "target": "conditional", "uncertainty": "sandwich_hc0"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "error", "measure": "RD", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "error", "measure": "RR", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "complete_case", "measure": "RD", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "complete_case", "measure": "RR", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "error", "measure": "RD", "target": "ATT", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "error", "measure": "RR", "target": "ATT", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "complete_case", "measure": "RD", "target": "ATT", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "complete_case", "measure": "RR", "target": "ATT", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "error", "measure": "RD", "target": "ATC", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "error", "measure": "RR", "target": "ATC", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "complete_case", "measure": "RD", "target": "ATC", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "gcomp", "missing_data": "complete_case", "measure": "RR", "target": "ATC", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "iptw", "missing_data": "error", "measure": "RD", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "iptw", "missing_data": "error", "measure": "RR", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "iptw", "missing_data": "complete_case", "measure": "RD", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "iptw", "missing_data": "complete_case", "measure": "RR", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "overlap", "missing_data": "error", "measure": "RD", "target": "overlap", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "overlap", "missing_data": "error", "measure": "RR", "target": "overlap", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "overlap", "missing_data": "complete_case", "measure": "RD", "target": "overlap", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "overlap", "missing_data": "complete_case", "measure": "RR", "target": "overlap", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "doubly_robust", "missing_data": "error", "measure": "RD", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "doubly_robust", "missing_data": "error", "measure": "RR", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "doubly_robust", "missing_data": "complete_case", "measure": "RD", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "logistic", "confounding_strategy": "doubly_robust", "missing_data": "complete_case", "measure": "RR", "target": "ATE", "uncertainty": "bootstrap_iid_refit_nuisance"},
    {"primary_method": "firth_logistic", "confounding_strategy": "none", "missing_data": "error", "measure": "OR", "target": "conditional", "uncertainty": "firth_profile_likelihood"},
    {"primary_method": "firth_logistic", "confounding_strategy": "none", "missing_data": "complete_case", "measure": "OR", "target": "conditional", "uncertainty": "firth_profile_likelihood"},
    {"primary_method": "firth_logistic", "confounding_strategy": "multivariable", "missing_data": "error", "measure": "OR", "target": "conditional", "uncertainty": "firth_profile_likelihood"},
    {"primary_method": "firth_logistic", "confounding_strategy": "multivariable", "missing_data": "complete_case", "measure": "OR", "target": "conditional", "uncertainty": "firth_profile_likelihood"},
    {"primary_method": "logistic", "confounding_strategy": "multivariable", "missing_data": "mice", "measure": "OR", "target": "conditional", "uncertainty": "rubin_barnard_rubin"},
)

_MATRIX_KEYS = {
    (row["primary_method"], row["confounding_strategy"], row["missing_data"], row["measure"], row["target"], row["uncertainty"])
    for row in SUPPORTED_MATRIX
}


class UnsupportedRAnalysis(ValueError):
    """Plan is outside validated_core. Message is a reason code, never raw data."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def supported_matrix() -> Tuple[Dict[str, str], ...]:
    return SUPPORTED_MATRIX


def _result(
    status: str,
    reason: str,
    *,
    estimate: Any = None,
    ci_lower: Any = None,
    ci_upper: Any = None,
    effect_measure: Any = None,
    n: Any = None,
    events: Any = None,
    result_cells: Optional[Dict[str, Any]] = None,
    software: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
    extra_primary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    primary = {
        "status": status,
        "estimate": estimate,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "effect_measure": effect_measure,
        "n": n,
        "events": events,
        "diagnostics": {"reason": reason, **(extra_primary or {})},
    }
    return {
        "primary": primary,
        "result_cells": result_cells or {},
        "software": software or {"engine": "rf_binary_analysis", "release": ENGINE_RELEASE},
        "diagnostics": diagnostics or {"reason": reason, "release": ENGINE_RELEASE},
    }


def _unsupported(code: str) -> Dict[str, Any]:
    return _result("unsupported", code)


def _failed(code: str, **kwargs: Any) -> Dict[str, Any]:
    return _result("failed", code, **kwargs)


def _is_ident(name: str) -> bool:
    return bool(IDENT_RE.fullmatch(name))


def _unknown_keys(obj: Mapping[str, Any], allowed: set) -> List[str]:
    return sorted(k for k in obj.keys() if k not in allowed)


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise UnsupportedRAnalysis("invalid_boolean")


def _as_int(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise UnsupportedRAnalysis("invalid_integer")
    return int(value)


def _canonical_strategy(raw: Any) -> str:
    if raw is None or raw == "":
        return "multivariable"
    if not isinstance(raw, str):
        raise UnsupportedRAnalysis("invalid_confounding_strategy")
    key = raw.strip()
    return STRATEGY_ALIASES.get(key, key)


def _canonical_missing(raw: Any) -> str:
    if isinstance(raw, str):
        raw = raw.strip()
    if raw in MISSING_ALIASES:
        return MISSING_ALIASES[raw]
    raise UnsupportedRAnalysis("unsupported_missing_data")


def _canonical_variance(raw: Any) -> Optional[str]:
    if isinstance(raw, str):
        raw = raw.strip()
    if raw in VARIANCE_ALIASES:
        return VARIANCE_ALIASES[raw]
    raise UnsupportedRAnalysis("unsupported_variance")


def _parse_imputation_object(raw: Any) -> Optional[Dict[str, Any]]:
    if raw in (None, {}, []):
        return None
    if not isinstance(raw, Mapping):
        raise UnsupportedRAnalysis("invalid_imputation")
    if _unknown_keys(raw, ALLOWED_IMPUTATION_KEYS):
        raise UnsupportedRAnalysis("unknown_imputation_key")
    return dict(raw)


def _imputation_config(raw: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    src = raw or {}
    method = src.get("method", DEFAULT_IMPUTATION_METHOD)
    if method in (None, ""):
        method = DEFAULT_IMPUTATION_METHOD
    if not isinstance(method, str) or method.strip() != DEFAULT_IMPUTATION_METHOD:
        raise UnsupportedRAnalysis("unsupported_imputation_method")
    m = _as_int(src.get("m"), DEFAULT_IMPUTATION_M)
    if m < IMPUTATION_M_MIN or m > IMPUTATION_M_MAX:
        raise UnsupportedRAnalysis("invalid_m")
    maxit = _as_int(src.get("maxit"), DEFAULT_IMPUTATION_MAXIT)
    if maxit < IMPUTATION_MAXIT_MIN or maxit > IMPUTATION_MAXIT_MAX:
        raise UnsupportedRAnalysis("invalid_maxit")
    seed = _as_int(src.get("seed"), DEFAULT_IMPUTATION_SEED)
    if seed < 0:
        raise UnsupportedRAnalysis("invalid_seed")
    return {
        "method": DEFAULT_IMPUTATION_METHOD,
        "m": m,
        "maxit": maxit,
        "seed": seed,
    }


def validate_plan(plan: Mapping[str, Any]) -> Dict[str, Any]:
    """Return sanitized config for R, or raise UnsupportedRAnalysis(code)."""
    if not isinstance(plan, Mapping):
        raise UnsupportedRAnalysis("invalid_plan")

    for key in plan.keys():
        if key in UNSAFE_PLAN_KEYS:
            raise UnsupportedRAnalysis("unsafe_plan_field")
    unknown = _unknown_keys(plan, ALLOWED_TOP_KEYS)
    if unknown:
        raise UnsupportedRAnalysis("unknown_plan_key")

    method = plan.get("primary_method", "logistic")
    if method not in {"logistic", FIRTH_METHOD}:
        raise UnsupportedRAnalysis("unsupported_primary_method")

    strategy = _canonical_strategy(plan.get("confounding_strategy"))
    if strategy in {"ps_match", "matching", "match", "nearest"}:
        raise UnsupportedRAnalysis("unsupported_matching")
    if method == FIRTH_METHOD:
        if strategy not in FIRTH_STRATEGIES:
            raise UnsupportedRAnalysis("unsupported_confounding_strategy")
    elif strategy not in {"none", "multivariable", "gcomp", "iptw", "overlap", "doubly_robust"}:
        raise UnsupportedRAnalysis("unsupported_confounding_strategy")

    covariates = plan.get("covariates", [])
    if covariates is None:
        covariates = []
    if not isinstance(covariates, list) or not all(isinstance(c, str) for c in covariates):
        raise UnsupportedRAnalysis("invalid_covariates")
    if any(not _is_ident(c) for c in covariates):
        raise UnsupportedRAnalysis("invalid_identifier")
    if len(set(covariates)) != len(covariates):
        raise UnsupportedRAnalysis("duplicate_covariates")

    categorical_present = "categorical_covariates" in plan
    categorical_covariates = plan.get("categorical_covariates", [])
    if categorical_covariates is None:
        categorical_covariates = []
    if not isinstance(categorical_covariates, list) or not all(
        isinstance(c, str) for c in categorical_covariates
    ):
        raise UnsupportedRAnalysis("invalid_categorical_covariates")
    if any(not _is_ident(c) for c in categorical_covariates):
        raise UnsupportedRAnalysis("invalid_identifier")
    if len(set(categorical_covariates)) != len(categorical_covariates):
        raise UnsupportedRAnalysis("duplicate_categorical_covariates")
    if not set(categorical_covariates).issubset(covariates):
        raise UnsupportedRAnalysis("categorical_covariates_not_in_covariates")
    if categorical_present and strategy != "gcomp":
        raise UnsupportedRAnalysis("categorical_covariates_only_for_gcomp")

    if strategy == "ps_match" or strategy == "matching":
        raise UnsupportedRAnalysis("unsupported_matching")

    raw_missing = plan.get("missing_data")
    raw_missing_l = raw_missing.strip().lower() if isinstance(raw_missing, str) else raw_missing
    if raw_missing_l in {"mi", "multiple_imputation", "multiple-imputation"}:
        raise UnsupportedRAnalysis("unsupported_mice")
    missing_data = _canonical_missing(raw_missing)
    if missing_data not in {"error", "complete_case", MICE_MISSING}:
        raise UnsupportedRAnalysis("unsupported_missing_data")

    imputation_raw = _parse_imputation_object(plan.get("imputation"))
    if missing_data == MICE_MISSING:
        if method != MICE_METHOD or strategy != MICE_STRATEGY:
            raise UnsupportedRAnalysis("unsupported_mice")
        if not covariates:
            raise UnsupportedRAnalysis("mice_requires_covariates")
    elif imputation_raw is not None:
        raise UnsupportedRAnalysis("imputation_requires_mice")
    imputation_cfg = _imputation_config(imputation_raw) if missing_data == MICE_MISSING else None

    sensitivity = plan.get("sensitivity", [])
    if sensitivity is None:
        sensitivity = []
    if sensitivity not in ([],):
        if isinstance(sensitivity, list) and len(sensitivity) == 0:
            pass
        else:
            raise UnsupportedRAnalysis("unsupported_sensitivity")

    if plan.get("cluster_var"):
        raise UnsupportedRAnalysis("clusters_unsupported")
    if plan.get("strata_var"):
        raise UnsupportedRAnalysis("unsupported_strata")

    competing = plan.get("competing_risks")
    if isinstance(competing, Mapping) and competing.get("present") is True:
        raise UnsupportedRAnalysis("unsupported_competing_risks")

    engine = plan.get("engine")
    if engine not in (None, "", "r", "R", "rf_binary_analysis"):
        raise UnsupportedRAnalysis("unsupported_engine")

    options = plan.get("options")
    if options not in (None, {}, []):
        raise UnsupportedRAnalysis("unsupported_options")

    design = plan.get("design")
    if design not in (None, "", "cohort"):
        if design in {"case_control", "case-control"}:
            # RD/RR from case-control sampling is not identified here.
            pass
        else:
            raise UnsupportedRAnalysis("unsupported_design")

    estimand = plan.get("estimand") or {}
    if not isinstance(estimand, Mapping):
        raise UnsupportedRAnalysis("invalid_estimand")
    if "time_var" in estimand:
        raise UnsupportedRAnalysis("unsupported_time_horizon")
    unk_est = _unknown_keys(estimand, ALLOWED_ESTIMAND_KEYS)
    if unk_est:
        raise UnsupportedRAnalysis("unknown_estimand_key")
    if estimand.get("strata_var"):
        raise UnsupportedRAnalysis("unsupported_strata")

    exposure = estimand.get("exposure_var", "exposed")
    outcome = estimand.get("outcome_var", "event")
    if not isinstance(exposure, str) or not isinstance(outcome, str):
        raise UnsupportedRAnalysis("invalid_identifier")
    if not _is_ident(exposure) or not _is_ident(outcome):
        raise UnsupportedRAnalysis("invalid_identifier")
    if exposure in covariates or outcome in covariates or exposure == outcome:
        raise UnsupportedRAnalysis("overlapping_roles")

    measure = estimand.get("measure")
    if strategy in {"none", "multivariable"}:
        if measure in (None, "", "OR"):
            measure = "OR"
        else:
            raise UnsupportedRAnalysis("or_only_for_conditional_logistic")
        requested_target = estimand.get("target")
        if requested_target in (None, "", "conditional"):
            target = "conditional"
        else:
            raise UnsupportedRAnalysis("conditional_or_rejects_marginal_target")
    else:
        if measure not in {"RD", "RR"}:
            raise UnsupportedRAnalysis("risk_target_requires_rd_or_rr")
        requested_target = estimand.get("target")
        if strategy == "overlap":
            if requested_target in (None, "", "overlap", "overlap_population"):
                target = "overlap"
            elif requested_target == "ATE":
                raise UnsupportedRAnalysis("overlap_is_not_ate")
            else:
                raise UnsupportedRAnalysis("unsupported_target")
        elif strategy == "gcomp":
            if requested_target in (None, "", "ATE"):
                target = "ATE"
            elif requested_target in {"ATT", "ATC"}:
                target = requested_target
            else:
                raise UnsupportedRAnalysis("unsupported_target")
        else:
            if requested_target in (None, "", "ATE"):
                target = "ATE"
            else:
                raise UnsupportedRAnalysis("unsupported_target")

    if design in {"case_control", "case-control"} and measure in {"RD", "RR"}:
        raise UnsupportedRAnalysis("case_control_risk_unsupported")

    weighting = plan.get("weighting") or {}
    if weighting in ([],):
        weighting = {}
    if not isinstance(weighting, Mapping):
        raise UnsupportedRAnalysis("invalid_weighting")
    if _unknown_keys(weighting, ALLOWED_WEIGHTING_KEYS):
        raise UnsupportedRAnalysis("unknown_weighting_key")
    truncation = weighting.get("truncation")
    if truncation not in (None, False, "", "none", {}, []):
        raise UnsupportedRAnalysis("ps_truncation_not_in_validated_core")
    weighted_strategies = {"iptw", "overlap", "doubly_robust"}
    if weighting:
        if strategy not in weighted_strategies:
            raise UnsupportedRAnalysis("weighting_irrelevant")
        w_target = weighting.get("estimand") or weighting.get("target")
        if w_target not in (None, ""):
            if strategy == "overlap" and w_target not in {"overlap", "overlap_population"}:
                raise UnsupportedRAnalysis("weighting_target_conflict")
            if strategy in {"iptw", "doubly_robust"} and w_target not in {"ATE", "ate"}:
                raise UnsupportedRAnalysis("weighting_target_conflict")
        if "stabilized" in weighting and weighting.get("stabilized") is not None and strategy != "iptw":
            raise UnsupportedRAnalysis("stabilized_weights_irrelevant")
    stabilized = True
    if strategy == "iptw" and weighting and "stabilized" in weighting:
        stabilized = _as_bool(weighting.get("stabilized"), True)

    uncertainty = plan.get("uncertainty") or {}
    if uncertainty in ([],):
        uncertainty = {}
    if not isinstance(uncertainty, Mapping):
        raise UnsupportedRAnalysis("invalid_uncertainty")
    if _unknown_keys(uncertainty, ALLOWED_UNCERTAINTY_KEYS):
        raise UnsupportedRAnalysis("unknown_uncertainty_key")

    test_mode = _as_bool(plan.get("test_mode"), False) or _as_bool(uncertainty.get("test_mode"), False)
    var_from_plan = _canonical_variance(plan.get("variance"))
    var_from_unc = _canonical_variance(uncertainty.get("variance") or uncertainty.get("method"))
    if var_from_plan is not None and var_from_unc is not None and var_from_plan != var_from_unc:
        raise UnsupportedRAnalysis("unsupported_variance")
    variance = var_from_unc or var_from_plan
    if method == FIRTH_METHOD:
        if "reps" in uncertainty and uncertainty.get("reps") not in (None,):
            raise UnsupportedRAnalysis("unsupported_variance")
        if "seed" in uncertainty and uncertainty.get("seed") not in (None,):
            raise UnsupportedRAnalysis("unsupported_variance")
        if test_mode:
            raise UnsupportedRAnalysis("unsupported_variance")
        if variance is None:
            variance = FIRTH_VARIANCE
        if variance != FIRTH_VARIANCE:
            raise UnsupportedRAnalysis("unsupported_variance")
        bootstrap_reps = 0
        bootstrap_seed = DEFAULT_BOOTSTRAP_SEED
    elif missing_data == MICE_MISSING:
        if "reps" in uncertainty and uncertainty.get("reps") not in (None,):
            raise UnsupportedRAnalysis("unsupported_variance")
        if "seed" in uncertainty and uncertainty.get("seed") not in (None,):
            raise UnsupportedRAnalysis("unsupported_variance")
        if test_mode:
            raise UnsupportedRAnalysis("unsupported_variance")
        if variance is None:
            variance = MICE_VARIANCE
        if variance != MICE_VARIANCE:
            raise UnsupportedRAnalysis("unsupported_variance")
        bootstrap_reps = 0
        bootstrap_seed = DEFAULT_BOOTSTRAP_SEED
    elif strategy in {"none", "multivariable"}:
        if variance is None:
            variance = "glm_wald"
        if variance not in {"glm_wald", "sandwich_hc0"}:
            raise UnsupportedRAnalysis("unsupported_variance")
        bootstrap_reps = 0
        bootstrap_seed = DEFAULT_BOOTSTRAP_SEED
    else:
        if variance in (None, "bootstrap_iid_refit_nuisance"):
            variance = "bootstrap_iid_refit_nuisance"
        else:
            raise UnsupportedRAnalysis("marginal_requires_bootstrap")
        bootstrap_reps = _as_int(uncertainty.get("reps"), DEFAULT_BOOTSTRAP_REPS)
        bootstrap_seed = _as_int(uncertainty.get("seed"), DEFAULT_BOOTSTRAP_SEED)
        if not test_mode and bootstrap_reps < DEFAULT_BOOTSTRAP_REPS:
            raise UnsupportedRAnalysis("bootstrap_reps_below_2000")
        if test_mode and bootstrap_reps < MIN_TEST_BOOTSTRAP_REPS:
            raise UnsupportedRAnalysis("bootstrap_reps_too_small")
        if bootstrap_seed < 0:
            raise UnsupportedRAnalysis("invalid_seed")

    id_var = plan.get("id_var")
    if id_var in (None, ""):
        id_var = None
    elif not isinstance(id_var, str) or not _is_ident(id_var):
        raise UnsupportedRAnalysis("invalid_identifier")

    combo = (method, strategy, missing_data, measure, target, variance)
    if combo not in _MATRIX_KEYS:
        raise UnsupportedRAnalysis("unsupported_combination")

    return {
        "exposure_var": exposure,
        "outcome_var": outcome,
        "covariates": covariates,
        "categorical_covariates": categorical_covariates,
        "strategy": strategy,
        "measure": measure,
        "missing_data": missing_data,
        "target": target,
        "stabilized": stabilized,
        "variance": variance,
        "bootstrap_reps": bootstrap_reps,
        "bootstrap_seed": bootstrap_seed,
        "test_mode": test_mode,
        "id_var": id_var,
        "primary_method": method,
        "imputation_method": None if imputation_cfg is None else imputation_cfg["method"],
        "imputation_m": None if imputation_cfg is None else imputation_cfg["m"],
        "imputation_maxit": None if imputation_cfg is None else imputation_cfg["maxit"],
        "imputation_seed": None if imputation_cfg is None else imputation_cfg["seed"],
    }


def _rscript_path() -> Optional[str]:
    env = os.environ.get("R_BACKEND_RSCRIPT")
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        return env
    found = shutil.which("Rscript")
    if found:
        return found
    if os.path.isfile(DEFAULT_RSCRIPT) and os.access(DEFAULT_RSCRIPT, os.X_OK):
        return DEFAULT_RSCRIPT
    return None


def _dir_has_packages(path: Path) -> bool:
    if not path.is_dir():
        return False
    return any(p.is_dir() and not p.name.startswith(".") for p in path.iterdir())


def r_subprocess_env(base: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Compose R env. Never overwrites an explicit R_LIBS_USER."""
    env = dict(os.environ if base is None else base)
    parts: List[str] = []
    if _dir_has_packages(LOCAL_R_LIB):
        parts.append(str(LOCAL_R_LIB))
    existing = env.get("R_LIBS")
    if existing:
        parts.append(existing)
    if parts:
        env["R_LIBS"] = os.pathsep.join(parts)
    env["LANGUAGE"] = "C"
    return env


def _atomic_publish(payload: Dict[str, Any], published: Path) -> None:
    published.parent.mkdir(parents=True, exist_ok=True)
    tmp = published.parent / f".result.{uuid.uuid4().hex}.json"
    try:
        tmp.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(str(tmp), str(published))
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _r_string_literal(value: str) -> str:
    return '"' + (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    ) + '"'


def emit_r_script(plan: dict) -> str:
    """Runnable candidate R script. Generation does not validate results."""
    cfg = validate_plan(plan)
    if not ENGINE_PATH.is_file():
        raise FileNotFoundError("rf_binary_analysis.R missing")
    body = ENGINE_PATH.read_text(encoding="utf-8")
    embedded = json.dumps(cfg, sort_keys=True, separators=(",", ":"))
    header = (
        "# ResearchFellow R analysis candidate. NOT verified by emission.\n"
        "# Usage: Rscript analysis.R [data.csv] [result.json] [config.json]\n"
        "# Defaults: data.csv, result.json, config.json (or embedded sanitized JSON).\n"
        "# Identifiers were validated; this file does not eval plan strings as R.\n"
        "EMBEDDED_CONFIG_JSON <- " + _r_string_literal(embedded) + "\n\n"
    )
    # The engine also assigns EMBEDDED_CONFIG_JSON <- ""; the prepended assignment
    # is overwritten by that later line. Replace the engine assignment instead.
    marker = 'EMBEDDED_CONFIG_JSON <- ""'
    if marker not in body:
        return header + body
    return (
        "# ResearchFellow R analysis candidate. NOT verified by emission.\n"
        "# Usage: Rscript analysis.R [data.csv] [result.json] [config.json]\n"
        "# Defaults: data.csv, result.json, config.json (or embedded sanitized JSON).\n"
        "# Identifiers were validated; this file does not eval plan strings as R.\n"
        + body.replace(marker, "EMBEDDED_CONFIG_JSON <- " + _r_string_literal(embedded), 1)
    )


def _header_columns(data_path: str) -> List[str]:
    with open(data_path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            raise UnsupportedRAnalysis("data_read_failed")
    return [c.strip() for c in header]


def _unwrap(value: Any) -> Any:
    if isinstance(value, list) and len(value) == 1:
        return value[0]
    return value


def _finite_number(value: Any) -> bool:
    value = _unwrap(value)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value not in (float("inf"), float("-inf"))


def _sanitize_returned(payload: Dict[str, Any]) -> Dict[str, Any]:
    primary = payload.get("primary")
    if not isinstance(primary, dict):
        return _failed("invalid_r_output")
    for key in ("status", "estimate", "ci_lower", "ci_upper", "effect_measure", "n", "events"):
        if key in primary:
            primary[key] = _unwrap(primary[key])
    status = primary.get("status")
    if status not in {"ok", "failed", "unsupported"}:
        return _failed("invalid_r_output")
    if status == "ok":
        for key in ("estimate", "ci_lower", "ci_upper"):
            if not _finite_number(primary.get(key)):
                return _failed("nonfinite_estimate")
        if primary["ci_lower"] > primary["ci_upper"]:
            return _failed("invalid_ci")
    else:
        for key in ("estimate", "ci_lower", "ci_upper", "effect_measure", "n", "events"):
            if primary.get(key) != primary.get(key):  # NaN
                primary[key] = None
    software = payload.get("software") if isinstance(payload.get("software"), dict) else {}
    software = {**software, "engine": software.get("engine") or "rf_binary_analysis", "release": ENGINE_RELEASE}
    diagnostics = payload.get("diagnostics") if isinstance(payload.get("diagnostics"), dict) else {}
    result_cells = payload.get("result_cells") if isinstance(payload.get("result_cells"), dict) else {}
    return {
        "primary": primary,
        "result_cells": result_cells,
        "software": software,
        "diagnostics": diagnostics,
    }


def run_r_analysis(
    plan: dict,
    data_path: str,
    output_dir: str,
    *,
    timeout_sec: Optional[int] = None,
) -> dict:
    """Execute the validated_core R engine. Caller enforces real-data gates."""
    try:
        cfg = validate_plan(plan)
    except UnsupportedRAnalysis as exc:
        return _unsupported(exc.code)

    if not data_path or not os.path.isfile(data_path):
        return _failed("data_read_failed")
    try:
        header = _header_columns(data_path)
    except (OSError, UnicodeError, UnsupportedRAnalysis):
        return _failed("data_read_failed")
    needed = [cfg["exposure_var"], cfg["outcome_var"], *cfg["covariates"]]
    if cfg["id_var"]:
        needed.append(cfg["id_var"])
    if any(col not in header for col in needed):
        return _failed("missing_columns")

    rscript = _rscript_path()
    if not rscript:
        return _failed("rscript_not_found")
    if not ENGINE_PATH.is_file():
        return _failed("engine_missing")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    published = out_dir / "result.json"
    run_dir = out_dir / f".rf_run_{uuid.uuid4().hex}"
    run_dir.mkdir(parents=True, exist_ok=True)
    config_path = run_dir / "config.json"
    engine_out = run_dir / "engine_out.json"
    config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    env = r_subprocess_env()

    timeout = DEFAULT_TIMEOUT_SEC if timeout_sec is None else int(timeout_sec)
    env_timeout = os.environ.get("R_BACKEND_TIMEOUT")
    if timeout_sec is None and env_timeout:
        try:
            timeout = int(env_timeout)
        except ValueError:
            timeout = DEFAULT_TIMEOUT_SEC
    if timeout <= 0:
        shutil.rmtree(run_dir, ignore_errors=True)
        return _failed("invalid_timeout")

    try:
        try:
            proc = subprocess.run(
                [
                    rscript,
                    "--vanilla",
                    str(ENGINE_PATH),
                    os.path.abspath(data_path),
                    str(engine_out),
                    str(config_path),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return _failed("timeout")
        except OSError:
            return _failed("rscript_exec_failed")

        if proc.returncode != 0:
            return _failed("r_nonzero_exit")
        if not engine_out.is_file():
            return _failed("missing_result")
        try:
            payload = json.loads(engine_out.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return _failed("invalid_r_output")
        if not isinstance(payload, dict):
            return _failed("invalid_r_output")
        sanitized = _sanitize_returned(payload)
        if sanitized["primary"].get("status") == "ok":
            _atomic_publish(sanitized, published)
        return sanitized
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


__all__ = [
    "ENGINE_RELEASE",
    "SUPPORTED_MATRIX",
    "UnsupportedRAnalysis",
    "emit_r_script",
    "r_subprocess_env",
    "run_r_analysis",
    "supported_matrix",
    "validate_plan",
]
