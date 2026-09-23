"""K18 assumption cards: append-only records and researcher-facing views."""

from __future__ import annotations

import json


TOOL = "assumption_tool.py"
PHONE = "010-1234-5678"


def _init_project(tmp_path, run_script):
    project = tmp_path / "research"
    proc = run_script("project_layout.py", "init", "--project-dir", str(project))
    assert proc.returncode == 0, proc.stderr
    return project


def _run_add(run_script, project, *, statement="The follow-up status is recorded correctly.",
             testability="checkable", diagnostic="Compare with source records.", **extra):
    args = [
        TOOL, "add", "--project-dir", str(project), "--step", "6",
        "--statement", statement, "--testability", testability,
    ]
    if diagnostic is not None:
        args.extend(["--diagnostic", diagnostic])
    for key, value in extra.items():
        args.extend(["--" + key.replace("_", "-"), str(value)])
    return run_script(*args)


def _read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _payload(proc):
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_add_sign_worry_check_result_and_list(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    added = _payload(_run_add(run_script, project))
    assert added["type"] == "add"
    assert added["id"] == "a-0001"
    assert added["decision_ref"] is None
    assert added["diagnostic"] == "Compare with source records."

    signed = _payload(run_script(
        TOOL, "sign", "--project-dir", str(project), "--assumption-id", "a-0001",
        "--basis", "I checked the follow-up capture with the research team.", "--source", "user",
    ))
    assert signed["type"] == "sign"
    assert signed["source"] == "user"
    _payload(run_script(TOOL, "worry", "--project-dir", str(project), "--assumption-id", "a-0001", "--rank", "3"))
    _payload(run_script(TOOL, "worry", "--project-dir", str(project), "--assumption-id", "a-0001", "--rank", "1"))
    checked = _payload(run_script(
        TOOL, "check-result", "--project-dir", str(project), "--assumption-id", "a-0001",
        "--outcome", "concern", "--ref", "cell:followup_missingness",
    ))
    assert checked["type"] == "check_result"
    assert checked["ref"] == "cell:followup_missingness"

    listed = run_script(TOOL, "list", "--project-dir", str(project))
    assert listed.returncode == 0, listed.stderr
    assert "| id | statement | testability | signed? | worry | check outcome |" in listed.stdout
    assert "| a-0001 | The follow-up status is recorded correctly. | checkable | yes | 1 | concern |" in listed.stdout

    records = _read_jsonl(project / ".system" / "assumptions.jsonl")
    assert [record["type"] for record in records] == ["add", "sign", "worry", "worry", "check_result"]


def test_unknown_assumption_id_exits_one(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    proc = run_script(
        TOOL, "sign", "--project-dir", str(project), "--assumption-id", "a-9999",
        "--basis", "I reviewed this.", "--source", "user",
    )
    assert proc.returncode == 1
    assert json.loads(proc.stdout)["error"] == "unknown assumption id: a-9999"


def test_invalid_values_exit_one(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    added = _payload(_run_add(run_script, project))
    invalid_calls = [
        _run_add(run_script, project, testability="maybe"),
        _run_add(run_script, project, testability="checkable", diagnostic=None),
        run_script(
            TOOL, "sign", "--project-dir", str(project), "--assumption-id", added["id"],
            "--basis", "Researcher basis", "--source", "autonomous",
        ),
        run_script(
            TOOL, "worry", "--project-dir", str(project), "--assumption-id", added["id"], "--rank", "4",
        ),
        run_script(
            TOOL, "check-result", "--project-dir", str(project), "--assumption-id", added["id"],
            "--outcome", "unknown",
        ),
        run_script(
            TOOL, "add", "--project-dir", str(project), "--step", "14", "--statement", "A statement",
            "--testability", "untestable",
        ),
    ]
    for proc in invalid_calls:
        assert proc.returncode == 1
        assert isinstance(json.loads(proc.stdout).get("error"), str)


def test_check_result_only_accepts_checkable_assumptions(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    added = _payload(_run_add(
        run_script, project, statement="This cannot be directly checked.",
        testability="untestable", diagnostic=None,
    ))
    proc = run_script(
        TOOL, "check-result", "--project-dir", str(project), "--assumption-id", added["id"],
        "--outcome", "pass",
    )
    assert proc.returncode == 1
    assert json.loads(proc.stdout)["error"] == "check-result requires a checkable assumption"


def test_open_checkable_assumptions_wait_for_registered_real_results(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    checkable = _payload(_run_add(run_script, project))["id"]
    untestable = _payload(_run_add(
        run_script, project, statement="The informal coding judgment may vary.",
        testability="untestable", diagnostic=None,
    ))["id"]

    before = _payload(run_script(TOOL, "open", "--project-dir", str(project)))
    assert [item["id"] for item in before["open"]] == [untestable]
    assert before["checks_pending"] == 0

    state_path = project / ".system" / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state.setdefault("artifacts", {})["real_results"] = {
        "path": "10_analysis/real_results/results.json",
        "validity": "valid",
    }
    state_path.write_text(json.dumps(state), encoding="utf-8")

    after = _payload(run_script(TOOL, "open", "--project-dir", str(project)))
    assert [item["id"] for item in after["open"]] == [checkable, untestable]
    assert after["count"] == 2
    assert after["untestable_unsigned"] == 1
    assert after["checks_pending"] == 1
    assert after["open"][0]["reason"] == "check_pending"


def test_latest_worry_rank_wins(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    added = _payload(_run_add(run_script, project))
    _payload(run_script(TOOL, "worry", "--project-dir", str(project), "--assumption-id", added["id"], "--rank", "1"))
    _payload(run_script(TOOL, "worry", "--project-dir", str(project), "--assumption-id", added["id"], "--rank", "3"))
    listed = run_script(TOOL, "list", "--project-dir", str(project))
    assert listed.returncode == 0, listed.stderr
    assert "| a-0001 | The follow-up status is recorded correctly. | checkable | no | 3 | — |" in listed.stdout


def test_phi_is_masked_in_statement_and_sign_basis(tmp_path, run_script):
    project = _init_project(tmp_path, run_script)
    added = _payload(_run_add(
        run_script, project, statement=f"Confirm the record for {PHONE} is excluded.",
    ))
    assert PHONE not in added["statement"]
    assert added["_phi"]["masked"] is True
    assert "phone_kr" in added["_phi"]["rules"]

    signed = _payload(run_script(
        TOOL, "sign", "--project-dir", str(project), "--assumption-id", added["id"],
        "--basis", f"The researcher verified {PHONE} against the source file.", "--source", "user",
    ))
    assert PHONE not in signed["basis"]
    assert signed["_phi"]["masked"] is True
    assert "phone_kr" in signed["_phi"]["rules"]

    content = (project / ".system" / "assumptions.jsonl").read_text(encoding="utf-8")
    assert PHONE not in content
    listed = run_script(TOOL, "list", "--project-dir", str(project))
    assert PHONE not in listed.stdout
