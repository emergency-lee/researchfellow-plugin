#!/usr/bin/env python3
"""Unadjusted descriptive estimators for individual-level binary outcomes.

Intervals use Wilson's score interval (Wilson 1927), Newcombe's hybrid-score
interval for two independent proportions (Newcombe 1998, method 10), and the
symmetric rate/composition decomposition introduced by Kitagawa (1955).
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from analysis_contract import AnalysisContractError, parse_binary_column


Z_975 = 1.959963984540054


def _missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    try:
        return bool(math.isnan(value))
    except (TypeError, ValueError):
        pass
    try:
        return bool(value != value)
    except (TypeError, ValueError):
        return False


def _level_key(value: Any) -> Tuple[int, Any]:
    if isinstance(value, bool):
        return (0, int(value))
    if isinstance(value, (int, float)):
        return (0, float(value))
    return (1, str(value))


def _stratum_key(values: Sequence[Any]) -> str:
    if len(values) == 1:
        return str(values[0])
    return json.dumps(list(values), ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _label_for(labels: Any, group_value: Any, position: int, *, binary: bool = False) -> str:
    default = f"group{int(group_value)}" if binary else str(group_value)
    if isinstance(labels, Mapping):
        return labels.get(str(group_value), labels.get(str(int(group_value)) if binary else "", default))
    if isinstance(labels, list) and len(labels) == 2:
        return labels[position]
    return default


def _cell(value: float, unit: str, label: str, ci: Optional[Tuple[float, float]] = None) -> Dict[str, Any]:
    if not math.isfinite(value):
        raise AnalysisContractError("nonfinite descriptive estimate")
    result: Dict[str, Any] = {"value": float(value), "unit": unit, "label": label}
    if ci is not None:
        lo, hi = ci
        if not math.isfinite(lo) or not math.isfinite(hi):
            raise AnalysisContractError("nonfinite descriptive interval")
        result["ci_low"] = float(lo)
        result["ci_high"] = float(hi)
    return result


def wilson_interval(events: int, n: int, z: float = Z_975) -> Tuple[float, float]:
    if n <= 0 or events < 0 or events > n:
        raise AnalysisContractError("invalid binomial counts")
    p = events / n
    z2 = z * z
    denom = 1 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return center - half, center + half


def _prepare_rows(
    dataframe: Any,
    *,
    method: str,
    outcome: str,
    group: str,
    strata: Sequence[str],
    missing_data: str,
) -> Tuple[List[Tuple[int, Any, Tuple[Any, ...]]], Dict[str, int]]:
    columns = getattr(dataframe, "columns", [])
    required = [outcome, group, *strata]
    if any(name not in columns for name in required):
        raise AnalysisContractError("required descriptive analysis columns are missing")

    outcomes = parse_binary_column(dataframe[outcome].tolist(), outcome)
    if method == "proportion_difference":
        groups: List[Any] = parse_binary_column(dataframe[group].tolist(), group)
    else:
        groups = list(dataframe[group].tolist())
    raw_strata = [list(dataframe[column].tolist()) for column in strata]
    included: List[Tuple[int, Any, Tuple[Any, ...]]] = []
    for i, (event, group_value) in enumerate(zip(outcomes, groups)):
        stratum = tuple(values[i] for values in raw_strata)
        missing = event is None or _missing(group_value) or any(_missing(value) for value in stratum)
        if missing:
            continue
        included.append((int(event), group_value, stratum))

    excluded = len(dataframe) - len(included)
    if excluded and missing_data == "error":
        raise AnalysisContractError(
            "missing values in descriptive analysis columns; use missing_data=complete_case or fix the extract"
        )
    if not included:
        raise AnalysisContractError("no rows remaining after missing-data handling")
    return included, {
        "n_original": int(len(dataframe)),
        "n_analyzed": int(len(included)),
        "n_excluded": int(excluded),
    }


def _two_groups(rows: Sequence[Tuple[int, Any, Tuple[Any, ...]]]) -> Tuple[Any, Any]:
    levels = sorted({row[1] for row in rows}, key=_level_key)
    if len(levels) != 2:
        raise AnalysisContractError("group must have exactly two observed levels")
    return levels[0], levels[1]


def _group_counts(rows: Sequence[Tuple[int, Any, Tuple[Any, ...]]], group_value: Any) -> Tuple[int, int]:
    selected = [event for event, group, _ in rows if group == group_value]
    return sum(selected), len(selected)


def _proportion_difference(
    rows: Sequence[Tuple[int, Any, Tuple[Any, ...]]], labels: Any,
) -> Dict[str, Any]:
    by_group = {0: _group_counts(rows, 0), 1: _group_counts(rows, 1)}
    for group in (0, 1):
        if by_group[group][1] == 0:
            raise AnalysisContractError("empty group")
    e1, n1 = by_group[1]
    e0, n0 = by_group[0]
    p1, p0 = e1 / n1, e0 / n0
    rd = p1 - p0
    l1, u1 = wilson_interval(e1, n1)
    l0, u0 = wilson_interval(e0, n0)
    # Newcombe 1998, method 10: hybrid score bounds from separate Wilson limits.
    rd_low = rd - math.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)
    rd_high = rd + math.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    label0 = _label_for(labels, 0, 0, binary=True)
    label1 = _label_for(labels, 1, 1, binary=True)
    cells = {
        "p_group1": _cell(p1, "risk", f"Risk in {label1}", (l1, u1)),
        "p_group0": _cell(p0, "risk", f"Risk in {label0}", (l0, u0)),
        "primary": _cell(rd, "risk_difference", f"Risk difference ({label1} − {label0})", (rd_low, rd_high)),
    }
    not_estimable: Dict[str, str] = {}
    if e1 == 0 or e0 == 0:
        not_estimable["rr"] = "not_estimable: zero event count in one or both groups"
    else:
        rr = p1 / p0
        se = math.sqrt(1 / e1 - 1 / n1 + 1 / e0 - 1 / n0)
        cells["rr"] = _cell(rr, "risk_ratio", "Risk ratio", (math.exp(math.log(rr) - Z_975 * se), math.exp(math.log(rr) + Z_975 * se)))
    fit: Dict[str, Any] = {
        "status": "ok", "method": "proportion_difference", "n": n0 + n1,
        "estimate": rd, "ci_lower": rd_low, "ci_upper": rd_high,
        "effect_measure": "RD", "risk_group1": p1, "risk_group0": p0,
        "events_group1": e1, "n_group1": n1, "events_group0": e0, "n_group0": n0,
        "_result_cells": cells,
    }
    if not_estimable:
        fit["not_estimable"] = not_estimable
    return {"fit": fit, "cells": cells, "counts": {
        "total": n0 + n1, "n_group0": n0, "events_group0": e0,
        "n_group1": n1, "events_group1": e1,
    }}


def _direct_standardization(
    rows: Sequence[Tuple[int, Any, Tuple[Any, ...]]],
    *,
    labels: Any,
    standard: Any,
) -> Dict[str, Any]:
    group0, group1 = _two_groups(rows)
    strata_levels = sorted({row[2] for row in rows}, key=lambda values: tuple(_level_key(v) for v in values))
    by_cell: Dict[Tuple[Any, Tuple[Any, ...]], List[int]] = defaultdict(list)
    for event, group, stratum in rows:
        by_cell[(group, stratum)].append(event)
    for stratum in strata_levels:
        if not by_cell[(group0, stratum)] or not by_cell[(group1, stratum)]:
            raise AnalysisContractError("empty_stratum: every observed stratum must contain both groups")

    if standard == "pooled":
        total = len(rows)
        weights = {stratum: (len(by_cell[(group0, stratum)]) + len(by_cell[(group1, stratum)])) / total
                   for stratum in strata_levels}
    elif isinstance(standard, Mapping) and isinstance(standard.get("weights"), Mapping):
        declared = standard["weights"]
        keys = {_stratum_key(stratum): stratum for stratum in strata_levels}
        if set(map(str, declared.keys())) != set(keys):
            raise AnalysisContractError("standard weights must name every observed stratum exactly once")
        weights = {}
        for key, stratum in keys.items():
            raw_weight = declared.get(key)
            if isinstance(raw_weight, bool):
                raise AnalysisContractError("standard weights must be finite nonnegative numbers")
            try:
                weight = float(raw_weight)
            except (TypeError, ValueError):
                raise AnalysisContractError("standard weights must be finite nonnegative numbers") from None
            if not math.isfinite(weight) or weight < 0:
                raise AnalysisContractError("standard weights must be finite nonnegative numbers")
            weights[stratum] = weight
        if not math.isclose(sum(weights.values()), 1.0, rel_tol=0, abs_tol=1e-12):
            raise AnalysisContractError("standard weights must sum to 1")
    else:
        raise AnalysisContractError("standard must be 'pooled' or an object with weights")

    estimates: Dict[Any, float] = {}
    variances: Dict[Any, float] = {}
    counts: Dict[Any, Tuple[int, int]] = {}
    for group_value in (group0, group1):
        standardized = variance = 0.0
        for stratum in strata_levels:
            events = sum(by_cell[(group_value, stratum)])
            n = len(by_cell[(group_value, stratum)])
            rate = events / n
            weight = weights[stratum]
            standardized += weight * rate
            variance += weight * weight * rate * (1 - rate) / n
        estimates[group_value] = standardized
        variances[group_value] = variance
        counts[group_value] = _group_counts(rows, group_value)

    rd = estimates[group1] - estimates[group0]
    se = math.sqrt(variances[group1] + variances[group0])
    ci = (rd - Z_975 * se, rd + Z_975 * se)
    cells: Dict[str, Any] = {}
    group_levels = (group0, group1)
    for position, group_value in enumerate(group_levels):
        slug = re.sub(r"[^A-Za-z0-9]+", "_", str(group_value)).strip("_") or f"level{position}"
        name = f"std_p_{slug}"
        if name in cells:
            name = f"{name}_{position}"
        label = _label_for(labels, group_value, position)
        std_se = math.sqrt(variances[group_value])
        cells[name] = _cell(estimates[group_value], "risk", f"Standardized risk in {label}",
                            (estimates[group_value] - Z_975 * std_se, estimates[group_value] + Z_975 * std_se))
    label0 = _label_for(labels, group0, 0)
    label1 = _label_for(labels, group1, 1)
    cells["primary"] = _cell(rd, "risk_difference", f"Standardized risk difference ({label1} − {label0})", ci)
    fit = {
        "status": "ok", "method": "direct_standardization", "n": len(rows),
        "estimate": rd, "ci_lower": ci[0], "ci_upper": ci[1], "effect_measure": "RD",
        "standardized_risks": {str(k): estimates[k] for k in group_levels},
        "_result_cells": cells,
    }
    return {"fit": fit, "cells": cells, "counts": {"total": len(rows), "standard": "custom" if isinstance(standard, Mapping) else standard}}


def _kitagawa(
    rows: Sequence[Tuple[int, Any, Tuple[Any, ...]]], *, labels: Any,
) -> Dict[str, Any]:
    group0, group1 = _two_groups(rows)
    strata_levels = sorted({row[2] for row in rows}, key=lambda values: tuple(_level_key(v) for v in values))
    by_cell: Dict[Tuple[Any, Tuple[Any, ...]], List[int]] = defaultdict(list)
    for event, group, stratum in rows:
        by_cell[(group, stratum)].append(event)
    for stratum in strata_levels:
        if not by_cell[(group0, stratum)] or not by_cell[(group1, stratum)]:
            raise AnalysisContractError("empty_stratum: Kitagawa decomposition requires both groups in every observed stratum")

    n0 = sum(len(by_cell[(group0, s)]) for s in strata_levels)
    n1 = sum(len(by_cell[(group1, s)]) for s in strata_levels)
    crude0 = sum(sum(by_cell[(group0, s)]) for s in strata_levels) / n0
    crude1 = sum(sum(by_cell[(group1, s)]) for s in strata_levels) / n1
    rate_component = composition_component = 0.0
    for stratum in strata_levels:
        c0, c1 = by_cell[(group0, stratum)], by_cell[(group1, stratum)]
        p0, p1 = sum(c0) / len(c0), sum(c1) / len(c1)
        w0, w1 = len(c0) / n0, len(c1) / n1
        rate_component += ((w1 + w0) / 2) * (p1 - p0)
        composition_component += ((p1 + p0) / 2) * (w1 - w0)
    total = crude1 - crude0
    if abs((rate_component + composition_component) - total) > 1e-12:
        raise AnalysisContractError("Kitagawa components do not sum to the crude difference")
    label0 = _label_for(labels, group0, 0)
    label1 = _label_for(labels, group1, 1)
    cells = {
        "primary": _cell(total, "risk_difference", f"Crude risk difference ({label1} − {label0})"),
        "rate_component": _cell(rate_component, "risk_difference", "Rate component"),
        "composition_component": _cell(composition_component, "risk_difference", "Composition component"),
    }
    fit = {
        "status": "ok", "method": "kitagawa_decomposition", "n": len(rows),
        "estimate": total, "effect_measure": "RD", "ci_available": False,
        "ci_reason": "descriptive_decomposition", "rate_component": rate_component,
        "composition_component": composition_component, "_result_cells": cells,
    }
    return {"fit": fit, "cells": cells, "counts": {
        "total": len(rows), "crude_group0": crude0, "crude_group1": crude1,
    }}


def estimate(
    dataframe: Any,
    *,
    method: str,
    outcome: str,
    group: str,
    group_labels: Any = None,
    strata: Sequence[str] = (),
    standard: Any = None,
    missing_data: str = "error",
) -> Dict[str, Any]:
    """Run one of the contract's descriptive methods on a pandas DataFrame."""
    if method not in {"proportion_difference", "direct_standardization", "kitagawa_decomposition"}:
        raise AnalysisContractError("unsupported descriptive primary_method")
    rows, sizes = _prepare_rows(
        dataframe, method=method, outcome=outcome, group=group,
        strata=strata, missing_data=missing_data,
    )
    if method == "proportion_difference":
        result = _proportion_difference(rows, group_labels)
    elif method == "direct_standardization":
        result = _direct_standardization(rows, labels=group_labels, standard=standard)
    else:
        result = _kitagawa(rows, labels=group_labels)
    result["fit"]["n_original"] = sizes["n_original"]
    result["fit"]["n_analyzed"] = sizes["n_analyzed"]
    result["fit"]["n_excluded"] = sizes["n_excluded"]
    result["sample_sizes"] = sizes
    return result
