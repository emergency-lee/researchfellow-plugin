from __future__ import annotations

import json
from pathlib import Path

import pytest

import analysis_contract as ac
import external_analysis as ea
import analysis_runner as ar
import state_tool


def _fixture(tmp_path: Path, *, data_class="real", code_exists=True, synthetic=False):
    project = tmp_path / "research"
    (project / ".system").mkdir(parents=True)
    (project / "10_analysis").mkdir()
    (project / "09_data_qc").mkdir()
    (tmp_path / "analysis").mkdir()
    (project / "00_materials").mkdir()
    state = {"schema_version": 3, "data_class": data_class}
    (project / ".system" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (project / "09_data_qc" / "qc-report.json").write_text('{"has_critical": false}', encoding="utf-8")

    code = tmp_path / "analysis" / "external.py"
    if code_exists:
        code.write_text("def estimate():\n    return 0.25\n", encoding="utf-8")
    review = tmp_path / "analysis" / "REVIEW.md"
    review.write_text("Independent review record.\n", encoding="utf-8")
    data = project / "00_materials" / "data.csv"
    header = "group,event\n" if synthetic else "group,event\n0,0\n1,1\n"
    data.write_text(header, encoding="utf-8")
    source_results = tmp_path / "analysis" / "source-results.json"
    source_results.write_text(json.dumps({
        "result_cells": [{
            "id": "primary", "label": "Risk difference", "estimate": 0.25,
            "ci_low": 0.05, "ci_high": 0.45, "unit": "risk_difference", "n": 120,
        }, {
            "id": "primary_estimate", "label": "Primary estimate", "estimate": 0.25,
            "unit": "risk_difference",
        }, {
            "id": "primary_ci_lower", "label": "Primary CI lower", "estimate": 0.05,
            "unit": "risk_difference",
        }, {
            "id": "primary_ci_upper", "label": "Primary CI upper", "estimate": 0.45,
            "unit": "risk_difference",
        }, {
            "id": "n_total", "label": "Total rows", "estimate": 120,
            "unit": "rows",
        }],
    }), encoding="utf-8")
    plan_path = project / "10_analysis" / "analysis-plan.json"
    plan = {
        "engine": "external",
        "primary_cell": "primary",
        "external": {
            "code_files": ["analysis/external.py" if code_exists else "analysis/missing.py"],
            "test": {"command": "pytest analysis/tests -q", "summary": "4 passed", "passed": True},
            "review": {"record_path": "analysis/REVIEW.md", "reviewer": "independent session", "verdict": "pass"},
            "source_results": "analysis/source-results.json",
            "data_path": "research/00_materials/data.csv",
        },
    }
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    return project, plan_path, plan, code, review, source_results, data


def _allow_gates(monkeypatch):
    monkeypatch.setattr(ar, "check_real_data_gates", lambda state, project_dir: (True, []))


def _assert_no_registered_output(project: Path):
    assert not (project / "10_analysis" / "real_results" / "results.json").exists()


def test_external_registration_happy_path_binds_hashes_and_uses_runner_envelope(tmp_path, monkeypatch):
    project, plan_path, plan, code, review, source, data = _fixture(tmp_path, data_class=None)
    _allow_gates(monkeypatch)
    payload, output = ea.register_project(str(project), str(plan_path))

    assert output == str(project / "10_analysis" / "real_results" / "results.json")
    assert Path(output).is_file()
    assert payload["source"] == "real"
    assert payload["execution_status"] == "complete"
    assert payload["engine"] == "external"
    assert payload["analysis_spec"]["engine"] == "external"
    assert payload["analysis_spec"]["primary_cell"] == "primary"
    assert payload["data_class"] == "real"
    assert payload["result_cells"]["primary"]["value"] == pytest.approx(0.25)
    assert payload["result_cells"]["primary"]["ci_low"] == pytest.approx(0.05)
    assert payload["run_id"] == payload["provenance"]["run_id"]
    assert payload["data_sha256"] == ac.sha256_file(str(data))
    assert payload["plan_sha256"] == ac.sha256_file(str(plan_path))
    assert payload["external"]["code_files"][0]["sha256"] == ac.sha256_file(str(code))
    assert payload["external"]["code_files"][0]["path"] == str(code.resolve())
    assert payload["external"]["review"]["record_sha256"] == ac.sha256_file(str(review))
    assert payload["external"]["review"]["record_path"] == str(review.resolve())
    assert payload["external"]["source_results"]["sha256"] == ac.sha256_file(str(source))
    assert payload["external"]["source_results"]["path"] == str(source.resolve())
    pairs = [[entry["path"], entry["sha256"]] for entry in payload["external"]["code_files"]]
    assert payload["code_sha256"] == ac.sha256_text(ac.canonical_dumps(pairs))
    assert payload["results_sha256"] == ac.sha256_text(ac.canonical_dumps({
        key: value for key, value in payload.items() if key != "results_sha256"
    }))

    code.write_text("def estimate():\n    return 0.5\n", encoding="utf-8")
    assert payload["external"]["code_files"][0]["sha256"] != ac.sha256_file(str(code))


@pytest.mark.parametrize("field,value,match", [
    ("test", {"command": "pytest", "summary": "0 passed", "passed": False}, "test.passed"),
    ("review", {"record_path": "analysis/REVIEW.md", "reviewer": "independent", "verdict": "fail"}, "review verdict"),
    ("primary_cell", "missing", "primary cell"),
])
def test_external_registration_refuses_invalid_evidence_without_writing(tmp_path, monkeypatch, field, value, match):
    project, plan_path, plan, *_ = _fixture(tmp_path)
    _allow_gates(monkeypatch)
    if field == "test":
        plan["external"]["test"] = value
    elif field == "review":
        plan["external"]["review"] = value
    else:
        plan[field] = value
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(ac.AnalysisContractError, match=match):
        ea.register_project(str(project), str(plan_path))
    _assert_no_registered_output(project)


def test_external_registration_refuses_missing_files_and_nonfinite_primary(tmp_path, monkeypatch):
    project, plan_path, _plan, *_ = _fixture(tmp_path, code_exists=False)
    _allow_gates(monkeypatch)
    with pytest.raises(ac.AnalysisContractError, match="external code file is missing"):
        ea.register_project(str(project), str(plan_path))
    _assert_no_registered_output(project)

    project, plan_path, _plan, *_ = _fixture(tmp_path / "nonfinite")
    source = project.parent / "analysis" / "source-results.json"
    source.write_text('{"result_cells": [{"id": "primary", "label": "RD", "estimate": NaN}]}', encoding="utf-8")
    _allow_gates(monkeypatch)
    with pytest.raises(ac.AnalysisContractError, match="nonfinite"):
        ea.register_project(str(project), str(plan_path))
    _assert_no_registered_output(project)


def test_external_registration_resolves_absolute_evidence_paths(tmp_path, monkeypatch):
    project, plan_path, plan, code, review, source, data = _fixture(tmp_path)
    plan["external"]["code_files"] = [str(code)]
    plan["external"]["review"]["record_path"] = str(review)
    plan["external"]["source_results"] = str(source)
    plan["external"]["data_path"] = str(data)
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    _allow_gates(monkeypatch)

    payload, _output = ea.register_project(str(project), str(plan_path))

    assert payload["external"]["code_files"][0]["path"] == str(code.resolve())
    assert payload["external"]["review"]["record_path"] == str(review.resolve())
    assert payload["external"]["source_results"]["path"] == str(source.resolve())
    assert payload["provenance"]["data_path"] == str(data.resolve())


def test_external_registration_does_not_fall_back_to_research_first_paths(tmp_path, monkeypatch):
    project, plan_path, plan, *_ = _fixture(tmp_path)
    research_only = project / "analysis" / "only-in-research.py"
    research_only.parent.mkdir(parents=True)
    research_only.write_text("def estimate():\n    return 0.1\n", encoding="utf-8")
    plan["external"]["code_files"] = ["analysis/only-in-research.py"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    _allow_gates(monkeypatch)

    with pytest.raises(ac.AnalysisContractError, match="external code file is missing"):
        ea.register_project(str(project), str(plan_path))

    _assert_no_registered_output(project)


@pytest.mark.parametrize("path_field", ["code_files", "record_path", "source_results", "data_path"])
def test_external_registration_refuses_symlink_evidence_paths(tmp_path, monkeypatch, path_field):
    project, plan_path, plan, code, review, source, data = _fixture(tmp_path)
    links = {
        "code_files": (tmp_path / "analysis" / "code-link.py", code, "analysis/code-link.py"),
        "record_path": (tmp_path / "analysis" / "review-link.md", review, "analysis/review-link.md"),
        "source_results": (tmp_path / "analysis" / "source-link.json", source, "analysis/source-link.json"),
        "data_path": (project / "00_materials" / "data-link.csv", data, "research/00_materials/data-link.csv"),
    }
    link, target, declared = links[path_field]
    link.symlink_to(target)
    if path_field == "code_files":
        plan["external"]["code_files"] = [declared]
    elif path_field == "record_path":
        plan["external"]["review"]["record_path"] = declared
    else:
        plan["external"][path_field] = declared
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    _allow_gates(monkeypatch)

    with pytest.raises(ac.AnalysisContractError, match="symlinks"):
        ea.register_project(str(project), str(plan_path))

    _assert_no_registered_output(project)


def test_external_registration_refuses_symlink_in_parent_component(tmp_path, monkeypatch):
    project, plan_path, plan, code, *_ = _fixture(tmp_path)
    (tmp_path / "linked-analysis").symlink_to(tmp_path / "analysis", target_is_directory=True)
    plan["external"]["code_files"] = ["linked-analysis/external.py"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    _allow_gates(monkeypatch)

    with pytest.raises(ac.AnalysisContractError, match="symlinks"):
        ea.register_project(str(project), str(plan_path))

    _assert_no_registered_output(project)


def test_external_registration_refuses_parent_traversal_paths(tmp_path, monkeypatch):
    project, plan_path, plan, *_ = _fixture(tmp_path)
    plan["external"]["code_files"] = ["../research/analysis/external.py"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    _allow_gates(monkeypatch)

    with pytest.raises(ac.AnalysisContractError, match="symlinks"):
        ea.register_project(str(project), str(plan_path))

    _assert_no_registered_output(project)


def test_stored_external_code_change_is_reported_stale_by_state_judge(tmp_path, monkeypatch):
    project, plan_path, _plan, code, *_ = _fixture(tmp_path)
    _allow_gates(monkeypatch)

    payload, _output = ea.register_project(str(project), str(plan_path))
    report = state_tool.judge_real_results_report(str(project))
    assert report["status"] == state_tool.BINDING_PLAN_BOUND, report

    code.write_text(code.read_text(encoding="utf-8") + "# changed later\n", encoding="utf-8")

    stale = state_tool.judge_real_results_report(str(project))
    assert stale["status"] == "stale"
    assert stale["reason"] == "external_hash_mismatch"


def test_external_registration_refuses_unsatisfied_hard_gates(tmp_path, monkeypatch):
    project, plan_path, *_ = _fixture(tmp_path)
    monkeypatch.setattr(ar, "check_real_data_gates", lambda state, project_dir: (False, ["gate.qc"]))
    with pytest.raises(ac.AnalysisContractError, match="missing required real-data gate"):
        ea.register_project(str(project), str(plan_path))
    _assert_no_registered_output(project)


def test_external_registration_refuses_generated_fake_state(tmp_path, monkeypatch):
    project, plan_path, *_ = _fixture(tmp_path, data_class="generated_fake")
    monkeypatch.setattr(ar, "check_real_data_gates", lambda state, project_dir: pytest.fail("must refuse before gate check"))
    with pytest.raises(ac.AnalysisContractError, match="generated_fake"):
        ea.register_project(str(project), str(plan_path))
    _assert_no_registered_output(project)


def test_external_registration_refuses_inband_synthetic_input(tmp_path, monkeypatch):
    project, plan_path, *_rest, data = _fixture(tmp_path, synthetic=True)
    data.write_text("group,is_synthetic,event\n0,true,0\n", encoding="utf-8")
    _allow_gates(monkeypatch)
    with pytest.raises(ac.AnalysisContractError, match="is_synthetic"):
        ea.register_project(str(project), str(plan_path))
    _assert_no_registered_output(project)


def test_external_cli_returns_one_for_refusal(tmp_path, monkeypatch, capsys):
    project, plan_path, _plan, *_ = _fixture(tmp_path, code_exists=False)
    monkeypatch.setattr(ea.sys, "argv", ["external_analysis.py", "register", "--project-dir", str(project), "--plan", str(plan_path)])
    assert ea.main() == 1
    assert "ERROR:" in capsys.readouterr().err
    _assert_no_registered_output(project)
