#!/usr/bin/env python3
"""Declare, execute, and position a pre-declared analysis specification grid."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import analysis_contract
import analysis_runner
import state_tool
from rf_paths import resolve_state_path


MAX_SPECS = 32
RESULTS_NAME = "spec-grid-results.json"
GRID_NAME = "spec-grid.json"
SYNTHETIC_WATERMARK = "NOT REAL DATA — SYNTHETIC SPEC GRID"
AUDIT_TRAIL_NOTE = "The audit trail is append-only by convention, not tamper-proof."


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("invalid_json_number")))


def _absolute_input_path(path: str, project_dir: str) -> str:
    if os.path.isabs(path):
        return path
    candidate = os.path.abspath(path)
    if os.path.exists(candidate):
        return candidate
    return os.path.abspath(os.path.join(project_dir, path))


def _analysis_dir(project_dir: str) -> str:
    return os.path.join(project_dir, "10_analysis")


def _grid_path(project_dir: str) -> str:
    return os.path.join(_analysis_dir(project_dir), GRID_NAME)


def _results_path(project_dir: str) -> str:
    return os.path.join(_analysis_dir(project_dir), RESULTS_NAME)


def _has_results_file(project_dir: str) -> bool:
    result_dir = os.path.join(_analysis_dir(project_dir), "real_results")
    if not os.path.isdir(result_dir):
        return False
    for root, _dirs, files in os.walk(result_dir):
        if any(name.lower().startswith("result") for name in files):
            return True
    return False


def _state_registers_real_results(project_dir: str) -> bool:
    state_path = resolve_state_path(project_dir)
    if not os.path.exists(state_path):
        return False
    state = state_tool.load_state(project_dir)
    if not isinstance(state, dict):
        raise ValueError("state_unreadable")
    artifacts = state.get("artifacts")
    return isinstance(artifacts, Mapping) and "real_results" in artifacts


def _declaration_blocked(project_dir: str) -> bool:
    if _has_results_file(project_dir) or state_tool._first_existing_file(project_dir, "real_results") is not None:
        return True
    return _state_registers_real_results(project_dir)


def _append_jsonl(path: str, record: Mapping[str, Any]) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    prefix = ""
    if os.path.isfile(path) and os.path.getsize(path):
        with open(path, "rb") as handle:
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                prefix = "\n"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(prefix + json.dumps(record, ensure_ascii=False) + "\n")


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    events.append(value)
    except (OSError, UnicodeError):
        pass
    return events


def _parse_timestamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _latest_grid_declaration(project_dir: str) -> Optional[Dict[str, Any]]:
    latest = None
    for event in _read_jsonl(os.path.join(project_dir, ".system", "audit.jsonl")):
        if event.get("event") == "SPEC_GRID_DECLARED":
            latest = event
    return latest


def _real_result_times(project_dir: str) -> List[datetime]:
    times: List[datetime] = []
    state = state_tool.load_state(project_dir)
    artifacts = state.get("artifacts") if isinstance(state, dict) else None
    real_results = artifacts.get("real_results") if isinstance(artifacts, dict) else None
    verified_at = real_results.get("verified_at") if isinstance(real_results, dict) else None
    parsed_verified = _parse_timestamp(verified_at)
    if parsed_verified is not None:
        times.append(parsed_verified)
    for event in _read_jsonl(os.path.join(project_dir, ".system", "audit.jsonl")):
        if event.get("event") != "ARTIFACT_CREATED":
            continue
        details = event.get("details") if isinstance(event.get("details"), dict) else {}
        if details.get("artifact") != "real_results" and details.get("artifact_key") != "real_results":
            continue
        event_time = _parse_timestamp(event.get("timestamp"))
        if event_time is not None:
            times.append(event_time)
    results_path = state_tool._first_existing_file(project_dir, "real_results")
    if results_path is not None:
        try:
            times.append(datetime.fromtimestamp(os.path.getmtime(results_path), tz=timezone.utc))
        except OSError:
            pass
    return times


def _verify_audited_declaration(project_dir: str, grid: Mapping[str, Any]) -> bool:
    event = _latest_grid_declaration(project_dir)
    if event is None:
        print(
            f"ERROR: no SPEC_GRID_DECLARED audit event. {AUDIT_TRAIL_NOTE}",
            file=sys.stderr,
        )
        return False
    details = event.get("details") if isinstance(event, dict) else None
    audited_hash = details.get("grid_sha256") if isinstance(details, dict) else None
    if audited_hash != grid.get("grid_sha256"):
        print(
            f"ERROR: spec-grid hash does not match the latest SPEC_GRID_DECLARED audit event. {AUDIT_TRAIL_NOTE}",
            file=sys.stderr,
        )
        return False

    try:
        result_times = _real_result_times(project_dir)
        results_exist = _declaration_blocked(project_dir)
    except (OSError, TypeError, ValueError):
        print(f"ERROR: cannot determine whether real results or their time exist. {AUDIT_TRAIL_NOTE}", file=sys.stderr)
        return False
    if results_exist and not result_times:
        print(f"ERROR: real results exist but no result time can be determined. {AUDIT_TRAIL_NOTE}", file=sys.stderr)
        return False
    if result_times:
        declared_at = _parse_timestamp(event.get("timestamp"))
        if declared_at is None or any(declared_at >= result_time for result_time in result_times):
            print(
                f"ERROR: SPEC_GRID_DECLARED audit event is not earlier than all real result times. {AUDIT_TRAIL_NOTE}",
                file=sys.stderr,
            )
            return False
    return True


def _validate_grid_input(raw: Any) -> Tuple[str, Dict[str, List[Any]], Dict[str, Any]]:
    if not isinstance(raw, dict):
        raise ValueError("grid_must_be_object")
    base_plan_path = raw.get("base_plan")
    dimensions = raw.get("dimensions")
    primary = raw.get("primary")
    if not isinstance(base_plan_path, str) or not base_plan_path:
        raise ValueError("base_plan_path_required")
    if not isinstance(dimensions, dict) or not all(isinstance(key, str) for key in dimensions):
        raise ValueError("dimensions_must_be_object")
    if not isinstance(primary, dict) or not all(isinstance(key, str) for key in primary):
        raise ValueError("primary_must_be_object")
    if set(primary) != set(dimensions):
        raise ValueError("primary_must_select_every_dimension")
    normalized: Dict[str, List[Any]] = {}
    for key in sorted(dimensions):
        values = dimensions[key]
        if not isinstance(values, list) or not values:
            raise ValueError(f"dimension_values_required:{key}")
        canonical_values = [_canonical_json(value) for value in values]
        if len(set(canonical_values)) != len(canonical_values):
            raise ValueError(f"duplicate_dimension_value:{key}")
        normalized[key] = values
        if _canonical_json(primary[key]) not in canonical_values:
            raise ValueError(f"primary_value_not_declared:{key}")
    return base_plan_path, normalized, primary


def _expanded_specs(
    base_plan: Mapping[str, Any],
    dimensions: Mapping[str, Sequence[Any]],
    primary: Mapping[str, Any],
) -> Tuple[List[Dict[str, Any]], str, List[Tuple[str, str]]]:
    keys = sorted(dimensions)
    value_lists = [dimensions[key] for key in keys]
    assignments_iter = itertools.product(*value_lists) if keys else [()]
    specs: List[Dict[str, Any]] = []
    primary_key: Optional[str] = None
    invalid: List[Tuple[str, str]] = []
    for values in assignments_iter:
        assignments = {key: value for key, value in zip(keys, values)}
        spec_key = _canonical_json(assignments)
        plan = dict(base_plan)
        for key, value in assignments.items():
            plan[key] = value
        plan.pop("label", None)
        is_primary = all(
            _canonical_json(assignments.get(key)) == _canonical_json(value)
            for key, value in primary.items()
        )
        if is_primary:
            primary_key = spec_key
        try:
            analysis_contract.validate_plan(plan, purpose="execute")
        except (analysis_contract.AnalysisContractError, TypeError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, analysis_contract.AnalysisContractError) else type(exc).__name__
            invalid.append((spec_key, reason))
            continue
        specs.append({
            "key": spec_key,
            "assignments": assignments,
            "plan": plan,
            "primary": is_primary,
        })
    return specs, primary_key or "", invalid


def declare(project_dir: str, grid_arg: str) -> int:
    try:
        if _declaration_blocked(project_dir):
            print("ERROR: specification grid must be declared before real results exist.", file=sys.stderr)
            return 2
    except (OSError, ValueError, TypeError):
        print("ERROR: cannot verify state registration for real results.", file=sys.stderr)
        return 1

    grid_path = _absolute_input_path(grid_arg, project_dir)
    try:
        raw_grid = _read_json(grid_path)
        base_plan_path, dimensions, primary = _validate_grid_input(raw_grid)
        count = math.prod(len(values) for values in dimensions.values()) if dimensions else 1
        if count > MAX_SPECS:
            print(f"ERROR: specification grid exceeds the {MAX_SPECS}-spec cap ({count}).", file=sys.stderr)
            return 1
        if count < 1:
            print("ERROR: specification grid must contain at least one spec.", file=sys.stderr)
            return 1
        resolved_base_path = _absolute_input_path(base_plan_path, project_dir)
        base_plan = _read_json(resolved_base_path)
        if not isinstance(base_plan, dict):
            print("ERROR: base plan must be a JSON object.", file=sys.stderr)
            return 1
        base_plan = dict(base_plan)
        base_plan.pop("label", None)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
        print("ERROR: invalid grid or base plan input.", file=sys.stderr)
        return 1

    specs, primary_key, invalid = _expanded_specs(base_plan, dimensions, primary)
    if invalid:
        print("ERROR: invalid specification(s):", file=sys.stderr)
        for key, reason in invalid:
            print(f"- {key}: {reason}", file=sys.stderr)
        return 1
    if not primary_key or not any(spec["key"] == primary_key for spec in specs):
        print("ERROR: primary assignment does not identify a valid spec.", file=sys.stderr)
        return 1

    payload: Dict[str, Any] = {
        "declared_at": datetime.now(timezone.utc).isoformat(),
        "base_plan_path": os.path.abspath(resolved_base_path),
        "dimensions": dimensions,
        "primary": primary,
        "primary_spec_key": primary_key,
        "specifications": specs,
    }
    payload["grid_sha256"] = _sha256_json(payload)
    output_path = _grid_path(project_dir)
    analysis_runner._atomic_write_json(output_path, payload)
    try:
        _append_jsonl(os.path.join(project_dir, ".system", "audit.jsonl"), {
            "timestamp": payload["declared_at"],
            "event": "SPEC_GRID_DECLARED",
            "details": {"grid_sha256": payload["grid_sha256"]},
        })
    except OSError:
        print("ERROR: could not append SPEC_GRID_DECLARED audit event.", file=sys.stderr)
        return 1
    print(f"Declared {len(specs)} specifications. grid_sha256={payload['grid_sha256']}")
    return 0


def _load_declared_grid(project_dir: str) -> Optional[Dict[str, Any]]:
    path = _grid_path(project_dir)
    try:
        payload = _read_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        print("ERROR: declared spec grid is missing or unreadable.", file=sys.stderr)
        return None
    if not isinstance(payload, dict):
        print("ERROR: declared spec grid must be an object.", file=sys.stderr)
        return None
    recorded_hash = payload.get("grid_sha256")
    body = {key: value for key, value in payload.items() if key != "grid_sha256"}
    if not isinstance(recorded_hash, str) or _sha256_json(body) != recorded_hash:
        print("ERROR: spec-grid.json changed after declaration (grid_sha256 mismatch).", file=sys.stderr)
        return None
    if not isinstance(payload.get("specifications"), list):
        print("ERROR: declared spec grid has an invalid specifications list.", file=sys.stderr)
        return None
    return payload


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _cell_number(value: Any) -> Optional[float]:
    if not isinstance(value, Mapping):
        return None
    return _finite_number(value.get("value", value.get("estimate")))


def _extract_result(result: Mapping[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[int], str]:
    cells = result.get("result_cells") if isinstance(result.get("result_cells"), Mapping) else {}
    primary = cells.get("primary") or cells.get("primary_estimate")
    estimate = _cell_number(primary)
    lower = _cell_number(cells.get("primary_ci_lower"))
    upper = _cell_number(cells.get("primary_ci_upper"))
    if isinstance(primary, Mapping):
        lower = lower if lower is not None else _finite_number(primary.get("ci_low"))
        upper = upper if upper is not None else _finite_number(primary.get("ci_high"))
    n = _cell_number(cells.get("n_analyzed"))
    if n is None:
        n = _cell_number(cells.get("n_total"))
    provenance = result.get("provenance")
    if n is None and isinstance(provenance, Mapping):
        n = _finite_number(provenance.get("n_analyzed") or provenance.get("n_original"))
    measure = "—"
    analysis_spec = result.get("analysis_spec")
    if isinstance(analysis_spec, Mapping):
        estimand = analysis_spec.get("estimand")
        if isinstance(estimand, Mapping) and estimand.get("measure"):
            measure = str(estimand["measure"])
    if measure == "—" and isinstance(primary, Mapping) and primary.get("unit"):
        measure = str(primary["unit"])
    return estimate, lower, upper, int(n) if n is not None else None, measure


def _failure_reason(exc: BaseException) -> str:
    if isinstance(exc, analysis_contract.AnalysisContractError):
        return str(exc) or "analysis_contract_error"
    return type(exc).__name__


def _real_data_context(project_dir: str, data_path: str) -> Tuple[Optional[dict], str]:
    if analysis_runner._carries_synthetic_watermark(data_path):
        raise analysis_contract.AnalysisContractError("real mode refuses an is_synthetic input")
    # This stable runner helper applies check_real_data_gates, data_class,
    # provenance, legacy gate handling, and the runner's QC-file check.
    return analysis_runner.validate_real_project_for_registration(project_dir)


def _run_one(
    *,
    project_dir: str,
    data_path: str,
    mode: str,
    grid: Mapping[str, Any],
    declared: Mapping[str, Any],
    state: Optional[Mapping[str, Any]],
    data_class: str,
    scratch_dir: str,
) -> Dict[str, Any]:
    key = declared.get("key")
    assignments = declared.get("assignments")
    plan = declared.get("plan")
    row: Dict[str, Any] = {
        "spec_key": key,
        "assignments": assignments,
        "estimate": None,
        "ci": None,
        "n_analyzed": None,
        "measure": "—",
        "status": "failed",
    }
    if not isinstance(plan, dict):
        row["status"] = "failed:invalid_declared_plan"
        return row
    try:
        plan = dict(plan)
        plan.pop("label", None)
        spec = analysis_contract.validate_plan(plan, purpose="execute")
        descriptive = spec.get("primary_method") in analysis_contract.DESCRIPTIVE_METHODS
        individual_df, counts = analysis_runner._load_data(
            data_path,
            dtype=analysis_runner._gee_cluster_csv_dtype(spec),
            descriptive=descriptive,
        )
        watermark = None
        if mode == "synthetic":
            watermark = SYNTHETIC_WATERMARK
        result = analysis_contract.execute_analysis(
            source=mode,
            sap_version="spec-grid",
            spec=spec,
            plan=plan,
            individual_df=individual_df,
            counts=counts,
            data_path=data_path,
            plan_path=None,
            output_dir=scratch_dir,
            effects_fn=analysis_runner.compute_effects,
            aggregate_fn=analysis_runner.effect_from_counts,
            watermark=watermark,
        )
        if mode == "real":
            result["data_class"] = data_class
            if data_class == "supplied_synthetic":
                provenance = state.get("data_provenance") if isinstance(state, Mapping) else None
                source_description = provenance.get("source_description") if isinstance(provenance, Mapping) else None
                if isinstance(source_description, str) and source_description.strip():
                    result["watermark"] = f"SYNTHETIC/PUBLIC DATA — provenance: {source_description.strip()}"
            analysis_contract.attach_results_sha256(result)
        estimate, lower, upper, n, measure = _extract_result(result)
        row.update({
            "estimate": estimate,
            "ci": {"lower": lower, "upper": upper} if lower is not None and upper is not None else None,
            "n_analyzed": n,
            "measure": measure,
            "status": "complete" if result.get("execution_status") == "complete" else "failed:incomplete",
        })
        if mode == "synthetic":
            row["watermark"] = SYNTHETIC_WATERMARK
    except (analysis_contract.AnalysisContractError, OSError, TypeError, ValueError) as exc:
        row["status"] = f"failed:{_failure_reason(exc)}"
    except Exception as exc:
        row["status"] = f"failed:{type(exc).__name__}"
    return row


def run(project_dir: str, data_path: str, mode: str = "real") -> int:
    if _latest_grid_declaration(project_dir) is None:
        print(
            f"ERROR: no SPEC_GRID_DECLARED audit event. {AUDIT_TRAIL_NOTE}",
            file=sys.stderr,
        )
        return 2
    grid = _load_declared_grid(project_dir)
    if grid is None:
        return 1
    if not _verify_audited_declaration(project_dir, grid):
        return 2

    state: Optional[dict] = None
    data_class = "real"
    if mode == "real":
        try:
            state, data_class = _real_data_context(project_dir, data_path)
        except (analysis_contract.AnalysisContractError, OSError, TypeError, ValueError) as exc:
            print(f"ERROR: real analysis gate check failed ({_failure_reason(exc)}).", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"ERROR: real analysis gate check failed ({type(exc).__name__}).", file=sys.stderr)
            return 1
    elif mode == "synthetic":
        if not analysis_runner._carries_synthetic_watermark(data_path):
            print("ERROR: synthetic mode requires an in-band is_synthetic watermark.", file=sys.stderr)
            return 1
    else:
        print("ERROR: mode must be real or synthetic.", file=sys.stderr)
        return 1

    os.makedirs(project_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".spec-grid-run-", dir=project_dir) as scratch:
        rows = [
            _run_one(
                project_dir=project_dir,
                data_path=data_path,
                mode=mode,
                grid=grid,
                declared=declared,
                state=state,
                data_class=data_class,
                scratch_dir=scratch,
            )
            for declared in grid["specifications"]
        ]

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "grid_sha256": grid["grid_sha256"],
        "rows": rows,
    }
    analysis_runner._atomic_write_json(_results_path(project_dir), output)
    print(f"Ran {len(rows)} specifications ({sum(row['status'] == 'complete' for row in rows)} complete).")
    return 0 if any(row["status"] == "complete" for row in rows) else 1


def _null_value(measure: str) -> float:
    normalized = measure.strip().upper()
    if normalized in {"OR", "RR", "HR"}:
        return 1.0
    return 0.0


def _median(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def position(project_dir: str) -> int:
    grid = _load_declared_grid(project_dir)
    if grid is None:
        return 1
    try:
        results = _read_json(_results_path(project_dir))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        print("ERROR: spec-grid-results.json is missing or unreadable.", file=sys.stderr)
        return 1
    if not isinstance(results, dict) or results.get("grid_sha256") != grid.get("grid_sha256"):
        print("ERROR: results do not match the current declared grid.", file=sys.stderr)
        return 1
    rows = results.get("rows")
    if not isinstance(rows, list):
        print("ERROR: spec-grid-results.json has an invalid rows list.", file=sys.stderr)
        return 1

    estimable = [
        row for row in rows
        if isinstance(row, dict)
        and row.get("status") == "complete"
        and _finite_number(row.get("estimate")) is not None
    ]
    estimable.sort(key=lambda row: (_finite_number(row["estimate"]), str(row.get("spec_key", ""))))
    values = [_finite_number(row["estimate"]) for row in estimable]
    numeric_values = [value for value in values if value is not None]
    primary_key = grid.get("primary_spec_key")
    primary = next((row for row in estimable if row.get("spec_key") == primary_key), None)
    primary_rank = next(
        (index for index, row in enumerate(estimable, start=1) if row.get("spec_key") == primary_key),
        None,
    )
    excluded = 0
    for row in estimable:
        ci = row.get("ci")
        measure = str(row.get("measure") or "—")
        if isinstance(ci, Mapping):
            lo = _finite_number(ci.get("lower"))
            hi = _finite_number(ci.get("upper"))
            null = _null_value(measure)
            if lo is not None and hi is not None and (lo > null or hi < null):
                excluded += 1

    if primary is None:
        primary_text = "not estimable"
        rank_text = "not ranked"
    else:
        estimate = _finite_number(primary["estimate"])
        primary_text = f"{estimate:.6g} {primary.get('measure', '')}".rstrip()
        rank_text = f"{primary_rank} of {len(estimable)} (ascending estimate)"
    minimum = min(numeric_values) if numeric_values else None
    maximum = max(numeric_values) if numeric_values else None
    median = _median(numeric_values)
    summary = (
        f"Primary spec ranks {rank_text}; estimable estimates span "
        f"{minimum if minimum is not None else '—'} to {maximum if maximum is not None else '—'}, "
        f"with {excluded} of {len(estimable)} confidence intervals excluding the null."
    )
    print("# Specification grid position")
    print(f"- Primary estimate: {primary_text}")
    print(f"- Rank: {rank_text}")
    print(
        f"- Min / median / max: "
        f"{minimum if minimum is not None else '—'} / "
        f"{median if median is not None else '—'} / "
        f"{maximum if maximum is not None else '—'}"
    )
    print(f"- Confidence intervals excluding the null: {excluded} of {len(estimable)}")
    print(f"- {summary}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Declare and compare a pre-specified analysis grid")
    subparsers = parser.add_subparsers(dest="command", required=True)

    declare_parser = subparsers.add_parser("declare")
    declare_parser.add_argument("--project-dir", required=True)
    declare_parser.add_argument("--grid", required=True)

    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--project-dir", required=True)
    run_parser.add_argument("--data-path", required=True)
    run_parser.add_argument("--mode", choices=("real", "synthetic"), default="real")

    position_parser = subparsers.add_parser("position")
    position_parser.add_argument("--project-dir", required=True)

    args = parser.parse_args(argv)
    if args.command == "declare":
        return declare(args.project_dir, args.grid)
    if args.command == "run":
        return run(args.project_dir, args.data_path, args.mode)
    return position(args.project_dir)


if __name__ == "__main__":
    raise SystemExit(main())
