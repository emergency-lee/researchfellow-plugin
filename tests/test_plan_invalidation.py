"""Plan/assessment DAG registration, hash binding, and read-only invalidation."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

import rf_paths
import state_tool

A_CONTRACT_PATH = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "researchfellow"
    / "scripts"
    / "analysis_contract.py"
)

STATE = "state_tool.py"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _canonical_results_sha256(payload: dict) -> str:
    body = {key: value for key, value in payload.items() if key != "results_sha256"}
    encoded = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _primary_cells(estimate=1.2, lo=0.8, hi=1.8, n=20.0):
    return {
        "primary_estimate": {"value": estimate, "unit": "OR", "label": "primary_estimate"},
        "primary_ci_lower": {"value": lo, "unit": "OR", "label": "primary_ci_lower"},
        "primary_ci_upper": {"value": hi, "unit": "OR", "label": "primary_ci_upper"},
        "n_total": {"value": n, "unit": "count", "label": "n_total"},
    }


def _snapshot(root: Path) -> dict:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            files[str(path.relative_to(root))] = path.read_bytes()
    return files


def _approved_v2(tmp_path, fixtures_dir, *, qc=True, has_critical=False):
    src = fixtures_dir / "state" / "v2_gates_approved" / "state.json"
    (tmp_path / "state.json").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    if qc:
        (tmp_path / "qc-report.json").write_text(
            json.dumps({"has_critical": has_critical}), encoding="utf-8"
        )
    return tmp_path


def _v3_project(tmp_path, *, artifacts=None, gates=None, qc=True, has_critical=False):
    system = tmp_path / ".system"
    system.mkdir()
    state = {
        "schema_version": 3,
        "project_name": "plan-invalidation",
        "execution_mode": "real_data",
        "steps": {
            "6": {"status": "completed", "name": "SAP"},
            "9": {"status": "completed", "name": "Data Prep & QC"},
            "10": {"status": "completed", "name": "Real Analysis"},
        },
        "artifacts": artifacts or {},
        "gates": gates or {
            "gate.feasibility": {"status": "approved", "type": "hard", "retroactive": False},
            "gate.protocol": {"status": "approved", "type": "hard", "retroactive": False},
            "gate.qc": {"status": "approved", "type": "hard", "retroactive": False},
        },
    }
    (system / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (system / "audit.jsonl").write_text("", encoding="utf-8")
    if qc:
        qc_dir = tmp_path / "09_data_qc"
        qc_dir.mkdir(exist_ok=True)
        (qc_dir / "qc-report.json").write_text(
            json.dumps({"has_critical": has_critical}), encoding="utf-8"
        )
    return tmp_path


def _write_plan(project: Path, plan: dict) -> Path:
    path = project / "10_analysis" / "analysis-plan.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return path


def _write_results(project: Path, payload: dict) -> Path:
    path = project / "10_analysis" / "real_results" / "results.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _write_extract(project: Path, name="extract.csv", text="exposed,event\n1,1\n0,0\n") -> Path:
    path = project / name
    path.write_text(text, encoding="utf-8")
    return path


def _plan_bound_payload(plan_path: Path, data_path=None, data_rel=None, **extra) -> dict:
    provenance = {
        "run_id": "run-1",
        "plan_sha256": _sha256_file(plan_path),
        "code_sha256": "a" * 64,
        "software": "test",
        "plan_path": "10_analysis/analysis-plan.json",
    }
    if data_path is not None:
        provenance["data_sha256"] = _sha256_file(data_path)
        provenance["data_path"] = data_rel or data_path.name
    else:
        provenance["data_sha256"] = "b" * 64
    payload = {
        "source": "real",
        "execution_status": "complete",
        "provenance": provenance,
        "analysis_spec": {"primary_method": "logistic"},
        "result_cells": _primary_cells(),
    }
    extra_prov = extra.pop("provenance", None)
    payload.update(extra)
    if extra_prov:
        payload["provenance"].update(extra_prov)
    payload["results_sha256"] = _canonical_results_sha256(payload)
    return payload


def _manuscript_artifacts(**extra):
    artifacts = {
        "protocol": {"validity": "valid"},
        "sap": {"validity": "valid"},
        "qc_report": {"validity": "valid"},
        "analysis_plan": {"validity": "valid", "path": "10_analysis/analysis-plan.json"},
        "real_results": {"validity": "valid", "path": "10_analysis/real_results/results.json"},
    }
    artifacts.update(extra)
    return artifacts


# ---------------------------------------------------------------------------
# Registration / DAG
# ---------------------------------------------------------------------------

def test_analysis_plan_and_knowledge_assessment_are_registered():
    assert state_tool.ARTIFACT_PRODUCED_BY["knowledge_assessment"] == 6
    assert state_tool.ARTIFACT_PRODUCED_BY["analysis_plan"] == 10
    assert "knowledge_assessment" in rf_paths.ARTIFACT_DIRS
    assert rf_paths.ARTIFACT_DIRS["knowledge_assessment"] == "06_sap"
    assert rf_paths.ARTIFACT_DIRS["analysis_plan"] == "10_analysis"
    assert "knowledge_assessment" in state_tool.DAG[6]["produces"]
    assert "analysis_plan" in state_tool.DAG[10]["produces"]
    assert "knowledge_assessment" in state_tool.DAG[10]["rec"]
    assert "analysis_plan" in state_tool.DAG[11]["rec"]
    assert "analysis_plan" not in state_tool.DAG[10]["req"]
    assert "knowledge_assessment" not in state_tool.DAG[10]["req"]
    assert state_tool.REAL_DATA_GATES == ["gate.feasibility", "gate.protocol", "gate.qc"]
    hard = {gate for gate, kind in state_tool.GATE_TYPE.items() if kind == "hard"}
    assert hard == set(state_tool.REAL_DATA_GATES)


def test_cascade_from_plan_and_assessment_hits_scientific_downstream_not_shells():
    for source in ("analysis_plan", "knowledge_assessment"):
        downstream = set(state_tool.INVALIDATION_ADJACENCY[source])
        assert "real_results" in downstream
        assert "manuscript" in downstream
        assert "checklist" in downstream
        assert "submission_package" in downstream
        assert "shells" not in downstream
        assert "synthetic_results" not in downstream
    assert "analysis_plan" in state_tool.INVALIDATION_ADJACENCY["sap"]
    assert "knowledge_assessment" in state_tool.INVALIDATION_ADJACENCY["sap"]
    assert "analysis_plan" in state_tool.INVALIDATION_ADJACENCY["protocol"]


# ---------------------------------------------------------------------------
# Legacy projects without a plan stay enterable
# ---------------------------------------------------------------------------

def test_legacy_project_without_plan_can_enter_real_analysis(run_script, tmp_path, fixtures_dir):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=True, has_critical=False)
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "10")
    assert enter.returncode == 0, enter.stdout
    report = json.loads(enter.stdout)
    assert report["allowed"] is True
    assert "analysis_plan" not in report["missing_artifacts"]


def test_legacy_count_only_results_do_not_claim_plan_bound(run_script, tmp_path, fixtures_dir):
    artifacts = {
        "idea": {"validity": "valid"},
        "variables": {"validity": "valid"},
        "protocol": {"validity": "valid"},
        "sap": {"validity": "valid"},
        "qc_report": {"validity": "valid"},
        "real_results": {
            "validity": "valid",
            "path": "10_analysis/real_results/results.json",
        },
    }
    proj = _v3_project(tmp_path, artifacts=artifacts, has_critical=False)
    payload = json.loads(
        (fixtures_dir / "plan_invalidation" / "legacy_count_only_results.json").read_text(encoding="utf-8")
    )
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_LEGACY_COUNT_ONLY
    assert reason is None
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 0, enter.stdout
    report = json.loads(enter.stdout)
    assert report["allowed"] is True
    assert any("legacy count-only" in warning for warning in report["warnings"])
    assert any("plan-bound" in warning for warning in report["warnings"])


def test_v1_legacy_schema_still_validates(run_script, fixtures_dir):
    proc = run_script(STATE, "validate", "--project-dir", str(fixtures_dir / "state" / "v1_legacy"))
    assert proc.returncode == 0, proc.stdout
    assert json.loads(proc.stdout)["schema"] == "v1"


def test_v2_without_new_artifacts_still_validates(run_script, fixtures_dir):
    proc = run_script(STATE, "validate", "--project-dir", str(fixtures_dir / "state" / "v2_clean"))
    assert proc.returncode == 0, proc.stdout
    assert json.loads(proc.stdout)["schema"] == "v2"


# ---------------------------------------------------------------------------
# Hash binding / failed evidence
# ---------------------------------------------------------------------------

def test_plan_bound_matching_hashes_are_valid(run_script, tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic", "covariates": ["age"]})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    _write_results(proj, payload)
    report = state_tool.judge_real_results_report(str(proj))
    assert report["status"] == state_tool.BINDING_PLAN_BOUND, report
    assert report["data_check"] == "checked"
    assert report["plan_check"] == "checked"
    assert report["hash_algorithms"]["plan"] == "sha256_file"
    assert report["manuscript_ready"] is True
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 0, enter.stdout
    assert json.loads(enter.stdout)["allowed"] is True


def test_stale_plan_hash_rejects_result_claim(run_script, tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    _write_results(proj, payload)
    plan.write_text(json.dumps({"primary_method": "cox_ph"}), encoding="utf-8")
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "stale_plan_hash"
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2, enter.stdout
    assert "real_results" in json.loads(enter.stdout)["missing_artifacts"]


def test_tampered_primary_cells_reject(run_script, tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    payload["result_cells"]["primary_estimate"]["value"] = 99.0
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "tampered_results"
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2


def test_failed_execution_status_not_valid_by_file_existence(run_script, tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    payload["execution_status"] = "failed"
    payload["results_sha256"] = _canonical_results_sha256(payload)
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "failed_execution_status"
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2
    assert "real_results" in json.loads(enter.stdout)["missing_artifacts"]


def test_malformed_new_contract_is_not_green(run_script, tmp_path, fixtures_dir):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    payload = json.loads(
        (fixtures_dir / "plan_invalidation" / "malformed_new_contract_results.json").read_text(encoding="utf-8")
    )
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "incomplete_new_contract"
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2


def test_unsupported_plan_cannot_bind_results(run_script, tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "gcomp", "support_status": "unsupported"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "unsupported_plan"


def test_stale_data_hash_rejects_when_local_data_present(tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj, text="exposed,event\n1,1\n")
    payload = _plan_bound_payload(plan, data)
    _write_results(proj, payload)
    data.write_text("exposed,event\n1,0\n", encoding="utf-8")
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "stale_data_hash"


def test_analysis_contract_import_deferred_when_absent(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "analysis_contract", None)
    assert state_tool._try_analysis_contract() is None
    payload = {"execution_status": "complete", "provenance": {}}
    assert state_tool._canonical_results_sha256(payload)


# ---------------------------------------------------------------------------
# Cascade CLI + read-only
# ---------------------------------------------------------------------------

def test_changed_plan_cascade_cli_and_read_only(run_script, tmp_path, fixtures_dir):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=True, has_critical=False)
    before = _snapshot(proj)
    proc = run_script(STATE, "cascade", "--project-dir", str(proj), "--changed", "analysis_plan")
    assert proc.returncode == 0, proc.stdout
    report = json.loads(proc.stdout)
    assert report["action"] == "invalidate"
    assert report["writes"] is False
    assert report["changed"] == "analysis_plan"
    assert report["invalidate_artifacts"][0] == "real_results"
    assert "manuscript" in report["invalidate_artifacts"]
    assert "shells" not in report["invalidate_artifacts"]
    assert 10 in report["reset_steps"]
    assert "gate.results" in report["reset_gates"]
    assert _snapshot(proj) == before


def test_changed_assessment_cascade_includes_plan(run_script, tmp_path, fixtures_dir):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=True, has_critical=False)
    proc = run_script(STATE, "cascade", "--project-dir", str(proj), "--changed", "knowledge_assessment")
    assert proc.returncode == 0, proc.stdout
    report = json.loads(proc.stdout)
    assert "analysis_plan" in report["invalidate_artifacts"]
    assert "real_results" in report["invalidate_artifacts"]
    assert report["writes"] is False


def test_validate_can_enter_gate_check_are_byte_identical(run_script, tmp_path, fixtures_dir):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=True, has_critical=False)
    before = _snapshot(proj)
    for args in (
        ["validate", "--project-dir", str(proj)],
        ["can-enter", "--project-dir", str(proj), "--step", "10"],
        ["gate-check", "--project-dir", str(proj), "--for", "real-analysis"],
        ["cascade", "--project-dir", str(proj), "--changed", "sap"],
    ):
        proc = run_script(STATE, *args)
        assert proc.returncode in (0, 2), proc.stdout
        assert _snapshot(proj) == before


# ---------------------------------------------------------------------------
# Strict QC has_critical is False (can-enter; gate-check stays file-backed)
# ---------------------------------------------------------------------------

def test_can_enter_requires_has_critical_false(run_script, tmp_path, fixtures_dir):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=True, has_critical=True)
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "10")
    assert enter.returncode == 2, enter.stdout
    assert json.loads(enter.stdout)["allowed"] is False
    assert "qc_report" in json.loads(enter.stdout)["missing_artifacts"]


def test_can_enter_passes_only_explicit_has_critical_false(run_script, tmp_path, fixtures_dir):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=True, has_critical=False)
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "10")
    assert enter.returncode == 0, enter.stdout
    assert json.loads(enter.stdout)["allowed"] is True


@pytest.mark.parametrize("payload", [{}, {"has_critical": None}, {"has_critical": 0}, {"has_critical": "false"}])
def test_can_enter_rejects_non_false_has_critical(run_script, tmp_path, fixtures_dir, payload):
    proj = _approved_v2(tmp_path, fixtures_dir, qc=False)
    (proj / "qc-report.json").write_text(json.dumps(payload), encoding="utf-8")
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "10")
    assert enter.returncode == 2
    assert "qc_report" in json.loads(enter.stdout)["missing_artifacts"]


def test_paths_resolve_v3_plan_and_assessment(tmp_path):
    (tmp_path / ".system").mkdir()
    (tmp_path / ".system" / "state.json").write_text("{}", encoding="utf-8")
    assert rf_paths.resolve_analysis_plan_path(str(tmp_path)).endswith(
        os.path.join("10_analysis", "analysis-plan.json")
    )
    assert rf_paths.resolve_knowledge_assessment_path(str(tmp_path)).endswith(
        os.path.join("06_sap", "knowledge-assessment.md")
    )


# ---------------------------------------------------------------------------
# Strict new-contract / explicit legacy (breaking vs first pass)
# execution_status "ok" is no longer a passing new-contract status; require
# "complete". Empty JSON and partial markers are not legacy count-only.
# ---------------------------------------------------------------------------

def test_empty_json_is_not_legacy(run_script, tmp_path, fixtures_dir):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    _write_results(proj, json.loads(
        (fixtures_dir / "plan_invalidation" / "empty_results.json").read_text(encoding="utf-8") or "{}"
    ))
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason in {"empty_results", "empty_or_unknown_shape"}
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2
    assert "real_results" in json.loads(enter.stdout)["missing_artifacts"]


def test_partial_marker_does_not_downgrade_to_legacy(run_script, tmp_path, fixtures_dir):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    _write_results(proj, json.loads(
        (fixtures_dir / "plan_invalidation" / "partial_marker_results.json").read_text(encoding="utf-8")
    ))
    report = state_tool.judge_real_results_report(str(proj))
    assert report["status"] == state_tool.BINDING_FAILED
    assert report["reason"] == "incomplete_new_contract"
    assert "execution_status" in report.get("missing_fields", [])
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2


def test_missing_execution_status_is_incomplete(tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    del payload["execution_status"]
    payload["results_sha256"] = _canonical_results_sha256(payload)
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "incomplete_new_contract"


def test_missing_results_hash_is_incomplete(tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    del payload["results_sha256"]
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "incomplete_new_contract"


def test_execution_status_ok_is_not_complete(tmp_path):
    """Breaking: first pass accepted ok/success; new-contract now requires complete."""
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    payload["execution_status"] = "ok"
    payload["results_sha256"] = _canonical_results_sha256(payload)
    _write_results(proj, payload)
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "execution_status_not_complete"


def test_source_rehearsal_is_not_valid_real_results(run_script, tmp_path, fixtures_dir):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    _write_results(proj, json.loads(
        (fixtures_dir / "plan_invalidation" / "rehearsal_results.json").read_text(encoding="utf-8")
    ))
    binding, reason = state_tool.judge_real_results_binding(str(proj))
    assert binding == state_tool.BINDING_FAILED
    assert reason == "source_not_real"
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 2


def test_basename_data_path_not_checked_without_local_file(tmp_path):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    payload = _plan_bound_payload(plan)
    payload["provenance"]["data_path"] = "extract.csv"
    payload["provenance"]["data_sha256"] = "c" * 64
    payload["results_sha256"] = _canonical_results_sha256(payload)
    _write_results(proj, payload)
    report = state_tool.judge_real_results_report(str(proj))
    assert report["status"] == state_tool.BINDING_FAILED
    assert report["reason"] == "data_not_checked"
    assert report["data_check"] == "not_checked"
    assert report["manuscript_ready"] is False
    assert report["plan_bound"] is False


def test_explicit_non_plan_bound_does_not_require_plan_file(run_script, tmp_path):
    artifacts = _manuscript_artifacts()
    artifacts.pop("analysis_plan")
    proj = _v3_project(tmp_path, artifacts=artifacts, has_critical=False)
    data = _write_extract(proj)
    payload = {
        "source": "real",
        "execution_status": "complete",
        "provenance": {
            "run_id": "legacy-default-1",
            "data_sha256": _sha256_file(data),
            "plan_sha256": "d" * 64,
            "code_sha256": "e" * 64,
            "data_path": "extract.csv",
            "route": "legacy_count_only",
        },
        "analysis_spec": {"primary_method": "aggregate", "route": "legacy_count_only"},
        "result_cells": _primary_cells(),
    }
    payload["results_sha256"] = _canonical_results_sha256(payload)
    _write_results(proj, payload)
    report = state_tool.judge_real_results_report(str(proj))
    assert report["status"] == state_tool.BINDING_EXPLICIT_NON_PLAN, report
    assert report["plan_check"] == "explicit_non_plan_bound"
    assert report["plan_bound"] is False
    enter = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert enter.returncode == 0, enter.stdout
    warnings = json.loads(enter.stdout)["warnings"]
    assert any("non-plan-bound" in item for item in warnings)


def test_stale_results_block_manuscript_not_fresh_real_run(run_script, tmp_path, fixtures_dir):
    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan = _write_plan(proj, {"primary_method": "logistic"})
    data = _write_extract(proj)
    payload = _plan_bound_payload(plan, data)
    _write_results(proj, payload)
    plan.write_text(json.dumps({"primary_method": "cox_ph"}), encoding="utf-8")

    manuscript = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "11")
    assert manuscript.returncode == 2
    assert "real_results" in json.loads(manuscript.stdout)["missing_artifacts"]

    fresh = run_script(STATE, "can-enter", "--project-dir", str(proj), "--step", "10")
    assert fresh.returncode == 0, fresh.stdout
    assert json.loads(fresh.stdout)["allowed"] is True

    gates = run_script(STATE, "gate-check", "--project-dir", str(proj), "--for", "real-analysis")
    assert gates.returncode == 0, gates.stdout
    assert json.loads(gates.stdout)["ok"] is True

    validate = run_script(STATE, "validate", "--project-dir", str(proj))
    assert validate.returncode == 0, validate.stdout


def test_a_engine_envelope_uses_raw_file_plan_hash(tmp_path):
    """Read-only integration with A's analysis_contract. Do not copy that module.

    A now emits execution_status=complete (the required new-contract status).
    Plan/data hashes must be sha256 of raw file bytes, not canonical JSON.
    """
    assert A_CONTRACT_PATH.is_file(), "expected sibling a-engine analysis_contract.py"
    spec = importlib.util.spec_from_file_location("a_analysis_contract", A_CONTRACT_PATH)
    ac = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ac)

    proj = _v3_project(tmp_path, artifacts=_manuscript_artifacts(), has_critical=False)
    plan_obj = {
        "primary_method": "logistic",
        "confounding_strategy": "none",
        "covariates": [],
        "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
    }
    plan = _write_plan(proj, plan_obj)
    data = _write_extract(proj)
    validated = ac.validate_plan(plan_obj, purpose="execute")
    fit = {
        "status": "ok",
        "method": "Logistic (individual-level)",
        "n": 2,
        "adjusted_for": [],
        "estimate": 1.25,
        "ci_lower": 0.5,
        "ci_upper": 3.0,
        "effect_measure": "OR",
        "odds_ratio": 1.25,
        "or_ci95": [0.5, 3.0],
    }
    envelope = ac.build_envelope(
        source="real",
        sap_version="v0.1",
        spec=validated,
        fit=fit,
        counts={"exposed": 1, "unexposed": 1, "events_exposed": 1, "events_unexposed": 0, "total": 2},
        effects={"odds_ratio": 1.25, "risk_ratio": 2.0},
        sample_sizes={"n_original": 2, "n_analyzed": 2, "n_excluded": 0},
        data_path=str(data),
        plan_path=str(plan),
    )
    assert envelope["provenance"]["plan_sha256"] == ac.sha256_file(str(plan))
    assert envelope["provenance"]["data_sha256"] == ac.sha256_file(str(data))
    assert envelope["execution_status"] == "complete"
    _write_results(proj, envelope)
    report = state_tool.judge_real_results_report(str(proj))
    assert report["status"] == state_tool.BINDING_PLAN_BOUND, report
    assert report["plan_check"] == "checked"
    assert report["data_check"] == "checked"
    assert report["hash_algorithms"]["plan"] == "sha256_file"
