"""0.8.0 data-class, transition warning, and external-result judge coverage."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import state_tool

STATE_TOOL = "state_tool.py"
ROOT = Path(__file__).resolve().parents[1]
HARD_GATES = ("gate.feasibility", "gate.protocol", "gate.qc")
_UNSET = object()


def _approved_state(*, data_class=_UNSET, provenance=True, mismatch=None):
    gates = {
        gate: {
            "status": "approved",
            "type": "hard",
            "retroactive": False,
            "data_class": "real",
        }
        for gate in HARD_GATES
    }
    if mismatch:
        gates[mismatch]["data_class"] = "supplied_synthetic"
    state = {
        "schema_version": 3,
        "steps": {},
        "artifacts": {
            "sap": {"validity": "valid"},
            "qc_report": {"validity": "valid"},
        },
        "gates": gates,
    }
    if data_class is not _UNSET:
        state["data_class"] = data_class
    if provenance:
        state["data_provenance"] = {
            "source_description": "researcher-provided dataset",
            "attested_at": "2026-09-24T10:00:00+09:00",
            "attested_by": "user",
        }
    return state


def _write_project(root: Path, state: dict, *, layout="v3") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    state_path = root / ".system" / "state.json" if layout == "v3" else root / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    (root / "qc-report.json").write_text(json.dumps({"has_critical": False}), encoding="utf-8")
    return root


def _cli_json(run_script, root: Path, *args: str):
    proc = run_script(STATE_TOOL, *args, "--project-dir", str(root))
    return proc, json.loads(proc.stdout)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_sha256(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_project_template_declares_undetermined_data_class_and_provenance():
    template = json.loads(
        (ROOT / "skills" / "researchfellow" / "templates" / "project-init.json").read_text(encoding="utf-8")
    )
    assert template["data_class"] is None
    assert template["data_provenance"] is None


def test_validate_always_emits_warnings_even_when_state_is_missing(run_script, tmp_path):
    proc, report = _cli_json(run_script, tmp_path, "validate")
    assert proc.returncode == 1
    assert report["warnings"] == []


def test_generated_fake_in_main_state_is_a_validate_violation(tmp_path):
    state = _approved_state(data_class="generated_fake")
    report, code = state_tool.do_validate(state, str(tmp_path))
    assert code == 1
    assert any(v["invariant"] == "generated_fake_in_main_state" for v in report["violations"])
    ok, missing = state_tool.check_real_data_gates(state, str(tmp_path))
    assert (ok, missing) == (False, ["state_integrity"])


def test_nonblocking_validate_warnings_do_not_close_real_data_gates(tmp_path):
    state = _approved_state(data_class="real")
    state["steps"] = {"4": {"status": "completed"}}
    root = _write_project(tmp_path, state)
    report, code = state_tool.do_validate(state, str(root))
    assert code == 0
    assert report["warnings"]
    assert state_tool.check_real_data_gates(state, str(root)) == (True, [])


@pytest.mark.parametrize("provenance", [
    None,
    {"attested_by": "host", "attested_at": "2026-09-24T10:00:00Z"},
    {"attested_by": "user"},
], ids=["missing", "wrong-attester", "missing-time"])
def test_validate_warns_when_data_class_is_unattested_without_changing_exit(tmp_path, provenance):
    state = _approved_state(data_class="real", provenance=False)
    if provenance is not None:
        state["data_provenance"] = provenance

    report, code = state_tool.do_validate(state, str(tmp_path))

    assert code == 0
    assert any(warning["code"] == "data_class_unattested" for warning in report["warnings"])


def test_gate_data_class_mismatch_blocks_check_gate_check_and_can_enter(run_script, tmp_path):
    state = _approved_state(data_class="real", mismatch="gate.qc")
    root = _write_project(tmp_path, state)

    ok, missing = state_tool.check_real_data_gates(state, str(root))
    assert ok is False
    assert "gate.qc" in missing

    gate_proc, gate_report = _cli_json(run_script, root, "gate-check", "--for", "real-analysis")
    assert gate_proc.returncode == 2
    assert gate_report["ok"] is False
    assert "gate.qc" in gate_report["missing"]
    assert {tuple(p.values()) for p in gate_report["gate_problems"]} == {
        ("gate.qc", "gate_data_class_mismatch")
    }

    enter_proc, enter_report = _cli_json(run_script, root, "can-enter", "--step", "10")
    assert enter_proc.returncode == 2
    assert enter_report["allowed"] is False
    assert "gate.qc" in enter_report["missing_hard_gates"]
    assert enter_report["gate_problems"] == [
        {"gate": "gate.qc", "reason": "gate_data_class_mismatch"}
    ]


@pytest.mark.parametrize(
    "provenance",
    [
        None,
        {"attested_at": "2026-09-24T10:00:00Z"},
        {"source_description": "researcher-provided dataset"},
        {"source_description": " ", "attested_at": "2026-09-24T10:00:00Z"},
    ],
    ids=["absent", "missing-source", "missing-attestation", "blank-source"],
)
def test_missing_data_provenance_makes_approved_hard_gates_unapproved(run_script, tmp_path, provenance):
    state = _approved_state(data_class="real", provenance=False)
    if provenance is not None:
        state["data_provenance"] = provenance
    root = _write_project(tmp_path, state)
    ok, missing = state_tool.check_real_data_gates(state, str(root))
    assert ok is False
    assert missing == list(HARD_GATES)

    proc, report = _cli_json(run_script, root, "gate-check", "--for", "real-analysis")
    assert proc.returncode == 2
    assert report["missing"] == list(HARD_GATES)
    assert report["gate_problems"] == [
        {"gate": gate, "reason": "provenance_missing"} for gate in HARD_GATES
    ]


def test_can_enter_real_analysis_checks_forward_carried_hard_gate_classes(run_script, tmp_path):
    state = _approved_state(data_class="real", mismatch="gate.feasibility")
    root = _write_project(tmp_path, state)
    proc, report = _cli_json(run_script, root, "can-enter", "--step", "10")
    assert proc.returncode == 2
    assert report["allowed"] is False
    assert report["missing_hard_gates"] == ["gate.feasibility"]
    assert report["gate_problems"] == [
        {"gate": "gate.feasibility", "reason": "gate_data_class_mismatch"}
    ]


@pytest.mark.parametrize("data_class", [_UNSET, None], ids=["absent", "null"])
def test_legacy_data_class_gate_behavior_and_report_shape_are_unchanged(run_script, tmp_path, data_class):
    kwargs = {} if data_class is _UNSET else {"data_class": data_class}
    state = _approved_state(**kwargs)
    root = _write_project(tmp_path, state)

    assert state_tool.check_real_data_gates(state, str(root)) == (True, [])
    proc, report = _cli_json(run_script, root, "gate-check", "--for", "real-analysis")
    assert proc.returncode == 0
    assert report == {"for": "real-analysis", "schema": "v3", "ok": True, "missing": []}
    assert "gate_problems" not in report

    enter_proc, enter_report = _cli_json(run_script, root, "can-enter", "--step", "10")
    assert enter_proc.returncode == 0
    assert enter_report["allowed"] is True
    assert "gate_problems" not in enter_report


def test_results_data_class_mismatch_is_invalid_but_missing_legacy_class_is_accepted(run_script, tmp_path):
    results_dir = tmp_path / "analysis" / "real"
    results_dir.mkdir(parents=True)
    payload = {
        "source": "real",
        "table1": {"exposed": 3, "unexposed": 5},
        "model_fits": {"glm_binomial": {"status": "aggregate_only"}},
    }
    result_path = results_dir / "results.json"
    result_path.write_text(json.dumps(payload), encoding="utf-8")
    state_path = tmp_path / ".system" / "state.json"
    state_path.parent.mkdir()
    state_path.write_text(json.dumps({"schema_version": 3, "data_class": "real"}), encoding="utf-8")

    assert state_tool.judge_real_results_report(str(tmp_path))["status"] == state_tool.BINDING_LEGACY_COUNT_ONLY
    payload["data_class"] = "supplied_synthetic"
    result_path.write_text(json.dumps(payload), encoding="utf-8")
    report = state_tool.judge_real_results_report(str(tmp_path))
    assert report["status"] == state_tool.BINDING_FAILED
    assert report["reason"] == "data_class_mismatch"
    enter_proc, enter_report = _cli_json(run_script, tmp_path, "can-enter", "--step", "11")
    assert enter_proc.returncode == 2
    assert enter_report["result_binding"]["reason"] == "data_class_mismatch"


def _write_transition_project(root: Path, audit_records: list[dict], decisions: list[dict] | None = None, *, state=None):
    state = state or {"schema_version": 3, "steps": {}, "artifacts": {}, "gates": {}}
    _write_project(root, state)
    system = root / ".system"
    audit = "not-json\n" + "\n".join(json.dumps(record) for record in audit_records) + "\n"
    (system / "audit.jsonl").write_text(audit, encoding="utf-8")
    decision_text = "not-json\n" + "\n".join(json.dumps(record) for record in (decisions or [])) + "\n"
    (system / "decisions.jsonl").write_text(decision_text, encoding="utf-8")
    return state


def test_validate_emits_transition_artifact_summary_and_synthetic_watermark_warnings(run_script, tmp_path):
    start_lines = ["draft line\n"] * 20 + ["SYNTHETIC/PUBLIC DATA\n"]
    audit_records = [
        {"timestamp": "2025-12-31T23:55:00Z", "event": "STEP_STARTED", "step": 1, "details": {}},
        {"timestamp": "2026-01-01T00:00:00Z", "event": "STEP_COMPLETED", "step": 4, "details": {}},
        {"timestamp": "2026-01-01T00:02:00Z", "event": "STEP_STARTED", "step": 5, "details": {}},
    ]
    state = {
        "schema_version": 3,
        "data_class": "supplied_synthetic",
        "steps": {"4": {"status": "completed"}},
        "artifacts": {},
        "gates": {},
    }
    _write_transition_project(tmp_path, audit_records, state=state)
    manuscript = tmp_path / "11_manuscript" / "manuscript.md"
    manuscript.parent.mkdir()
    manuscript.write_text("".join(start_lines), encoding="utf-8")

    proc, report = _cli_json(run_script, tmp_path, "validate")
    assert proc.returncode == 0
    assert report["violations"] == []
    codes = {warning["code"] for warning in report["warnings"]}
    assert codes == {
        "transition_unconfirmed",
        "completed_step_missing_artifact",
        "completed_step_missing_summary",
        "synthetic_watermark_missing",
        "data_class_unattested",
    }
    transition = next(w for w in report["warnings"] if w["code"] == "transition_unconfirmed")
    assert (transition["from_step"], transition["to_step"], transition["started_at"]) == (
        4, 5, "2026-01-01T00:02:00Z"
    )


def test_rehearsal_checkpoint_warning_requires_analysis_file_and_missing_checkpoint(tmp_path):
    state = {"schema_version": 3, "steps": {}, "artifacts": {}, "gates": {}, "rehearsal": {"active": True}}
    state_path = tmp_path / ".system" / "state.json"
    state_path.parent.mkdir()
    state_path.write_text(json.dumps(state), encoding="utf-8")
    analysis = tmp_path / "rehearsal" / "analysis"
    analysis.mkdir(parents=True)
    (analysis / "results.json").write_text("{}", encoding="utf-8")

    report, code = state_tool.do_validate(state, str(tmp_path))
    assert code == 0
    assert [w["code"] for w in report["warnings"]] == ["rehearsal_checkpoint_missing"]


@pytest.mark.parametrize("confirmation", ["event", "continuous_run"])
def test_transition_warning_is_suppressed_by_confirmation_or_covering_decision(tmp_path, confirmation):
    audit = [
        {"timestamp": "2025-12-31T23:55:00Z", "event": "STEP_STARTED", "step": 1, "details": {}},
        {"timestamp": "2026-01-01T00:00:00Z", "event": "STEP_COMPLETED", "step": 4, "details": {}},
    ]
    decisions = []
    if confirmation == "event":
        audit.append({
            "timestamp": "2026-01-01T00:01:00Z",
            "event": "STEP_TRANSITION_CONFIRMED",
            "step": 5,
            "details": {"from_step": 4, "to_step": 5, "via": "question"},
        })
    else:
        decisions.append({
            "id": "d-0001",
            "at": "2026-01-01T02:01:00+02:00",
            "field": "continuous_run",
            "chosen": "through_step:5",
        })
    audit.append({"timestamp": "2026-01-01T00:02:00Z", "event": "STEP_STARTED", "step": 5, "details": {}})
    state = {"schema_version": 3, "steps": {}, "artifacts": {}, "gates": {}}
    _write_transition_project(tmp_path, audit, decisions, state=state)

    report, code = state_tool.do_validate(state, str(tmp_path))
    assert code == 0
    assert "transition_unconfirmed" not in {w["code"] for w in report["warnings"]}


def test_latest_continuous_run_replaces_previous_scope_and_imported_step_is_exempt(tmp_path):
    audit = [
        {"timestamp": "2025-12-31T23:55:00Z", "event": "STEP_STARTED", "step": 1, "details": {}},
        {"timestamp": "2026-01-01T00:00:00Z", "event": "STEP_COMPLETED", "step": 4, "details": {}},
        {"timestamp": "2026-01-01T00:03:00Z", "event": "STEP_STARTED", "step": 5, "details": {}},
        {"timestamp": "2026-01-01T00:00:00Z", "event": "STEP_COMPLETED", "step": 4, "details": {}},
        {"timestamp": "2026-01-01T00:03:00Z", "event": "STEP_STARTED", "step": 6, "details": {}},
    ]
    decisions = [
        {"at": "2025-12-31T19:00:00-05:00", "field": "continuous_run", "chosen": "through_step:8"},
        {"at": "2026-01-01T00:01:00Z", "field": "continuous_run", "chosen": "through_step:4"},
    ]
    state = {"schema_version": 3, "steps": {"6": {"status": "imported"}}, "artifacts": {}, "gates": {}}
    _write_transition_project(tmp_path, audit, decisions, state=state)

    warnings = state_tool._transition_warnings(state, str(tmp_path))
    assert len(warnings) == 1
    assert warnings[0]["to_step"] == 5


def test_reverse_filled_step_entry_is_transition_exempt(tmp_path):
    audit = [
        {"timestamp": "2025-12-31T23:55:00Z", "event": "STEP_STARTED", "step": 1, "details": {}},
        {"timestamp": "2026-01-01T00:00:00Z", "event": "STEP_COMPLETED", "step": 4, "details": {}},
        {
            "timestamp": "2026-01-01T00:01:00Z",
            "event": "ARTIFACT_REVERSE_FILLED",
            "step": 5,
            "details": {"produced_by_step": 5},
        },
        {"timestamp": "2026-01-01T00:02:00Z", "event": "STEP_STARTED", "step": 5, "details": {}},
    ]
    state = {"schema_version": 3, "steps": {}, "artifacts": {}, "gates": {}}
    _write_transition_project(tmp_path, audit, state=state)
    assert state_tool._transition_warnings(state, str(tmp_path)) == []


def test_first_step_started_is_transition_exempt_even_after_earlier_completion(tmp_path):
    audit = [
        {"timestamp": "2026-01-01T00:00:00Z", "event": "STEP_COMPLETED", "step": 4, "details": {}},
        {"timestamp": "2026-01-01T00:02:00Z", "event": "STEP_STARTED", "step": 5, "details": {}},
    ]
    state = {"schema_version": 3, "steps": {}, "artifacts": {}, "gates": {}}
    _write_transition_project(tmp_path, audit, state=state)
    assert state_tool._transition_warnings(state, str(tmp_path)) == []


def _external_project(root: Path):
    research = root / "research"
    (research / ".system").mkdir(parents=True)
    (research / ".system" / "state.json").write_text(
        json.dumps({"schema_version": 3, "data_class": "real"}), encoding="utf-8"
    )
    (research / "00_materials").mkdir()
    data_path = research / "00_materials" / "data.csv"
    data_path.write_text("x,y\n0,1\n", encoding="utf-8")

    analysis_dir = research / "10_analysis"
    analysis_dir.mkdir()
    plan_path = analysis_dir / "analysis-plan.json"
    plan_path.write_text(json.dumps({"engine": "external", "external": {}}), encoding="utf-8")

    external_dir = root / "analysis"
    (external_dir / "out").mkdir(parents=True)
    code_paths = [external_dir / "kitagawa.py", external_dir / "tables.py"]
    for index, path in enumerate(code_paths):
        path.write_text(f"# external analysis {index}\n", encoding="utf-8")
    review_path = external_dir / "REVIEW.md"
    review_path.write_text("Independent review passed.\n", encoding="utf-8")
    source_results_path = external_dir / "out" / "results.json"
    cells = {
        "primary_estimate": {"id": "primary_estimate", "label": "RD", "estimate": 0.1},
        "primary_ci_lower": {"id": "primary_ci_lower", "label": "lower", "estimate": -0.1},
        "primary_ci_upper": {"id": "primary_ci_upper", "label": "upper", "estimate": 0.3},
        "n_total": {"id": "n_total", "label": "N", "estimate": 20},
    }
    source_results_path.write_text(json.dumps({"result_cells": cells}), encoding="utf-8")

    code_files = [{"path": f"analysis/{path.name}", "sha256": _sha256(path)} for path in code_paths]
    code_pairs = sorted([[entry["path"], entry["sha256"]] for entry in code_files])
    payload = {
        "source": "real",
        "execution_status": "complete",
        "provenance": {
            "run_id": "external-run-1",
            "data_sha256": _sha256(data_path),
            "plan_sha256": _sha256(plan_path),
            "code_sha256": _canonical_sha256(code_pairs),
            "data_path": "00_materials/data.csv",
            "plan_path": "10_analysis/analysis-plan.json",
        },
        "analysis_spec": {"primary_method": "external"},
        "result_cells": {
            "primary_estimate": {"value": 0.1},
            "primary_ci_lower": {"value": -0.1},
            "primary_ci_upper": {"value": 0.3},
            "n_total": {"value": 20},
        },
        "engine": "external",
        "external": {
            "code_files": code_files,
            "test": {"command": "pytest", "summary": "1 passed", "passed": True},
            "review": {
                "record_path": "analysis/REVIEW.md",
                "record_sha256": _sha256(review_path),
                "reviewer": "independent session",
                "verdict": "pass",
            },
            "source_results": {
                "path": "analysis/out/results.json",
                "sha256": _sha256(source_results_path),
            },
        },
    }
    payload["results_sha256"] = _canonical_sha256(payload)
    result_path = research / "analysis" / "real" / "results.json"
    result_path.parent.mkdir(parents=True)
    result_path.write_text(json.dumps(payload), encoding="utf-8")
    return research, code_paths, review_path, source_results_path, result_path, payload


def test_external_analysis_evidence_is_accepted_when_hashes_match(tmp_path):
    research, _codes, _review, _source, _results, _payload = _external_project(tmp_path)
    report = state_tool.judge_real_results_report(str(research))
    assert report["status"] == state_tool.BINDING_PLAN_BOUND
    assert report["reason"] is None


def test_external_data_hash_never_falls_back_to_same_basename(tmp_path):
    research, _codes, _review, _source, result_path, payload = _external_project(tmp_path)
    payload["provenance"]["data_path"] = str(tmp_path / "missing" / "data.csv")
    payload["results_sha256"] = _canonical_sha256({
        key: value for key, value in payload.items() if key != "results_sha256"
    })
    result_path.write_text(json.dumps(payload), encoding="utf-8")

    report = state_tool.judge_real_results_report(str(research))

    assert report["status"] == state_tool.BINDING_FAILED
    assert report["reason"] == "data_not_checked"


def test_external_analysis_evidence_paths_may_be_absolute(tmp_path):
    research, code_paths, review_path, source_path, result_path, payload = _external_project(tmp_path)
    payload["external"]["code_files"][0]["path"] = str(code_paths[0])
    payload["external"]["review"]["record_path"] = str(review_path)
    payload["external"]["source_results"]["path"] = str(source_path)
    code_pairs = sorted([
        [entry["path"], entry["sha256"]]
        for entry in payload["external"]["code_files"]
    ])
    payload["provenance"]["code_sha256"] = _canonical_sha256(code_pairs)
    payload["results_sha256"] = _canonical_sha256({k: v for k, v in payload.items() if k != "results_sha256"})
    result_path.write_text(json.dumps(payload), encoding="utf-8")

    report = state_tool.judge_real_results_report(str(research))
    assert report["status"] == state_tool.BINDING_PLAN_BOUND


@pytest.mark.parametrize("evidence", ["code_0", "code_1", "review", "source_results"])
def test_external_analysis_is_stale_when_any_evidence_hash_changes(tmp_path, evidence):
    research, code_paths, review_path, source_path, _results, _payload = _external_project(tmp_path)
    changed = code_paths[int(evidence[-1])] if evidence.startswith("code_") else {
        "review": review_path,
        "source_results": source_path,
    }[evidence]
    changed.write_text(changed.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")

    report = state_tool.judge_real_results_report(str(research))
    assert report["status"] == "stale"
    assert report["reason"] == "external_hash_mismatch"


@pytest.mark.parametrize(
    "change,expected_reason",
    [("test", "external_test_failed"), ("review", "external_review_not_approved")],
)
def test_external_analysis_requires_successful_test_and_approved_review(tmp_path, change, expected_reason):
    research, _codes, _review, _source, result_path, payload = _external_project(tmp_path)
    if change == "test":
        payload["external"]["test"]["passed"] = False
    else:
        payload["external"]["review"]["verdict"] = "reject"
    payload["results_sha256"] = _canonical_sha256({k: v for k, v in payload.items() if k != "results_sha256"})
    result_path.write_text(json.dumps(payload), encoding="utf-8")

    report = state_tool.judge_real_results_report(str(research))
    assert report["status"] == state_tool.BINDING_FAILED
    assert report["reason"] == expected_reason
