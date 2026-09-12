#!/usr/bin/env python3
"""Rehearsal presentation from analysis_runner binary results.

Reads a completed rehearsal results.json and writes tables, a single primary
forest plot, a caption, and a manifest under research/rehearsal/presentation/.
Does not modify results, state, gates, or real analysis paths.

Usage:
    python3 rehearsal_report.py --project-dir research --results-path research/rehearsal/analysis/results.json
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import sys
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from analysis_contract import canonical_dumps, sha256_text
except ImportError:  # pragma: no cover - sibling helper is the preferred hasher
    canonical_dumps = None  # type: ignore[assignment]
    sha256_text = None  # type: ignore[assignment]
try:
    from rf_paths import REHEARSAL_DIR
except ImportError:  # pragma: no cover
    REHEARSAL_DIR = "rehearsal"

WATERMARK = "NOT REAL DATA — REHEARSAL ONLY"
SUPPORTED_MEASURES = frozenset({"OR", "RR"})
MEASURE_ALIASES = {
    "RR": "RR",
    "RISK_RATIO": "RR",
    "OR": "OR",
    "ODDS_RATIO": "OR",
}
REQUIRED_PRIMARY_CELLS = ("primary_estimate", "primary_ci_lower", "primary_ci_upper")
REQUIRED_PROVENANCE_KEYS = ("run_id", "data_sha256", "plan_sha256", "code_sha256")
OUTPUT_NAMES = ("table1.md", "table2.md", "figure1.svg", "figure1-caption.md", "manifest.json")
FIT_KEY_BY_METHOD = {
    "logistic": "glm_binomial",
    "aggregate": "glm_binomial",
    "poisson_robust": "poisson_robust",
}
SHA256_HEX_RE_LEN = 64
LOG_TICKS = (0.1, 0.125, 0.2, 0.25, 0.5, 1.0, 2.0, 4.0, 5.0, 8.0, 10.0, 20.0, 50.0)


class RehearsalReportError(Exception):
    """Fail-closed presentation error (CLI exit 1)."""


def _xml_escape(text: str) -> str:
    return html.escape(str(text), quote=True)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text_fallback(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def canonical_results_sha256(payload: Mapping[str, Any]) -> str:
    """Canonical JSON sha256 excluding results_sha256. Same algorithm as analysis_contract."""
    if not isinstance(payload, dict):
        raise RehearsalReportError("results must be a JSON object")
    body = {key: value for key, value in payload.items() if key != "results_sha256"}
    if callable(canonical_dumps) and callable(sha256_text):
        try:
            return sha256_text(canonical_dumps(body))
        except (TypeError, ValueError) as exc:
            raise RehearsalReportError("results payload is not canonical-json serializable") from exc
    try:
        encoded = json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise RehearsalReportError("results payload is not canonical-json serializable") from exc
    return _sha256_text_fallback(encoded)


def format_number(value: float) -> str:
    number = float(value)
    if not math.isfinite(number):
        raise RehearsalReportError("invalid result_cells")
    if number.is_integer() and abs(number) < 1e12:
        return str(int(number))
    return format(number, ".8g")


def _abspath(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path))


def _is_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([_abspath(path), _abspath(root)]) == _abspath(root)
    except ValueError:
        return False


def _is_within_resolved(path: str, root: str) -> bool:
    try:
        return os.path.commonpath(
            [os.path.realpath(path), os.path.realpath(root)]
        ) == os.path.realpath(root)
    except ValueError:
        return False


def _is_hex_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == SHA256_HEX_RE_LEN and all(
        ch in "0123456789abcdefABCDEF" for ch in value
    )


def resolve_confined_paths(project_dir: str, results_path: str) -> Tuple[str, str, str, str]:
    """Return (project, rehearsal, results, presentation). Fail closed on escapes."""
    if not project_dir or not str(project_dir).strip():
        raise RehearsalReportError("project directory is required")
    if not results_path or not str(results_path).strip():
        raise RehearsalReportError("results path is required")
    project = _abspath(project_dir)
    if not os.path.isdir(project):
        raise RehearsalReportError("project directory is missing")
    rehearsal = os.path.join(project, REHEARSAL_DIR)
    if os.path.islink(rehearsal):
        raise RehearsalReportError("rehearsal directory is a symlink")
    if not os.path.isdir(rehearsal):
        raise RehearsalReportError("rehearsal directory is missing")
    if not _is_within_resolved(rehearsal, project):
        raise RehearsalReportError("results path is outside the rehearsal tree")

    results = results_path if os.path.isabs(results_path) else os.path.join(os.getcwd(), results_path)
    results = _abspath(results)
    if not _is_within(results, rehearsal):
        raise RehearsalReportError("results path is outside the rehearsal tree")
    if not os.path.isfile(results) and not os.path.islink(results):
        raise RehearsalReportError("results path is missing")
    if not _is_within_resolved(results, rehearsal):
        raise RehearsalReportError("results path is outside the rehearsal tree")
    if not os.path.isfile(os.path.realpath(results)):
        raise RehearsalReportError("results path is missing")

    presentation = os.path.join(rehearsal, "presentation")
    if os.path.lexists(presentation) and os.path.islink(presentation):
        raise RehearsalReportError("output directory is a symlink")
    if os.path.lexists(presentation):
        if not _is_within(presentation, rehearsal) or not _is_within_resolved(presentation, rehearsal):
            raise RehearsalReportError("output directory is outside the rehearsal tree")
        if os.path.islink(os.path.realpath(presentation)):
            raise RehearsalReportError("output directory is a symlink")
    return project, rehearsal, os.path.realpath(results), presentation


def _require_finite_number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RehearsalReportError(f"invalid {what}")
    number = float(value)
    if not math.isfinite(number):
        raise RehearsalReportError(f"non-finite {what}")
    return number


def _require_cell(cells: Mapping[str, Any], name: str) -> Dict[str, Any]:
    cell = cells.get(name)
    if not isinstance(cell, dict):
        raise RehearsalReportError("invalid result_cells")
    value = _require_finite_number(cell.get("value"), f"result_cells.{name}")
    unit = cell.get("unit")
    label = cell.get("label")
    if not isinstance(unit, str) or not unit.strip():
        raise RehearsalReportError("invalid result_cells")
    if not isinstance(label, str) or not label.strip():
        raise RehearsalReportError("invalid result_cells")
    return {
        "name": name,
        "value": value,
        "unit": unit.strip(),
        "label": label.strip(),
    }


def _optional_count_cell(cells: Mapping[str, Any], name: str) -> Optional[float]:
    if name not in cells:
        return None
    cell = cells.get(name)
    if not isinstance(cell, dict):
        raise RehearsalReportError("invalid result_cells")
    return _require_finite_number(cell.get("value"), f"result_cells.{name}")


def _load_results(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise RehearsalReportError("results are unreadable") from exc
    if not isinstance(payload, dict):
        raise RehearsalReportError("results must be a JSON object")
    return payload


def _primary_fit(model_fits: Mapping[str, Any], spec: Mapping[str, Any]) -> Tuple[Dict[str, Any], str]:
    method = spec.get("primary_method")
    preferred = FIT_KEY_BY_METHOD.get(method) if isinstance(method, str) else None
    if preferred and isinstance(model_fits.get(preferred), dict):
        return dict(model_fits[preferred]), preferred
    usable = [
        (key, dict(fit))
        for key, fit in model_fits.items()
        if isinstance(fit, dict) and fit.get("status") in {"ok", "aggregate_only"}
    ]
    if len(usable) == 1:
        return usable[0][1], usable[0][0]
    raise RehearsalReportError("model_fits does not identify a primary binary fit")


def canonical_measure(unit: Any) -> Optional[str]:
    """Map cell/spec unit spellings onto RR or OR. Unknown strings stay unmatched."""
    if not isinstance(unit, str) or not unit.strip():
        return None
    key = unit.strip().upper().replace(" ", "_")
    return MEASURE_ALIASES.get(key)


def _named_variance(value: Any) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _bootstrap_block(fit: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    for candidate in (fit.get("bootstrap"),):
        if isinstance(candidate, dict) and candidate:
            return dict(candidate)
    diag = fit.get("diagnostics")
    if isinstance(diag, dict) and isinstance(diag.get("bootstrap"), dict) and diag["bootstrap"]:
        return dict(diag["bootstrap"])
    return None


def _int_field(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or not number.is_integer():
        return None
    return int(number)


def _bootstrap_variance_text(boot: Mapping[str, Any]) -> Optional[str]:
    method = boot.get("method")
    if not isinstance(method, str) or not method.strip():
        return None
    label = method.strip().replace("_", " ")
    chunks = [f"{label} bootstrap"]
    if boot.get("refit_nuisance") is True:
        chunks.append("with nuisance refit")
    details = []
    requested = _int_field(boot.get("reps_requested"))
    if requested is not None:
        details.append(f"B={requested}")
    seed = _int_field(boot.get("seed"))
    if seed is not None:
        details.append(f"seed={seed}")
    success = _int_field(boot.get("success"))
    if success is not None:
        details.append(f"success={success}")
    failure = _int_field(boot.get("failure"))
    if failure is not None:
        details.append(f"failure={failure}")
    text = " ".join(chunks)
    if details:
        text = f"{text} ({', '.join(details)})"
    return text


def variance_from_fit(fit: Mapping[str, Any]) -> str:
    """Report the variance actually named on the fit. Do not assume HC0 or sandwich."""
    named = _named_variance(fit.get("variance_method"))
    if named:
        return named
    diag = fit.get("diagnostics")
    if isinstance(diag, dict):
        named = _named_variance(diag.get("variance_method"))
        if named:
            return named
    boot = _bootstrap_block(fit)
    if boot is not None:
        derived = _bootstrap_variance_text(boot)
        if derived:
            return derived
    method = fit.get("method")
    method_text = method.strip() if isinstance(method, str) and method.strip() else ""
    ci_method = fit.get("ci_method")
    if method_text:
        upper = method_text.upper()
        if "HC0" in upper or "HC1" in upper or "HC2" in upper or "HC3" in upper:
            return method_text
        if "SANDWICH" in upper or "ROBUST" in upper:
            return method_text
    if ci_method == "woolf_log":
        if method_text:
            return f"{method_text}; Woolf log-method 95% CI"
        return "Woolf log-method 95% CI"
    if method_text:
        return method_text
    return "not reported in model_fits"


def _group_profile(table1: Mapping[str, Any]) -> List[Dict[str, Any]]:
    exposure = table1.get("exposure")
    if isinstance(exposure, dict):
        by_group = exposure.get("by_group")
        if isinstance(by_group, list) and by_group:
            rows = []
            for item in by_group:
                if not isinstance(item, dict):
                    continue
                name = item.get("group")
                n = item.get("n")
                if not isinstance(name, str) or not isinstance(n, (int, float)) or isinstance(n, bool):
                    continue
                rows.append({
                    "group": name,
                    "n": float(n),
                    "events": item.get("n_event"),
                    "non_events": item.get("n_non_event"),
                    "missing_outcome": item.get("n_missing_outcome"),
                })
            if rows:
                return rows
    required = ("exposed", "unexposed", "events_exposed", "events_unexposed")
    if not all(key in table1 for key in required):
        raise RehearsalReportError("table1 does not report available group counts")
    rows = []
    for group, n_key, ev_key in (
        ("exposed", "exposed", "events_exposed"),
        ("unexposed", "unexposed", "events_unexposed"),
    ):
        n = _require_finite_number(table1.get(n_key), f"table1.{n_key}")
        events = _require_finite_number(table1.get(ev_key), f"table1.{ev_key}")
        if n < 0 or events < 0 or events > n:
            raise RehearsalReportError("invalid table1 counts")
        rows.append({
            "group": group,
            "n": n,
            "events": events,
            "non_events": n - events,
            "missing_outcome": None,
            "non_events_assume_no_missing": True,
        })
    return rows


def _missing_covariate_note(spec: Mapping[str, Any], table1: Mapping[str, Any]) -> str:
    covariates = spec.get("covariates")
    names = [str(item) for item in covariates] if isinstance(covariates, list) else []
    names = [item for item in names if item]
    missing_fields = table1.get("missing_fields")
    missing_bits: List[str] = []
    if isinstance(missing_fields, list):
        for item in missing_fields:
            if not isinstance(item, dict):
                continue
            field = item.get("field")
            n_missing = item.get("n_missing")
            if field in names and isinstance(n_missing, (int, float)) and not isinstance(n_missing, bool):
                missing_bits.append(f"{field}: {format_number(float(n_missing))} missing")
    if not names:
        return (
            "No model covariates are listed on analysis_spec. "
            "Baseline covariate distributions are not fabricated."
        )
    listed = ", ".join(names)
    extra = ""
    if missing_bits:
        extra = " Available missingness in this profile: " + "; ".join(missing_bits) + "."
    return (
        f"Selected model covariates: {listed}. "
        "Their baseline distributions are not in this available profile and are not fabricated. "
        "The fitted model may add study-specific baseline covariates separately from this profile."
        + extra
    )


def validate_results(payload: Mapping[str, Any]) -> Dict[str, Any]:
    if payload.get("source") != "rehearsal":
        raise RehearsalReportError("results source is not rehearsal")
    if payload.get("execution_status") != "complete":
        raise RehearsalReportError("execution_status is not complete")
    watermark = payload.get("watermark")
    if watermark != WATERMARK:
        raise RehearsalReportError("rehearsal watermark is missing")

    spec = payload.get("analysis_spec")
    if not isinstance(spec, dict):
        raise RehearsalReportError("analysis_spec is missing")
    estimand = spec.get("estimand") if isinstance(spec.get("estimand"), dict) else {}
    table1 = payload.get("table1")
    if not isinstance(table1, dict) or not table1:
        raise RehearsalReportError("table1 is missing")
    model_fits = payload.get("model_fits")
    if not isinstance(model_fits, dict) or not model_fits:
        raise RehearsalReportError("model_fits is missing")
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict):
        raise RehearsalReportError("provenance is incomplete")

    cells_raw = payload.get("result_cells")
    if not isinstance(cells_raw, dict):
        raise RehearsalReportError("invalid result_cells")
    for name in REQUIRED_PRIMARY_CELLS + ("n_total",):
        cell = cells_raw.get(name)
        if not isinstance(cell, dict):
            raise RehearsalReportError("invalid result_cells")
        raw_value = cell.get("value")
        if isinstance(raw_value, float) and not math.isfinite(raw_value):
            raise RehearsalReportError("non-finite result_cells")
    primary = {name: _require_cell(cells_raw, name) for name in REQUIRED_PRIMARY_CELLS}
    canonicals = [canonical_measure(primary[name]["unit"]) for name in REQUIRED_PRIMARY_CELLS]
    if len(set(canonicals)) != 1:
        raise RehearsalReportError("CI units mismatch")
    measure = canonicals[0]
    if measure is None or measure not in SUPPORTED_MEASURES:
        raise RehearsalReportError("unsupported outcome measure")
    spec_measure = estimand.get("measure")
    if isinstance(spec_measure, str) and spec_measure.strip():
        spec_canon = canonical_measure(spec_measure)
        if spec_canon != measure:
            raise RehearsalReportError("CI units mismatch")

    estimate = primary["primary_estimate"]["value"]
    ci_lower = primary["primary_ci_lower"]["value"]
    ci_upper = primary["primary_ci_upper"]["value"]
    if ci_lower > ci_upper:
        raise RehearsalReportError("reversed CI")
    if min(estimate, ci_lower, ci_upper) <= 0:
        raise RehearsalReportError("invalid result_cells")

    stored_hash = payload.get("results_sha256")
    if not isinstance(stored_hash, str) or not stored_hash:
        raise RehearsalReportError("results_sha256 is missing")
    computed = canonical_results_sha256(payload)
    if stored_hash.lower() != computed.lower():
        raise RehearsalReportError("results_sha256 does not match canonical payload hash")

    for key in REQUIRED_PROVENANCE_KEYS:
        if key not in provenance:
            raise RehearsalReportError("provenance is incomplete")
    run_id = provenance.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise RehearsalReportError("provenance is incomplete")
    for digest_key in ("plan_sha256", "code_sha256"):
        if not _is_hex_sha256(provenance.get(digest_key)):
            raise RehearsalReportError("provenance is incomplete")
    data_digest = provenance.get("data_sha256")
    if not _is_hex_sha256(data_digest):
        raise RehearsalReportError("provenance is incomplete")

    n_total = _require_cell(cells_raw, "n_total")
    n_analyzed = _optional_count_cell(cells_raw, "n_analyzed")
    n_excluded = _optional_count_cell(cells_raw, "n_excluded")
    if n_analyzed is None:
        n_analyzed = provenance.get("n_analyzed")
        if n_analyzed is not None:
            n_analyzed = _require_finite_number(n_analyzed, "n_analyzed")
    if n_excluded is None:
        n_excluded = provenance.get("n_excluded")
        if n_excluded is not None:
            n_excluded = _require_finite_number(n_excluded, "n_excluded")

    fit, fit_key = _primary_fit(model_fits, spec)
    groups = _group_profile(table1)
    covariates = spec.get("covariates") if isinstance(spec.get("covariates"), list) else []
    adjusted = fit.get("adjusted_for") if isinstance(fit.get("adjusted_for"), list) else covariates
    selected = [str(item) for item in (adjusted or covariates) if str(item).strip()]
    exposure = estimand.get("exposure_var") if isinstance(estimand.get("exposure_var"), str) else "exposed"
    comparator = estimand.get("comparator") if isinstance(estimand.get("comparator"), str) else "unexposed"

    return {
        "payload": dict(payload),
        "watermark": WATERMARK,
        "results_sha256": computed,
        "run_id": run_id.strip(),
        "measure": measure,
        "estimate": estimate,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "cells": primary,
        "n_total": n_total["value"],
        "n_analyzed": n_analyzed,
        "n_excluded": n_excluded,
        "groups": groups,
        "table1": table1,
        "spec": spec,
        "fit": fit,
        "fit_key": fit_key,
        "variance": variance_from_fit(fit),
        "covariates": selected,
        "exposure": exposure,
        "comparator": comparator,
        "missing_covariate_note": _missing_covariate_note(spec, table1),
        "provenance": provenance,
    }


def _risk_cell(n: Optional[float], events: Optional[float]) -> str:
    if not isinstance(n, (int, float)) or not isinstance(events, (int, float)):
        return "not reported"
    if isinstance(n, bool) or isinstance(events, bool):
        return "not reported"
    if n <= 0:
        return "undefined"
    return f"{format_number(events)}/{format_number(n)} ({format_number(events / n)})"


def _count_cell(value: Any, *, assumed: bool = False) -> str:
    if value is None:
        return "not reported"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "not reported"
    text = format_number(float(value))
    if assumed:
        return f"{text} (N − events; missing outcome not reported)"
    return text


def render_table1(model: Mapping[str, Any]) -> str:
    lines = [
        "# Available analysis profile (not a complete baseline table)",
        "",
        "Group N, events, non-events, risks, and missing-outcome from the rehearsal extract. "
        "This is not a complete baseline description. "
        "The fitted model may add study-specific baseline covariates separately from this profile.",
        "",
        f"Watermark: {model['watermark']}",
        "",
        "| Group | N | Events | Non-events | Risk | Missing outcome |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    for row in model["groups"]:
        assumed = bool(row.get("non_events_assume_no_missing")) and row.get("missing_outcome") is None
        lines.append(
            "| {group} | {n} | {events} | {non_events} | {risk} | {missing} |".format(
                group=row["group"],
                n=_count_cell(row.get("n")),
                events=_count_cell(row.get("events")),
                non_events=_count_cell(row.get("non_events"), assumed=assumed),
                risk=_risk_cell(row.get("n"), row.get("events")),
                missing=_count_cell(row.get("missing_outcome")),
            )
        )
    lines.extend(["", model["missing_covariate_note"], ""])
    return "\n".join(lines)


def _reference_direction(measure: str, exposure: str, comparator: str) -> str:
    if measure == "OR":
        relation = "higher odds of the outcome"
    else:
        relation = "higher risk of the outcome"
    return (
        f"{measure} > 1 indicates {relation} in {exposure} relative to the {comparator} reference"
    )


def _n_line(value: Optional[float]) -> str:
    if value is None:
        return "not reported"
    return format_number(value)


def render_table2(model: Mapping[str, Any]) -> str:
    measure = model["measure"]
    estimate = format_number(model["estimate"])
    lo = format_number(model["ci_lower"])
    hi = format_number(model["ci_upper"])
    covariates = ", ".join(model["covariates"]) if model["covariates"] else "(none selected)"
    cell_names = ", ".join(REQUIRED_PRIMARY_CELLS)
    lines = [
        "# Primary rehearsal effect (binary)",
        "",
        f"Watermark: {model['watermark']}",
        "",
        "| Item | Value |",
        "| --- | --- |",
        f"| Primary measure | {measure} |",
        f"| Estimate | {estimate} |",
        f"| 95% CI | {lo} to {hi} |",
        f"| Reference direction | {_reference_direction(measure, model['exposure'], model['comparator'])} |",
        f"| Selected covariates | {covariates} |",
        f"| Variance actually fitted | {model['variance']} |",
        f"| Original N | {_n_line(model['n_total'])} |",
        f"| Analyzed N | {_n_line(model['n_analyzed'])} |",
        f"| Excluded N | {_n_line(model['n_excluded'])} |",
        f"| Source cells | {cell_names} |",
        f"| Results hash | {model['results_sha256']} |",
        "",
        "No p-values, significance stars, or inferential baseline tests are reported.",
        "",
    ]
    return "\n".join(lines)


def forest_geometry(
    estimate: float,
    ci_lower: float,
    ci_upper: float,
    *,
    null: float = 1.0,
    label: str = "",
    watermark: str = WATERMARK,
) -> Dict[str, float]:
    if min(estimate, ci_lower, ci_upper, null) <= 0:
        raise RehearsalReportError("invalid result_cells")
    logs = [math.log(estimate), math.log(ci_lower), math.log(ci_upper), math.log(null)]
    dmin, dmax = min(logs), max(logs)
    span = dmax - dmin
    pad = span * 0.12 if span > 0 else 0.5
    dmin -= pad
    dmax += pad
    if dmax <= dmin:
        dmax = dmin + 1.0
    char_px = 8.0
    left = max(150.0, 16.0 + max(len(label), 1) * char_px)
    plot_width = 440.0
    right_margin = 40.0
    width = left + plot_width + right_margin
    wm_width = 20.0 + max(len(watermark), 1) * 8.6
    width = max(width, wm_width)
    height = 280.0
    point_y = 168.0

    def x_of(value: float) -> float:
        t = (math.log(value) - dmin) / (dmax - dmin)
        return left + t * plot_width

    return {
        "width": width,
        "height": height,
        "left": left,
        "plot_width": plot_width,
        "point_x": x_of(estimate),
        "ci_x0": x_of(ci_lower),
        "ci_x1": x_of(ci_upper),
        "null_x": x_of(null),
        "point_y": point_y,
        "axis_y": 220.0,
        "dmin": dmin,
        "dmax": dmax,
        "null": null,
        "estimate": estimate,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
    }


def _axis_ticks(geom: Mapping[str, float]) -> List[Tuple[float, str]]:
    ticks: List[Tuple[float, str]] = []
    dmin = float(geom["dmin"])
    dmax = float(geom["dmax"])
    left = float(geom["left"])
    plot_width = float(geom["plot_width"])
    for value in LOG_TICKS:
        z = math.log(value)
        if z < dmin or z > dmax:
            continue
        t = (z - dmin) / (dmax - dmin)
        ticks.append((left + t * plot_width, format_number(value)))
    return ticks


def render_figure_svg(model: Mapping[str, Any], geom: Mapping[str, float]) -> str:
    measure = model["measure"]
    axis_title = "Odds ratio (log scale)" if measure == "OR" else "Risk ratio (log scale)"
    label = f"{model['exposure']} vs {model['comparator']}"
    estimate = format_number(model["estimate"])
    lo = format_number(model["ci_lower"])
    hi = format_number(model["ci_upper"])
    title = "Rehearsal primary-effect forest plot (not real data)"
    desc = (
        f"{model['watermark']}. {measure} {estimate} (95% CI {lo} to {hi}) "
        f"on a log scale with null reference at 1. Results hash {model['results_sha256']}."
    )
    width = geom["width"]
    height = geom["height"]
    ticks = _axis_ticks(geom)
    tick_svg = []
    for x, tick_label in ticks:
        tick_svg.append(
            f'  <line x1="{x:.3f}" y1="{geom["axis_y"]:.3f}" x2="{x:.3f}" '
            f'y2="{geom["axis_y"] + 6:.3f}" stroke="#222" stroke-width="1"/>'
        )
        tick_svg.append(
            f'  <text x="{x:.3f}" y="{geom["axis_y"] + 20:.3f}" text-anchor="middle" '
            f'font-family="serif" font-size="11">{_xml_escape(tick_label)}</text>'
        )
    null_label_y = geom["point_y"] - 28
    ticks_joined = "\n".join(tick_svg)
    svg = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" viewBox="0 0 {width:.3f} {height:.3f}" role="img" aria-labelledby="fig-title fig-desc">
  <title id="fig-title">{_xml_escape(title)}</title>
  <desc id="fig-desc">{_xml_escape(desc)}</desc>
  <text id="watermark" x="16" y="28" font-family="serif" font-size="16" fill="#7a1010">{_xml_escape(model["watermark"])}</text>
  <text x="16" y="50" font-family="serif" font-size="12" fill="#333">{_xml_escape(axis_title)}</text>
  <line id="null-reference" x1="{geom["null_x"]:.3f}" y1="72" x2="{geom["null_x"]:.3f}" y2="{geom["axis_y"]:.3f}" stroke="#444" stroke-width="1" stroke-dasharray="4 4"/>
  <text x="{geom["null_x"]:.3f}" y="{null_label_y:.3f}" text-anchor="middle" font-family="serif" font-size="11" fill="#333">null (1)</text>
  <line id="primary-ci" data-ci-x0="{geom["ci_x0"]:.3f}" data-ci-x1="{geom["ci_x1"]:.3f}" x1="{geom["ci_x0"]:.3f}" y1="{geom["point_y"]:.3f}" x2="{geom["ci_x1"]:.3f}" y2="{geom["point_y"]:.3f}" stroke="#111" stroke-width="2"/>
  <circle id="primary-point" cx="{geom["point_x"]:.3f}" cy="{geom["point_y"]:.3f}" r="4.5" fill="#111" data-point-x="{geom["point_x"]:.3f}" data-estimate="{_xml_escape(estimate)}" data-ci-lower="{_xml_escape(lo)}" data-ci-upper="{_xml_escape(hi)}" data-null="1" data-scale="log"/>
  <text x="8" y="{geom["point_y"] + 4:.3f}" font-family="serif" font-size="12">{_xml_escape(label)}</text>
  <line x1="{geom["left"]:.3f}" y1="{geom["axis_y"]:.3f}" x2="{geom["left"] + geom["plot_width"]:.3f}" y2="{geom["axis_y"]:.3f}" stroke="#222" stroke-width="1"/>
{ticks_joined}
  <text x="{geom["left"] + geom["plot_width"] / 2:.3f}" y="{height - 18:.3f}" text-anchor="middle" font-family="serif" font-size="12">{_xml_escape(axis_title)}</text>
</svg>
'''
    return svg.replace("\r\n", "\n")


def render_caption(model: Mapping[str, Any]) -> str:
    measure = model["measure"]
    estimate = format_number(model["estimate"])
    lo = format_number(model["ci_lower"])
    hi = format_number(model["ci_upper"])
    return (
        f"Figure 1. {model['watermark']}. "
        f"Primary {measure} {estimate} (95% CI {lo} to {hi}) for "
        f"{model['exposure']} versus {model['comparator']}, log scale, null reference at 1. "
        f"Variance as fitted: {model['variance']}. "
        f"Source cells: {', '.join(REQUIRED_PRIMARY_CELLS)}. "
        f"Results hash {model['results_sha256']}. "
        "Practice presentation from rehearsal analysis; not evidence.\n"
    )


def render_manifest(
    model: Mapping[str, Any],
    geom: Mapping[str, float],
    *,
    results_path: str,
    output_dir: str,
    file_hashes: Mapping[str, str],
) -> str:
    cells = {
        name: {
            "value": model["cells"][name]["value"],
            "unit": model["cells"][name]["unit"],
            "label": model["cells"][name]["label"],
        }
        for name in REQUIRED_PRIMARY_CELLS
    }
    payload = {
        "sources": {
            "results_path": results_path,
            "source": "rehearsal",
            "watermark": model["watermark"],
            "run_id": model["run_id"],
            "results_sha256": model["results_sha256"],
            "fit_key": model["fit_key"],
            "variance": model["variance"],
        },
        "coordinates": {
            "scale": "log",
            "null": 1.0,
            "estimate": model["estimate"],
            "ci_lower": model["ci_lower"],
            "ci_upper": model["ci_upper"],
            "point_x": geom["point_x"],
            "ci_x0": geom["ci_x0"],
            "ci_x1": geom["ci_x1"],
            "null_x": geom["null_x"],
            "point_y": geom["point_y"],
            "viewBox": [0.0, 0.0, geom["width"], geom["height"]],
        },
        "cells": cells,
        "units": {name: model["cells"][name]["unit"] for name in REQUIRED_PRIMARY_CELLS},
        "hash": model["results_sha256"],
        "outputs": {
            name: {
                "path": os.path.join(output_dir, name),
                "sha256": file_hashes[name],
            }
            for name in ("table1.md", "table2.md", "figure1.svg", "figure1-caption.md")
        },
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def _atomic_write_bytes(path: str, data: bytes) -> None:
    directory = os.path.dirname(path) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".rfpres.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def write_presentation(output_dir: str, files: Mapping[str, str]) -> None:
    os.makedirs(output_dir, exist_ok=True)
    if os.path.islink(output_dir):
        raise RehearsalReportError("output directory is a symlink")
    for name in OUTPUT_NAMES:
        if name not in files:
            raise RehearsalReportError("presentation output is incomplete")
        _atomic_write_bytes(os.path.join(output_dir, name), files[name].encode("utf-8"))


def build_files(model: Mapping[str, Any], results_path: str, output_dir: str) -> Dict[str, str]:
    label = f"{model['exposure']} vs {model['comparator']}"
    geom = forest_geometry(
        model["estimate"],
        model["ci_lower"],
        model["ci_upper"],
        null=1.0,
        label=label,
        watermark=model["watermark"],
    )
    table1 = render_table1(model)
    table2 = render_table2(model)
    figure = render_figure_svg(model, geom)
    caption = render_caption(model)
    hashes = {
        "table1.md": _sha256_text_fallback(table1),
        "table2.md": _sha256_text_fallback(table2),
        "figure1.svg": _sha256_text_fallback(figure),
        "figure1-caption.md": _sha256_text_fallback(caption),
    }
    manifest = render_manifest(
        model, geom, results_path=results_path, output_dir=output_dir, file_hashes=hashes,
    )
    return {
        "table1.md": table1,
        "table2.md": table2,
        "figure1.svg": figure,
        "figure1-caption.md": caption,
        "manifest.json": manifest,
        "_geometry": json.dumps(geom),
    }


def run_presentation(project_dir: str, results_path: str) -> Dict[str, str]:
    _project, _rehearsal, results, presentation = resolve_confined_paths(project_dir, results_path)
    payload = _load_results(results)
    model = validate_results(payload)
    files = build_files(model, results, presentation)
    writable = {name: files[name] for name in OUTPUT_NAMES}
    write_presentation(presentation, writable)
    return {name: os.path.join(presentation, name) for name in OUTPUT_NAMES}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a rehearsal presentation from analysis_runner binary results",
    )
    parser.add_argument("--project-dir", required=True, help="Research project directory")
    parser.add_argument("--results-path", required=True, help="Path to rehearsal results.json")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        outputs = run_presentation(args.project_dir, args.results_path)
    except RehearsalReportError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    report = {
        "ok": True,
        "presentation_dir": os.path.dirname(outputs["table1.md"]),
        "outputs": list(OUTPUT_NAMES),
    }
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
