#!/usr/bin/env python3
"""Register reviewed external analyses without executing their code."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analysis_contract as ac
import analysis_runner as runner


EXTERNAL_KEYS = {"code_files", "test", "review", "source_results", "data_path"}


def _read_json(path: Path, what: str) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ac.AnalysisContractError(f"{what} is missing or unreadable") from None


def _project_path(project_dir: Path, raw_path: Any, what: str) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ac.AnalysisContractError(f"{what} path is required")
    candidate = Path(raw_path.strip()).expanduser()
    if ".." in candidate.parts:
        raise ac.AnalysisContractError(f"{what} path must not contain '..' or symlinks")
    if candidate.is_absolute():
        normalized = Path(os.path.abspath(str(candidate)))
    else:
        # Metadata paths are relative only to the project root, the parent of
        # research/. The research-first fallback can bind different evidence.
        normalized = Path(os.path.abspath(str(project_dir.parent / candidate)))

    current = normalized
    try:
        while True:
            if current.is_symlink():
                raise ac.AnalysisContractError(f"{what} path must not contain '..' or symlinks")
            if current.parent == current:
                break
            current = current.parent
        resolved = normalized.resolve(strict=False)
    except (OSError, RuntimeError):
        raise ac.AnalysisContractError(f"{what} path must not contain '..' or symlinks") from None
    if resolved != normalized:
        raise ac.AnalysisContractError(f"{what} path must not contain '..' or symlinks")
    return normalized


def _require_file(path: Path, what: str) -> None:
    if not path.is_file():
        raise ac.AnalysisContractError(f"{what} is missing or unreadable")


def _normalize_result_cells(raw_cells: Any) -> Dict[str, Dict[str, Any]]:
    if isinstance(raw_cells, Mapping):
        entries = list(raw_cells.items())
    elif isinstance(raw_cells, list):
        entries = [(None, value) for value in raw_cells]
    else:
        raise ac.AnalysisContractError("source_results.result_cells is invalid")

    cells: Dict[str, Dict[str, Any]] = {}
    for key, raw in entries:
        if not isinstance(raw, Mapping):
            raise ac.AnalysisContractError("source_results result cell is invalid")
        cell_id = raw.get("id", key)
        if not isinstance(cell_id, str) or not cell_id.strip():
            raise ac.AnalysisContractError("source_results result cell id is required")
        cell_id = cell_id.strip()
        if cell_id in cells:
            raise ac.AnalysisContractError("source_results has duplicate result cell ids")
        estimate = raw.get("estimate", raw.get("value"))
        value = ac.require_finite(estimate, "result cell estimate")
        label = raw.get("label")
        unit = raw.get("unit", "")
        if not isinstance(label, str) or not label.strip() or not isinstance(unit, str):
            raise ac.AnalysisContractError("source_results result cell labels are invalid")
        cell: Dict[str, Any] = {"value": value, "unit": unit, "label": label.strip()}
        if ("ci_low" in raw) != ("ci_high" in raw):
            raise ac.AnalysisContractError("source_results confidence limits must be supplied together")
        if "ci_low" in raw:
            cell["ci_low"] = ac.require_finite(raw["ci_low"], "result cell ci_low")
            cell["ci_high"] = ac.require_finite(raw["ci_high"], "result cell ci_high")
        if "n" in raw:
            n = ac.require_finite(raw["n"], "result cell n")
            if n < 0 or not n.is_integer():
                raise ac.AnalysisContractError("source_results result cell n is invalid")
            cell["n"] = int(n)
        cells[cell_id] = cell
    if not cells:
        raise ac.AnalysisContractError("source_results.result_cells is empty")
    return cells


def register_project(project_dir: str, plan_path: str) -> Tuple[Dict[str, Any], str]:
    """Validate external evidence and atomically register a standard result envelope."""
    project = Path(project_dir).expanduser().resolve()
    if not project.is_dir():
        raise ac.AnalysisContractError("project directory is missing")
    plan_file = Path(plan_path).expanduser()
    if not plan_file.is_absolute():
        cwd_candidate = plan_file.resolve()
        project_candidate = (project / plan_file).resolve()
        plan_file = cwd_candidate if cwd_candidate.is_file() else project_candidate
    else:
        plan_file = plan_file.resolve()
    _require_file(plan_file, "analysis plan")

    plan = ac.load_plan(str(plan_file))
    spec = ac.validate_plan(plan, purpose="register")
    if spec.get("engine") != "external":
        raise ac.AnalysisContractError("external_analysis.py register requires engine=external")
    metadata = plan.get("external")
    if not isinstance(metadata, Mapping) or set(metadata) != EXTERNAL_KEYS:
        raise ac.AnalysisContractError("external registration metadata is incomplete or has unknown fields")

    test = metadata.get("test")
    if not isinstance(test, Mapping) or set(test) != {"command", "summary", "passed"}:
        raise ac.AnalysisContractError("external test evidence is incomplete")
    if test.get("passed") is not True:
        raise ac.AnalysisContractError("external test.passed must be true")
    if (not isinstance(test.get("command"), str) or not test["command"].strip()
            or not isinstance(test.get("summary"), str) or not test["summary"].strip()):
        raise ac.AnalysisContractError("external test evidence is invalid")

    review = metadata.get("review")
    if not isinstance(review, Mapping) or set(review) != {"record_path", "reviewer", "verdict"}:
        raise ac.AnalysisContractError("external review evidence is incomplete")
    if review.get("verdict") not in {"pass", "pass_with_notes"}:
        raise ac.AnalysisContractError("external review verdict must be pass or pass_with_notes")
    if not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip():
        raise ac.AnalysisContractError("external reviewer is required")

    raw_code_files = metadata.get("code_files")
    if not isinstance(raw_code_files, list) or not raw_code_files:
        raise ac.AnalysisContractError("external code_files must list at least one file")
    code_paths = [_project_path(project, item, "external code file") for item in raw_code_files]
    if len(set(code_paths)) != len(code_paths):
        raise ac.AnalysisContractError("external code_files contains duplicate paths")
    for path in code_paths:
        _require_file(path, "external code file")
    code_files = [{"path": str(path), "sha256": ac.sha256_file(str(path))}
                  for path in sorted(code_paths, key=lambda value: str(value))]
    code_pairs = [[item["path"], item["sha256"]] for item in code_files]
    code_sha256 = ac.sha256_text(ac.canonical_dumps(code_pairs))

    review_path = _project_path(project, review.get("record_path"), "external review record")
    source_path = _project_path(project, metadata.get("source_results"), "external source results")
    data_path = _project_path(project, metadata.get("data_path"), "external data file")
    for path, what in ((review_path, "external review record"), (source_path, "external source results"), (data_path, "external data file")):
        _require_file(path, what)

    if runner._carries_synthetic_watermark(str(data_path)):
        raise ac.AnalysisContractError("input data carries an is_synthetic watermark")
    state, data_class = runner.validate_real_project_for_registration(str(project))

    source_results = _read_json(source_path, "external source results")
    if not isinstance(source_results, Mapping):
        raise ac.AnalysisContractError("external source results must be a JSON object")
    result_cells = _normalize_result_cells(source_results.get("result_cells"))
    primary_id = plan.get("primary_cell")
    if not isinstance(primary_id, str) or primary_id not in result_cells:
        raise ac.AnalysisContractError("external primary cell is missing")
    primary = result_cells[primary_id]
    estimate = ac.require_finite(primary.get("value"), "primary cell estimate")

    sample_n = primary.get("n")
    fit: Dict[str, Any] = {
        "status": "ok", "method": "external", "estimate": estimate,
        "effect_measure": primary.get("unit") or "estimate",
    }
    counts: Dict[str, Any] = {}
    sizes: Dict[str, Any] = {}
    if sample_n is not None:
        fit["n"] = sample_n
        counts["total"] = sample_n
        sizes = {"n_original": sample_n, "n_analyzed": sample_n, "n_excluded": 0}
    if "ci_low" in primary:
        fit["ci_lower"] = primary["ci_low"]
        fit["ci_upper"] = primary["ci_high"]
    else:
        fit["ci_available"] = False

    spec.update({
        "primary_method": plan.get("primary_method") or "external",
        "engine": "external",
        "external": dict(metadata),
        "primary_cell": primary_id,
    })
    payload = ac.build_envelope(
        source="real", sap_version="v0.1", spec=spec, fit=fit,
        counts=counts, effects={}, sample_sizes=sizes,
        data_path=str(data_path), plan_path=str(plan_file),
        result_cells=result_cells,
    )
    if sample_n is None:
        for key in ("n_total", "n_analyzed", "n_excluded"):
            payload["result_cells"].pop(key, None)
        for key in ("n_original", "n_analyzed", "n_excluded"):
            payload["provenance"].pop(key, None)
    payload["engine"] = "external"
    payload["external"] = {
        "code_files": code_files,
        "test": dict(test),
        "review": {
            "record_path": str(review_path),
            "record_sha256": ac.sha256_file(str(review_path)),
            "reviewer": review["reviewer"],
            "verdict": review["verdict"],
        },
        "source_results": {"path": str(source_path), "sha256": ac.sha256_file(str(source_path))},
    }
    payload["provenance"]["code_sha256"] = code_sha256
    payload["code_sha256"] = code_sha256
    payload["run_id"] = payload["provenance"]["run_id"]
    payload["data_sha256"] = payload["provenance"]["data_sha256"]
    payload["plan_sha256"] = payload["provenance"]["plan_sha256"]
    payload["analysis_spec"]["primary_cell"] = primary_id
    payload["analysis_spec"]["engine"] = "external"
    payload["data_class"] = data_class
    if data_class == "supplied_synthetic":
        provenance = state.get("data_provenance") if isinstance(state, dict) else None
        source_description = provenance.get("source_description") if isinstance(provenance, dict) else None
        if not isinstance(source_description, str) or not source_description.strip():
            raise ac.AnalysisContractError("supplied_synthetic state is missing data provenance source_description")
        payload["watermark"] = f"SYNTHETIC/PUBLIC DATA — provenance: {source_description.strip()}"
    ac.attach_results_sha256(payload)

    output_dir = (runner.resolve_analysis_output_dir(str(project), "real")
                  if runner.resolve_analysis_output_dir else str(project / "analysis" / "real"))
    output_path = os.path.join(output_dir, "results.json")
    runner._atomic_write_json(output_path, payload)
    return payload, output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Register externally executed analysis evidence")
    subparsers = parser.add_subparsers(dest="command", required=True)
    register_parser = subparsers.add_parser("register", help="bind reviewed external analysis evidence")
    register_parser.add_argument("--project-dir", required=True)
    register_parser.add_argument("--plan", required=True)
    args = parser.parse_args()
    try:
        payload, output_path = register_project(args.project_dir, args.plan)
    except (ac.AnalysisContractError, OSError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"External analysis registered: {output_path}")
    if payload.get("watermark"):
        print(f"*** {payload['watermark']} ***")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
