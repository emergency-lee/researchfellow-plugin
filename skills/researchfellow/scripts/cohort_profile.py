#!/usr/bin/env python3
"""Disclosure-safe cohort information profile.

``profile_dataframe(df, plan=None) -> dict`` of aggregates only.

Consumed by the analysis engine (A) and by humans. Never emits raw rows,
subject IDs, or value-level PHI. Independent N is counted only when
``id_var`` is explicit; otherwise independence is ``unknown`` (rows are
not assumed to be patients).

Optional explicit ``value_maps`` on the plan may recode a field before
strict binary parse. There is no silent 1/2 (or similar) guess.
"""

from __future__ import annotations

import math
import os
import statistics
import sys
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from binary_values import is_missing_value, parse_binary  # noqa: E402

SCHEMA_VERSION = "cohort_profile.v1"

# Operational highlight, aligned with qc_checker event-count policy (not a law).
TINY_N = 5
IMBALANCE_RATIO_CUT = 0.1
HIGH_CARDINALITY = 20

DEFAULT_EXPOSURE_COLUMNS = ("exposure", "exposed", "treatment", "tx")
DEFAULT_OUTCOME_COLUMNS = ("outcome", "event", "outcome_event")


def _as_records(df: Any) -> List[dict]:
    if df is None:
        return []
    if isinstance(df, list):
        return [row if isinstance(row, dict) else {} for row in df]
    to_dict = getattr(df, "to_dict", None)
    if callable(to_dict):
        records = to_dict("records")
        return list(records) if records is not None else []
    raise TypeError("profile_dataframe expects a dataframe or list of mappings")


def _columns_of(df: Any, records: Sequence[dict]) -> List[str]:
    cols = getattr(df, "columns", None)
    if cols is not None:
        try:
            return [str(c) for c in list(cols)]
        except TypeError:
            pass
    present: List[str] = []
    seen = set()
    for rec in records:
        for key in rec.keys():
            if key not in seen:
                seen.add(key)
                present.append(str(key))
    return present


def _plan_section(plan: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if not isinstance(plan, Mapping):
        return {}
    return dict(plan)


def _estimand(plan: Mapping[str, Any]) -> Dict[str, Any]:
    est = plan.get("estimand")
    return dict(est) if isinstance(est, Mapping) else {}


def _first_defined(*values: Any) -> Any:
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _plan_field(plan: Mapping[str, Any], *names: str) -> Optional[str]:
    est = _estimand(plan)
    for name in names:
        value = _first_defined(plan.get(name), est.get(name))
        if isinstance(value, str) and value.strip():
            return value.strip()
        if value is not None and not isinstance(value, (list, dict)):
            text = str(value).strip()
            if text:
                return text
    return None


def _plan_list(plan: Mapping[str, Any], *names: str) -> List[str]:
    est = _estimand(plan)
    for name in names:
        value = plan.get(name)
        if value is None:
            value = est.get(name)
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if isinstance(value, (list, tuple)):
            out = [str(v).strip() for v in value if str(v).strip()]
            if out:
                return out
    return []


def _resolve_named_column(
    columns: Sequence[str],
    explicit: Optional[str],
    conventions: Sequence[str] = (),
) -> Optional[str]:
    colset = set(columns)
    if explicit:
        return explicit if explicit in colset else explicit
    for name in conventions:
        if name in colset:
            return name
    return None


def _value_map_for(plan: Mapping[str, Any], field: Optional[str]) -> Optional[Dict[Any, Any]]:
    if not field:
        return None
    raw = plan.get("value_maps")
    if not isinstance(raw, Mapping):
        raw = _estimand(plan).get("value_maps")
    if not isinstance(raw, Mapping):
        return None
    field_map = raw.get(field)
    if not isinstance(field_map, Mapping) or not field_map:
        return None
    return dict(field_map)


def _lookup_mapped(value: Any, mapping: Mapping[Any, Any]) -> Any:
    if value in mapping:
        return mapping[value]
    if isinstance(value, str):
        stripped = value.strip()
        if stripped in mapping:
            return mapping[stripped]
        lowered = stripped.lower()
        if lowered in mapping:
            return mapping[lowered]
        lowered_keys = {str(k).strip().lower(): v for k, v in mapping.items()}
        if lowered in lowered_keys:
            return lowered_keys[lowered]
    return value


def _parse_binary_field(value: Any, mapping: Optional[Mapping[Any, Any]]) -> Tuple[str, Optional[int]]:
    """Return (kind, parsed) where kind is event|non_event|missing|invalid."""
    raw = _lookup_mapped(value, mapping) if mapping else value
    try:
        parsed = parse_binary(raw)
    except ValueError:
        return "invalid", None
    if parsed is None:
        return "missing", None
    if parsed == 1:
        return "event", 1
    return "non_event", 0


def _finite_number(value: Any) -> Optional[float]:
    if is_missing_value(value):
        return None
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _unique_nonmissing(values: Iterable[Any]) -> List[Any]:
    seen = []
    seen_keys = set()
    for value in values:
        if is_missing_value(value):
            continue
        try:
            key = value if isinstance(value, (str, int, float, bool)) else repr(type(value))
        except Exception:
            key = "unhashable"
        if isinstance(value, float) and math.isnan(value):
            continue
        try:
            hash(value)
            ident = value
        except TypeError:
            ident = str(type(value))
            key = ident
        if key in seen_keys:
            continue
        seen_keys.add(key)
        seen.append(ident)
    return seen


def _count_unique_ids(values: Iterable[Any]) -> Tuple[int, int]:
    """Return (n_unique_nonmissing, n_ids_with_duplicates). Never returns IDs."""
    counts: Dict[Any, int] = {}
    n_unhashable = 0
    for value in values:
        if is_missing_value(value):
            continue
        try:
            counts[value] = counts.get(value, 0) + 1
        except TypeError:
            n_unhashable += 1
    n_unique = len(counts) + (1 if n_unhashable else 0)
    n_dup_groups = sum(1 for n in counts.values() if n > 1)
    return n_unique, n_dup_groups


def _median(nums: Sequence[float]) -> Optional[float]:
    if not nums:
        return None
    return float(statistics.median(nums))


def _classify_variable(values: Sequence[Any]) -> Tuple[str, Optional[int], Optional[int]]:
    """Return (kind, n_levels, df) excluding intercept. No category labels."""
    observed = [v for v in values if not is_missing_value(v)]
    if not observed:
        return "empty", 0, 0

    binary_ok = True
    binary_levels = set()
    for v in observed:
        try:
            parsed = parse_binary(v)
        except ValueError:
            binary_ok = False
            break
        if parsed is None:
            continue
        binary_levels.add(parsed)
    if binary_ok:
        n_levels = len(binary_levels)
        if n_levels == 0:
            return "empty", 0, 0
        return "binary", n_levels, max(n_levels - 1, 0)

    numeric = [_finite_number(v) for v in observed]
    if all(n is not None for n in numeric):
        n_unique = len(set(numeric))
        # Numeric terms contribute 1 df (linear). Do not treat 1/2 codes as binary.
        return "numeric", n_unique, 1 if n_unique else 0

    n_unique = len(_unique_nonmissing(observed))
    if n_unique == 0:
        return "empty", 0, 0
    if n_unique == 1:
        return "categorical", 1, 0
    if n_unique > HIGH_CARDINALITY:
        return "high_cardinality", n_unique, None
    return "categorical", n_unique, n_unique - 1


def _flag(code: str, severity: str, message: str) -> Dict[str, str]:
    return {"code": code, "severity": severity, "message": message}


def profile_dataframe(df: Any, plan: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Return aggregate information only. Never includes rows or IDs."""
    records = _as_records(df)
    columns = _columns_of(df, records)
    colset = set(columns)
    n_rows = len(records)
    plan_map = _plan_section(plan)

    id_var = _plan_field(plan_map, "id_var", "subject_id_var")
    cluster_var = _plan_field(plan_map, "cluster_var")
    weight_var = _plan_field(plan_map, "weight_var", "weights_var")
    time_var = _plan_field(plan_map, "time_var", "followup_var", "follow_up_var")
    exposure_explicit = _plan_field(plan_map, "exposure_var")
    outcome_explicit = _plan_field(plan_map, "outcome_var")
    covariates = _plan_list(plan_map, "covariates")

    exposure_field = _resolve_named_column(columns, exposure_explicit, DEFAULT_EXPOSURE_COLUMNS)
    outcome_field = _resolve_named_column(columns, outcome_explicit, DEFAULT_OUTCOME_COLUMNS)
    if exposure_explicit and exposure_explicit not in colset:
        exposure_present = False
        exposure_field_out = exposure_explicit
    else:
        exposure_present = exposure_field is not None and exposure_field in colset
        exposure_field_out = exposure_field
    if outcome_explicit and outcome_explicit not in colset:
        outcome_present = False
        outcome_field_out = outcome_explicit
    else:
        outcome_present = outcome_field is not None and outcome_field in colset
        outcome_field_out = outcome_field

    exp_map = _value_map_for(plan_map, exposure_field_out)
    out_map = _value_map_for(plan_map, outcome_field_out)

    flags: List[Dict[str, str]] = []

    # --- independence ---
    if id_var:
        if id_var in colset:
            n_independent, n_dup_groups = _count_unique_ids(rec.get(id_var) for rec in records)
            independence = {
                "status": "identified",
                "id_var": id_var,
                "n_independent": n_independent,
                "n_duplicate_id_groups": n_dup_groups,
            }
            if n_dup_groups:
                flags.append(_flag(
                    "duplicate_rows_vs_subjects",
                    "warning",
                    "duplicate id rows do not increase independent N",
                ))
        else:
            independence = {
                "status": "unknown",
                "id_var": id_var,
                "n_independent": None,
                "n_duplicate_id_groups": None,
            }
            flags.append(_flag(
                "independence_unknown",
                "warning",
                "id_var declared but not present; independent N unknown",
            ))
    else:
        independence = {
            "status": "unknown",
            "id_var": None,
            "n_independent": None,
            "n_duplicate_id_groups": None,
        }
        flags.append(_flag(
            "independence_unknown",
            "info",
            "independent N unknown; rows are not assumed to be subjects",
        ))

    # --- outcome ---
    outcome_counts = {"event": 0, "non_event": 0, "missing": 0, "invalid": 0}
    if outcome_present and outcome_field_out:
        for rec in records:
            kind, _parsed = _parse_binary_field(rec.get(outcome_field_out), out_map)
            if kind == "event":
                outcome_counts["event"] += 1
            elif kind == "non_event":
                outcome_counts["non_event"] += 1
            elif kind == "missing":
                outcome_counts["missing"] += 1
            else:
                outcome_counts["invalid"] += 1
        outcome = {
            "field": outcome_field_out,
            "status": "present",
            "n_event": outcome_counts["event"],
            "n_non_event": outcome_counts["non_event"],
            "n_missing": outcome_counts["missing"],
            "n_invalid": outcome_counts["invalid"],
        }
        if outcome_counts["invalid"]:
            flags.append(_flag(
                "invalid_binary",
                "critical",
                "invalid binary coding in outcome (value not echoed)",
            ))
    else:
        outcome = {
            "field": outcome_field_out,
            "status": "absent",
            "n_event": None,
            "n_non_event": None,
            "n_missing": None,
            "n_invalid": None,
        }
        flags.append(_flag(
            "absent_outcome",
            "info",
            "outcome field absent; event count is unknown (not zero)",
        ))

    # --- exposure + groupwise events ---
    exposure_counts = {"exposed": 0, "unexposed": 0, "missing": 0, "invalid": 0}
    by_group = {
        "exposed": {"group": "exposed", "n": 0, "n_event": None, "n_non_event": None, "n_missing_outcome": None},
        "unexposed": {"group": "unexposed", "n": 0, "n_event": None, "n_non_event": None, "n_missing_outcome": None},
    }
    if outcome_present:
        for g in by_group.values():
            g["n_event"] = 0
            g["n_non_event"] = 0
            g["n_missing_outcome"] = 0

    if exposure_present and exposure_field_out:
        for rec in records:
            kind, parsed = _parse_binary_field(rec.get(exposure_field_out), exp_map)
            if kind == "event":
                bucket = "exposed"
                exposure_counts["exposed"] += 1
            elif kind == "non_event":
                bucket = "unexposed"
                exposure_counts["unexposed"] += 1
            elif kind == "missing":
                exposure_counts["missing"] += 1
                bucket = None
            else:
                exposure_counts["invalid"] += 1
                bucket = None
            if bucket is None or not outcome_present:
                continue
            okind, _ = _parse_binary_field(rec.get(outcome_field_out), out_map)
            grp = by_group[bucket]
            grp["n"] = exposure_counts[bucket]
            if okind == "event":
                grp["n_event"] = int(grp["n_event"] or 0) + 1
            elif okind == "non_event":
                grp["n_non_event"] = int(grp["n_non_event"] or 0) + 1
            else:
                grp["n_missing_outcome"] = int(grp["n_missing_outcome"] or 0) + 1
        by_group["exposed"]["n"] = exposure_counts["exposed"]
        by_group["unexposed"]["n"] = exposure_counts["unexposed"]
        exposure = {
            "field": exposure_field_out,
            "status": "present",
            "n_exposed": exposure_counts["exposed"],
            "n_unexposed": exposure_counts["unexposed"],
            "n_missing": exposure_counts["missing"],
            "n_invalid": exposure_counts["invalid"],
            "by_group": [by_group["exposed"], by_group["unexposed"]],
        }
        if exposure_counts["invalid"]:
            flags.append(_flag(
                "invalid_binary",
                "critical",
                "invalid binary coding in exposure (value not echoed)",
            ))
    else:
        exposure = {
            "field": exposure_field_out,
            "status": "absent",
            "n_exposed": None,
            "n_unexposed": None,
            "n_missing": None,
            "n_invalid": None,
            "by_group": [],
        }

    # --- missingness (column rates; no cell values) ---
    missing_fields: List[Dict[str, Any]] = []
    n = n_rows if n_rows else 0
    for col in columns:
        n_miss = sum(1 for rec in records if is_missing_value(rec.get(col)))
        rate = round(n_miss / n, 6) if n else 0.0
        missing_fields.append({"field": col, "n_missing": n_miss, "rate": rate})

    # --- imbalance / tiny arms ---
    n_exp = exposure.get("n_exposed")
    n_unexp = exposure.get("n_unexposed")
    ratio = None
    tiny_comparator = False
    if isinstance(n_exp, int) and isinstance(n_unexp, int) and max(n_exp, n_unexp) > 0:
        ratio = round(min(n_exp, n_unexp) / max(n_exp, n_unexp), 6)
        tiny_comparator = min(n_exp, n_unexp) < TINY_N
    n_event = outcome.get("n_event")
    tiny_events = isinstance(n_event, int) and n_event < TINY_N
    highlighted = bool(tiny_comparator or tiny_events or (ratio is not None and ratio < IMBALANCE_RATIO_CUT))
    if tiny_comparator:
        flags.append(_flag("tiny_comparator", "warning", "smaller exposure arm below operational tiny-n threshold"))
    if tiny_events:
        flags.append(_flag("tiny_events", "warning", "event count below operational tiny-n threshold"))
    if ratio is not None and ratio < IMBALANCE_RATIO_CUT and not tiny_comparator:
        flags.append(_flag("group_imbalance", "warning", "exposure groups are markedly unbalanced"))
    imbalance = {
        "ratio": ratio,
        "tiny_comparator": tiny_comparator,
        "tiny_events": tiny_events,
        "highlighted": highlighted,
    }

    # --- candidate parameter DF (not naive variable count) ---
    components: List[Dict[str, Any]] = []
    df_total = 0
    df_known = True

    def _add_component(variable: str, role: str, values: Sequence[Any]) -> None:
        nonlocal df_total, df_known
        kind, n_levels, var_df = _classify_variable(values)
        components.append({
            "variable": variable,
            "role": role,
            "kind": kind,
            "n_levels": n_levels,
            "df": var_df,
        })
        if var_df is None:
            df_known = False
            flags.append(_flag(
                "high_cardinality_covariate",
                "warning",
                "categorical covariate has too many levels for a naive DF count",
            ))
        else:
            df_total += var_df

    if exposure_present and exposure_field_out:
        _add_component(
            exposure_field_out,
            "exposure",
            [rec.get(exposure_field_out) for rec in records],
        )
    skip_vars = {id_var, cluster_var, weight_var, outcome_field_out, exposure_field_out}
    for cov in covariates:
        if cov in skip_vars:
            continue
        if cov not in colset:
            flags.append(_flag(
                "missing_covariate",
                "warning",
                "planned covariate is not in the table (name not echoed as a value)",
            ))
            continue
        _add_component(cov, "covariate", [rec.get(cov) for rec in records])

    candidate_parameter_df = {
        "df": df_total if df_known else None,
        "excluding_intercept": True,
        "assumption": "numeric terms linear; categorical coding, interactions and splines require explicit design-matrix verification",
        "components": components,
    }

    # --- clusters (explicit cluster_var only) ---
    if cluster_var:
        if cluster_var in colset:
            sizes: Dict[Any, int] = {}
            n_unhashable = 0
            for rec in records:
                cid = rec.get(cluster_var)
                if is_missing_value(cid):
                    continue
                try:
                    sizes[cid] = sizes.get(cid, 0) + 1
                except TypeError:
                    n_unhashable += 1
            size_list = list(sizes.values()) + ([1] * n_unhashable if n_unhashable else [])
            n_clusters = len(sizes) + (1 if n_unhashable else 0)
            clusters = {
                "status": "present",
                "cluster_var": cluster_var,
                "n_clusters": n_clusters,
                "size_min": min(size_list) if size_list else None,
                "size_max": max(size_list) if size_list else None,
                "size_median": _median([float(s) for s in size_list]),
                "n_singleton_clusters": sum(1 for s in size_list if s == 1),
            }
            if n_clusters < TINY_N:
                flags.append(_flag("few_clusters", "warning", "few clusters relative to operational tiny-n threshold"))
        else:
            clusters = {
                "status": "absent",
                "cluster_var": cluster_var,
                "n_clusters": None,
                "size_min": None,
                "size_max": None,
                "size_median": None,
                "n_singleton_clusters": None,
            }
    else:
        clusters = {
            "status": "absent",
            "cluster_var": None,
            "n_clusters": None,
            "size_min": None,
            "size_max": None,
            "size_median": None,
            "n_singleton_clusters": None,
        }

    # --- follow-up (numeric aggregates only) ---
    if time_var:
        if time_var in colset:
            nums: List[float] = []
            n_non_numeric = 0
            for rec in records:
                raw = rec.get(time_var)
                if is_missing_value(raw):
                    continue
                num = _finite_number(raw)
                if num is None:
                    n_non_numeric += 1
                    continue
                nums.append(num)
            if nums:
                follow_up = {
                    "status": "present",
                    "time_var": time_var,
                    "n_observed": len(nums),
                    "min": min(nums),
                    "max": max(nums),
                    "median": _median(nums),
                    "sum": float(sum(nums)),
                }
            elif n_non_numeric:
                follow_up = {
                    "status": "non_numeric",
                    "time_var": time_var,
                    "n_observed": None,
                    "min": None,
                    "max": None,
                    "median": None,
                    "sum": None,
                }
            else:
                follow_up = {
                    "status": "present",
                    "time_var": time_var,
                    "n_observed": 0,
                    "min": None,
                    "max": None,
                    "median": None,
                    "sum": None,
                }
        else:
            follow_up = {
                "status": "absent",
                "time_var": time_var,
                "n_observed": None,
                "min": None,
                "max": None,
                "median": None,
                "sum": None,
            }
    else:
        follow_up = {
            "status": "absent",
            "time_var": None,
            "n_observed": None,
            "min": None,
            "max": None,
            "median": None,
            "sum": None,
        }

    # --- Kish ESS only with explicit nonnegative weights ---
    def _ess(ws: Sequence[float]) -> Optional[float]:
        if not ws:
            return None
        s1 = sum(ws)
        s2 = sum(w * w for w in ws)
        if s2 <= 0:
            return None
        return round((s1 * s1) / s2, 6)

    if weight_var:
        if weight_var in colset:
            weights_all: List[float] = []
            by_exp_w = {"exposed": [], "unexposed": []}  # type: Dict[str, List[float]]
            n_invalid_w = 0
            for rec in records:
                raw = rec.get(weight_var)
                if is_missing_value(raw):
                    continue
                num = _finite_number(raw)
                if num is None or num < 0:
                    n_invalid_w += 1
                    continue
                weights_all.append(num)
                if exposure_present and exposure_field_out:
                    kind, _ = _parse_binary_field(rec.get(exposure_field_out), exp_map)
                    if kind == "event":
                        by_exp_w["exposed"].append(num)
                    elif kind == "non_event":
                        by_exp_w["unexposed"].append(num)
            if n_invalid_w:
                weights = {
                    "status": "invalid",
                    "weight_var": weight_var,
                    "ess": None,
                    "ess_by_exposure": {"exposed": None, "unexposed": None},
                }
                flags.append(_flag(
                    "invalid_weights",
                    "warning",
                    "weights contain negative or nonfinite values; ESS withheld",
                ))
            else:
                weights = {
                    "status": "present",
                    "weight_var": weight_var,
                    "ess": _ess(weights_all),
                    "ess_by_exposure": {
                        "exposed": _ess(by_exp_w["exposed"]) if exposure_present else None,
                        "unexposed": _ess(by_exp_w["unexposed"]) if exposure_present else None,
                    },
                }
        else:
            weights = {
                "status": "absent",
                "weight_var": weight_var,
                "ess": None,
                "ess_by_exposure": {"exposed": None, "unexposed": None},
            }
    else:
        weights = {
            "status": "absent",
            "weight_var": None,
            "ess": None,
            "ess_by_exposure": {"exposed": None, "unexposed": None},
        }

    # Deduplicate flags by code+message while preserving order.
    seen_flags = set()
    unique_flags: List[Dict[str, str]] = []
    for item in flags:
        key = (item["code"], item["message"])
        if key in seen_flags:
            continue
        seen_flags.add(key)
        unique_flags.append(item)

    return {
        "schema_version": SCHEMA_VERSION,
        "count_unit": "rows; repeated subject rows are not unique participant events",
        "n_rows": n_rows,
        "independence": independence,
        "outcome": outcome,
        "exposure": exposure,
        "missing_fields": missing_fields,
        "imbalance": imbalance,
        "candidate_parameter_df": candidate_parameter_df,
        "clusters": clusters,
        "follow_up": follow_up,
        "weights": weights,
        "flags": unique_flags,
    }
