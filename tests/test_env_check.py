"""env_check.py — preflight JSON for `/rf doctor`."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import env_check

SCRIPT = "env_check.py"
EXPECTED_KEYS = {
    "python",
    "packages",
    "plugin_version",
    "mcp",
    "modes",
    "next_action",
    "project",
    "runtime",
    "r",
    "dependency_ready",
    "validation",
}
BAD_MCP = "http://127.0.0.1:9/"


def test_stdout_keys_match_contract(run_script):
    proc = run_script(SCRIPT, "--mcp-url", BAD_MCP)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert set(payload) == EXPECTED_KEYS


def test_missing_packages_disable_real_mode(monkeypatch):
    monkeypatch.setattr(env_check, "_package_version", lambda name: None)
    report = env_check.build_report(mcp_url=BAD_MCP)
    assert report["modes"]["real"] is False
    assert report["packages"] == {
        "pandas": None,
        "statsmodels": None,
        "lifelines": None,
    }
    assert report["dependency_ready"] is False
    assert report["validation"]["scientific"] is False


def test_bad_mcp_url_unreachable_within_timeout(run_script):
    started = time.monotonic()
    proc = run_script(SCRIPT, "--mcp-url", BAD_MCP)
    elapsed = time.monotonic() - started
    assert elapsed < 3.5, elapsed
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["mcp"]["reachable"] is False
    assert payload["mcp"]["url"] == BAD_MCP


def test_missing_project_dir_still_exits_zero(tmp_path, run_script):
    proc = run_script(
        SCRIPT,
        "--project-dir",
        str(tmp_path / "no-such-project"),
        "--mcp-url",
        BAD_MCP,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert set(payload) == EXPECTED_KEYS


def test_project_dir_with_state_json_reports_schema_version(tmp_path, run_script):
    project = tmp_path / "research"
    (project / ".system").mkdir(parents=True)
    (project / ".system" / "state.json").write_text(
        json.dumps({"schema_version": 3}),
        encoding="utf-8",
    )
    proc = run_script(
        SCRIPT,
        "--project-dir",
        str(project),
        "--mcp-url",
        BAD_MCP,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["project"]["exists"] is True
    assert payload["project"]["schema_version"] == 3
    assert payload["project"]["dir"] == str(project.resolve())
    if payload["modes"]["synthetic"]:
        assert payload["next_action"] == env_check.NEXT_ACTION_PROJECT


def test_absent_project_dir_reports_exists_false(tmp_path, run_script):
    missing = tmp_path / "no-such-project"
    proc = run_script(
        SCRIPT,
        "--project-dir",
        str(missing),
        "--mcp-url",
        BAD_MCP,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["project"]["exists"] is False
    assert payload["project"]["schema_version"] is None
    assert payload["project"]["dir"] == str(missing.resolve())


def test_python_reports_selected_executable(run_script):
    proc = run_script(SCRIPT, "--mcp-url", BAD_MCP)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["python"]["executable"]
    assert payload["python"]["ok"] is True or payload["python"]["ok"] is False
    assert "supported_for_stats" in payload["python"]
    assert set(payload["modes"]) == {"synthetic", "real"}
    assert isinstance(payload["modes"]["synthetic"], bool)
    assert isinstance(payload["modes"]["real"], bool)


def test_next_action_does_not_claim_real_analysis_possible(monkeypatch):
    monkeypatch.setattr(
        env_check,
        "_package_version",
        lambda name: {
            "pandas": "2.2.3",
            "statsmodels": "0.14.4",
            "lifelines": "0.30.0",
        }[name],
    )
    monkeypatch.setattr(
        env_check,
        "_python_info",
        lambda: {
            "version": "3.12.9",
            "ok": True,
            "executable": "/x/python3.12",
            "supported_for_stats": True,
        },
    )
    report = env_check.build_report(mcp_url=BAD_MCP)
    assert "실데이터 분석 가능" not in report["next_action"]
    assert report["validation"]["hard_gates"] == "not_assessed"
    assert report["validation"]["plan_specific"] == "not_assessed"
    assert report["validation"]["scientific"] is False


def test_pandas3_is_not_dependency_ready(monkeypatch):
    monkeypatch.setattr(
        env_check,
        "_package_version",
        lambda name: {
            "pandas": "3.0.1",
            "statsmodels": "0.14.4",
            "lifelines": "0.30.0",
        }[name],
    )
    monkeypatch.setattr(
        env_check,
        "_python_info",
        lambda: {
            "version": "3.12.9",
            "ok": True,
            "executable": "/x/python3.12",
            "supported_for_stats": True,
        },
    )
    report = env_check.build_report(mcp_url=BAD_MCP)
    assert report["dependency_ready"] is False
    assert report["modes"]["real"] is False
    assert report["modes"]["real"] == report["dependency_ready"]
    assert report["validation"]["scientific"] is False


def test_python_314_not_dependency_ready_even_with_packages(monkeypatch):
    monkeypatch.setattr(env_check, "_package_version", lambda name: "2.2.3")
    monkeypatch.setattr(
        env_check,
        "_python_info",
        lambda: {
            "version": "3.14.7",
            "ok": True,
            "executable": "/opt/homebrew/bin/python3.14",
            "supported_for_stats": False,
        },
    )
    report = env_check.build_report(mcp_url=BAD_MCP)
    assert report["modes"]["synthetic"] is True
    assert report["dependency_ready"] is False
    assert report["modes"]["real"] is False
    assert report["modes"]["real"] == report["dependency_ready"]


def test_runtime_missing_venv_is_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    report = env_check.build_report(mcp_url=BAD_MCP)
    assert report["runtime"]["exists"] is False
    assert report["runtime"]["python"] is None
    assert str(tmp_path / ".researchfellow" / "venv") == report["runtime"]["recommended_target"]
    assert not (tmp_path / ".researchfellow").exists()
    assert "config.json" in report["runtime"]["protected_untouched"]


def test_runtime_reports_existing_venv(tmp_path, monkeypatch):
    venv = tmp_path / ".researchfellow" / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /x\n", encoding="utf-8")
    (venv / "bin" / "python").write_text("", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    report = env_check.build_report(mcp_url=BAD_MCP)
    assert report["runtime"]["exists"] is True
    assert report["runtime"]["python"] == str(venv / "bin" / "python")


def test_jsonlite_does_not_set_methods_ready(monkeypatch):
    monkeypatch.setattr(env_check, "_find_rscript", lambda: "/opt/homebrew/bin/Rscript")

    def fake_run(argv, **kwargs):
        assert kwargs.get("timeout") == env_check.R_TIMEOUT_SECONDS
        assert kwargs.get("stdin") == subprocess.DEVNULL
        assert "--vanilla" in argv
        joined = " ".join(str(part) for part in argv)
        assert "patient" not in joined.lower()
        assert ".csv" not in joined
        return subprocess.CompletedProcess(list(argv), 0, stdout="1.8.9", stderr="")

    monkeypatch.setattr(env_check.subprocess, "run", fake_run)
    info = env_check._r_info()
    assert info["available"] is True
    assert info["packages"]["jsonlite"] == "1.8.9"
    assert info["methods_ready"] is False


def test_r_missing_rscript_is_not_methods_ready(monkeypatch):
    monkeypatch.setattr(env_check, "_find_rscript", lambda: None)
    info = env_check._r_info()
    assert info["available"] is False
    assert info["packages"]["jsonlite"] is None
    assert info["methods_ready"] is False


def test_legacy_package_root_is_plugin_root():
    script = Path(env_check.__file__).resolve()
    assert env_check.resolve_package_root(script) == script.parents[3]
    assert env_check.PLUGIN_JSON == script.parents[3] / ".claude-plugin" / "plugin.json"
    assert env_check.SETUP_RUNTIME == script.parent / "setup_runtime.py"
    assert env_check.SETUP_RUNTIME.is_file()
    expected = json.loads(
        (Path(__file__).resolve().parents[1] / ".claude-plugin" / "plugin.json").read_text(
            encoding="utf-8"
        )
    )["version"]
    assert env_check._plugin_version() == expected


def test_native_package_root_uses_skill_root_when_provenance_present(tmp_path):
    skill = tmp_path / "researchfellow"
    scripts = skill / "scripts"
    scripts.mkdir(parents=True)
    (skill / "BUILD-PROVENANCE.json").write_text("{}", encoding="utf-8")
    script = scripts / "env_check.py"
    script.write_text("", encoding="utf-8")
    assert env_check.resolve_package_root(script) == skill.resolve()


def test_skip_network_flag_in_help_and_skips_urlopen(monkeypatch, capsys):
    help_proc_out = env_check.build_parser().format_help()
    assert "--skip-network" in help_proc_out

    def boom(*_a, **_k):
        raise AssertionError("urlopen called")

    monkeypatch.setattr(env_check.request, "urlopen", boom)
    report = env_check.build_report(skip_network=True)
    assert report["mcp"]["reachable"] is False
    specs = env_check._load_python_requirements()
    assert "pandas" in specs and specs["pandas"]
    assert str(env_check.SETUP_RUNTIME) in report["runtime"]["setup_command"]
