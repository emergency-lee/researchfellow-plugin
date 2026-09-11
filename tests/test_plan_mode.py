"""analysis_runner.py `plan` mode — emits a reproducible R script from an
analysis_plan artifact and reports preconditions. The tool must NEVER fabricate
numbers here; it only writes an auditable script + warnings.
"""

from __future__ import annotations

import json

RUNNER = "analysis_runner.py"


def _plan(tmp_path, spec):
    p = tmp_path / "analysis-plan.json"
    p.write_text(json.dumps(spec), encoding="utf-8")
    return p


def test_plan_cox_iptw_is_unsupported_or_unvalidated_candidate(run_script, tmp_path):
    """Cox+IPTW is not a validated executable combination.

    When B's emitter is installed it must refuse rather than write the old
    unsafe template. Without B, a candidate script may still be written but
    must not be labeled authoritative. Generation is never validation.
    """
    spec = {
        "estimand": {"population": "adults", "exposure_var": "drug", "comparator": "other",
                     "outcome_var": "died", "time_var": "fu_days", "measure": "HR"},
        "design": "cohort",
        "primary_method": "cox_ph",
        "confounding_strategy": "iptw",
        "covariates": ["age", "sex", "cci"],
        "competing_risks": {"present": False},
        "sensitivity": ["e_value"],
    }
    plan = _plan(tmp_path, spec)
    proc = run_script(RUNNER, "--mode", "plan", "--project-dir", str(tmp_path), "--plan-path", str(plan))
    script_path = tmp_path / "analysis" / "scripts" / "analysis.R"
    if proc.returncode != 0:
        assert "unsupported" in proc.stderr.lower()
        return
    assert script_path.exists()
    script = script_path.read_text()
    assert "AUTHORITATIVE" not in script
    report = json.loads((tmp_path / "analysis" / "plan-report.json").read_text())
    assert report.get("authoritative") is False
    assert "candidate" in str(report.get("script_status", "")).lower()


def test_plan_emits_r_script_to_v3_analysis_folder(run_script, tmp_path):
    project = tmp_path / "research"
    assert run_script("project_layout.py", "init", "--project-dir", str(project)).returncode == 0
    plan = _plan(tmp_path, {"estimand": {}, "primary_method": "logistic", "covariates": []})
    proc = run_script(RUNNER, "--mode", "plan", "--project-dir", str(project), "--plan-path", str(plan))
    assert proc.returncode == 0, proc.stderr
    assert (project / "10_analysis" / "scripts" / "analysis.R").exists()


def test_plan_reports_epv_precondition(run_script, tmp_path):
    spec = {
        "estimand": {"exposure_var": "exposed", "outcome_var": "event"},
        "primary_method": "logistic",
        "confounding_strategy": "multivariable",
        "covariates": ["a", "b", "c", "d", "e"],  # 5 covariates
    }
    plan = _plan(tmp_path, spec)
    # few events -> EPV < 10
    data = tmp_path / "data.csv"
    rows = ["exposed,event"] + ["1,1", "0,1"] + ["1,0"] * 30 + ["0,0"] * 30
    data.write_text("\n".join(rows) + "\n")
    proc = run_script(RUNNER, "--mode", "plan", "--project-dir", str(tmp_path),
                      "--plan-path", str(plan), "--data-path", str(data))
    assert proc.returncode == 0, proc.stderr
    report = json.loads((tmp_path / "analysis" / "plan-report.json").read_text())
    checks = {w["check"] for w in report["preconditions"]}
    assert "epv" in checks


def test_plan_requires_plan_path(run_script, tmp_path):
    proc = run_script(RUNNER, "--mode", "plan", "--project-dir", str(tmp_path))
    assert proc.returncode == 1
    assert "plan-path" in proc.stderr.lower()
