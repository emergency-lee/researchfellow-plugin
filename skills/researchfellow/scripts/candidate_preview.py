#!/usr/bin/env python3
"""Run a watermarked synthetic preview across two to four candidate plans."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import analysis_contract
import analysis_runner


WATERMARK = "NOT REAL DATA — PREVIEW"
TABLE_COLUMNS = (
    "label",
    "estimand/measure",
    "estimate",
    "95% CI",
    "N analysed",
    "execution support",
    "note",
)


def _read_plan(path: str) -> Tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    fallback_label = Path(path).stem or "candidate"
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None, fallback_label, "invalid_plan_json"
    if not isinstance(raw, dict):
        return None, fallback_label, "plan_must_be_object"

    if "label" not in raw:
        return None, fallback_label, "label_required"
    label = raw.get("label")
    if not isinstance(label, (str, int, float, bool)):
        label = fallback_label
    label = str(label)
    plan = dict(raw)
    plan.pop("label", None)
    return plan, label, None


def _cell_value(cell: Any) -> Optional[float]:
    if not isinstance(cell, Mapping):
        return None
    value = cell.get("value", cell.get("estimate"))
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _result_values(result: Mapping[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[int], str]:
    cells = result.get("result_cells") if isinstance(result.get("result_cells"), Mapping) else {}
    primary = cells.get("primary") or cells.get("primary_estimate")
    estimate = _cell_value(primary)
    lower_cell = cells.get("primary_ci_lower")
    upper_cell = cells.get("primary_ci_upper")
    lower = _cell_value(lower_cell)
    upper = _cell_value(upper_cell)
    if isinstance(primary, Mapping):
        lower = lower if lower is not None else _cell_value({"value": primary.get("ci_low")})
        upper = upper if upper is not None else _cell_value({"value": primary.get("ci_high")})

    n_value = _cell_value(cells.get("n_analyzed"))
    if n_value is None:
        n_value = _cell_value(cells.get("n_total"))
    if n_value is None:
        provenance = result.get("provenance")
        if isinstance(provenance, Mapping):
            try:
                n_value = float(provenance.get("n_analyzed") or provenance.get("n_original"))
            except (TypeError, ValueError):
                n_value = None
    n = int(n_value) if n_value is not None else None

    analysis_spec = result.get("analysis_spec")
    measure = None
    if isinstance(analysis_spec, Mapping):
        estimand = analysis_spec.get("estimand")
        if isinstance(estimand, Mapping):
            measure = estimand.get("measure")
    if not measure and isinstance(primary, Mapping):
        measure = primary.get("unit")
    return estimate, lower, upper, n, str(measure or "—")


def _safe_reason(exc: BaseException) -> str:
    if isinstance(exc, analysis_contract.AnalysisContractError):
        return str(exc) or "analysis_contract_error"
    return type(exc).__name__


def _execute_one(
    *,
    project_dir: str,
    data_path: str,
    plan_path: str,
    plan: Mapping[str, Any],
    label: str,
) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "label": label,
        "estimand_measure": "—",
        "estimate": None,
        "ci": None,
        "n_analyzed": None,
        "execution_support": "unsupported",
        "note": WATERMARK,
    }
    try:
        spec = analysis_contract.validate_plan(plan, purpose="execute")
        method = str(spec.get("primary_method", "analysis"))
        descriptive = method in analysis_contract.DESCRIPTIVE_METHODS
        dtype = analysis_runner._gee_cluster_csv_dtype(spec)
        individual_df, counts = analysis_runner._load_data(
            data_path,
            dtype=dtype,
            descriptive=descriptive,
        )
        row["estimand_measure"] = f"{method} ({spec.get('estimand', {}).get('measure') or 'descriptive'})"
        with tempfile.TemporaryDirectory(prefix="rf-preview-", dir=project_dir) as scratch:
            result = analysis_contract.execute_analysis(
                source="synthetic",
                sap_version="preview",
                spec=spec,
                plan=plan,
                individual_df=individual_df,
                counts=counts,
                data_path=data_path,
                plan_path=plan_path,
                output_dir=scratch,
                effects_fn=analysis_runner.compute_effects,
                aggregate_fn=analysis_runner.effect_from_counts,
                watermark=WATERMARK,
            )
        estimate, lower, upper, n, measure = _result_values(result)
        if measure != "—":
            row["estimand_measure"] = f"{method} ({measure})"
        row["estimate"] = estimate
        row["ci"] = {"lower": lower, "upper": upper} if lower is not None and upper is not None else None
        row["n_analyzed"] = n
        if result.get("execution_status") == "complete" and estimate is not None:
            row["execution_support"] = "supported"
            if row["ci"] is None:
                row["note"] = f"{WATERMARK}; CI unavailable"
        else:
            row["execution_support"] = "unsupported: no primary estimate"
            row["note"] = f"{WATERMARK}; no primary estimate"
    except (analysis_contract.AnalysisContractError, OSError, ValueError, TypeError) as exc:
        reason = _safe_reason(exc)
        row["execution_support"] = f"unsupported: {reason}"
        row["note"] = f"{WATERMARK}; {reason}"
    except Exception as exc:  # Never print data-bearing backend exception text.
        reason = type(exc).__name__
        row["execution_support"] = f"unsupported: {reason}"
        row["note"] = f"{WATERMARK}; {reason}"
    return row


def _markdown(rows: Sequence[Mapping[str, Any]]) -> str:
    def escape(value: Any) -> str:
        return str(value if value is not None else "—").replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(TABLE_COLUMNS) + " |",
        "| " + " | ".join("---" for _ in TABLE_COLUMNS) + " |",
    ]
    for row in rows:
        ci = row.get("ci")
        ci_text = "—"
        if isinstance(ci, Mapping):
            ci_text = f"[{ci.get('lower')}, {ci.get('upper')}]"
        values = (
            row.get("label"),
            row.get("estimand_measure"),
            row.get("estimate"),
            ci_text,
            row.get("n_analyzed"),
            row.get("execution_support"),
            row.get("note"),
        )
        lines.append("| " + " | ".join(escape(value) for value in values) + " |")
    return "\n".join(lines)


def run(project_dir: str, data_path: str, plan_paths: Sequence[str]) -> int:
    if len(plan_paths) < 2 or len(plan_paths) > 4:
        print("ERROR: provide exactly 2 to 4 --plan files.", file=sys.stderr)
        return 1
    if not analysis_runner._carries_synthetic_watermark(data_path):
        print("ERROR: candidate preview requires an in-band is_synthetic watermark.", file=sys.stderr)
        return 1

    rows: List[Dict[str, Any]] = []
    for path in plan_paths:
        plan, label, read_error = _read_plan(path)
        if read_error:
            rows.append({
                "label": label,
                "estimand_measure": "—",
                "estimate": None,
                "ci": None,
                "n_analyzed": None,
                "execution_support": f"unsupported: {read_error}",
                "note": f"{WATERMARK}; {read_error}",
            })
            continue
        assert plan is not None
        rows.append(_execute_one(
            project_dir=project_dir,
            data_path=data_path,
            plan_path=path,
            plan=plan,
            label=label,
        ))

    payload = {
        "watermark": WATERMARK,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rows": rows,
    }
    output_path = os.path.join(project_dir, "08_dry_run", "candidate_preview.json")
    analysis_runner._atomic_write_json(output_path, payload)
    print(WATERMARK)
    print(_markdown(rows))
    return 0 if any(row["execution_support"] == "supported" for row in rows) else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Preview candidate plans on synthetic data")
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--data-path", required=True)
    parser.add_argument("--plan", action="append", default=[], dest="plans")
    args = parser.parse_args(argv)
    return run(args.project_dir, args.data_path, args.plans)


if __name__ == "__main__":
    raise SystemExit(main())
