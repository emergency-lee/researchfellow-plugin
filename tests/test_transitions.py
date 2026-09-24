"""K5–K7 decision transitions, bundles, and researcher-facing decision view."""

from __future__ import annotations

import json

import pytest

import decision_tool


DECISION = "decision_tool.py"


def _project(tmp_path):
    project = tmp_path / "research"
    system = project / ".system"
    system.mkdir(parents=True)
    (system / "state.json").write_text(
        json.dumps({"project_name": "test", "steps": {}, "gates": {}, "artifacts": {}}),
        encoding="utf-8",
    )
    (system / "audit.jsonl").write_text("", encoding="utf-8")
    return project


def _record(run_script, project, *, field="continuous_run", chosen="through_step:8",
            source="user", level="B", step=5, question_ref=None):
    args = [
        DECISION, "record", "--project-dir", str(project), "--step", str(step),
        "--level", level, "--field", field, "--chosen", chosen, "--source", source,
    ]
    if question_ref is not None:
        args.extend(["--question-ref", question_ref])
    return run_script(*args)


def _audit(project):
    path = project / ".system" / "audit.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_transition_records_question_confirmation_when_no_scope(tmp_path, run_script):
    project = _project(tmp_path)
    proc = run_script(DECISION, "transition", "--project-dir", str(project), "--from", "5", "--to", "6")
    assert proc.returncode == 0, proc.stdout
    event = _audit(project)[-1]
    assert event["event"] == "STEP_TRANSITION_CONFIRMED"
    assert event["step"] == 6
    assert event["details"] == {
        "from_step": 5, "to_step": 6, "via": "question", "decision_id": None,
    }


def test_transition_uses_continuous_run_scope_and_decision_id(tmp_path, run_script):
    project = _project(tmp_path)
    record = _record(run_script, project)
    assert record.returncode == 0, record.stdout
    transition = run_script(DECISION, "transition", "--project-dir", str(project), "--from", "5", "--to", "6")
    assert transition.returncode == 0, transition.stdout
    event = _audit(project)[-1]
    assert event["details"]["via"] == "continuous_run"
    assert event["details"]["decision_id"] == "d-0001"


def test_transition_latest_continuous_run_scope_wins(tmp_path, run_script):
    project = _project(tmp_path)
    assert _record(run_script, project, chosen="through_step:13").returncode == 0
    assert _record(run_script, project, chosen="through_step:6").returncode == 0
    transition = run_script(DECISION, "transition", "--project-dir", str(project), "--from", "6", "--to", "7")
    assert transition.returncode == 0, transition.stdout
    event = _audit(project)[-1]
    assert event["details"]["via"] == "question"
    assert event["details"]["decision_id"] is None


@pytest.mark.parametrize(
    ("source", "chosen", "rule"),
    [
        ("autonomous", "through_step:8", "--source must be user"),
        ("user", "through_step:0", "--chosen must match"),
    ],
)
def test_continuous_run_rejects_invalid_source_or_scope(tmp_path, run_script, source, chosen, rule):
    project = _project(tmp_path)
    proc = _record(run_script, project, source=source, chosen=chosen)
    assert proc.returncode == 1
    assert "continuous_run rule" in proc.stdout
    assert rule in proc.stdout
    assert not (project / ".system" / "decisions.jsonl").exists()


def test_level_c_bundle_warning_by_question_ref(tmp_path, run_script):
    project = _project(tmp_path)
    first = _record(
        run_script, project, field="primary_outcome", chosen="mortality", level="C",
        step=5, question_ref="protocol_choice",
    )
    second = _record(
        run_script, project, field="comparator", chosen="usual_care 010-1234-5678", level="C",
        step=5, question_ref="protocol_choice",
    )
    assert first.returncode == second.returncode == 0
    assert json.loads(first.stdout)["warnings"] == [{"code": "prior_missing"}]
    payload = json.loads(second.stdout)
    assert payload["question_ref"] == "protocol_choice"
    assert payload["warnings"] == [
        {"code": "prior_missing"},
        {"code": "level_c_bundled", "with": ["d-0001"]},
    ]
    warned = [event for event in _audit(project) if event["event"] == "DECISION_BUNDLE_WARNED"]
    assert warned[0]["details"] == {"decision_ids": ["d-0001", "d-0002"], "step": 5}


def test_level_c_bundle_warning_by_same_second_and_source(tmp_path, monkeypatch, capsys):
    project = _project(tmp_path)
    monkeypatch.setattr(decision_tool, "_utc_now", lambda: "2026-09-24T01:02:03Z")

    def invoke(field, chosen):
        argv = [
            "record", "--project-dir", str(project), "--step", "5", "--level", "C",
            "--field", field, "--chosen", chosen, "--source", "user",
        ]
        with pytest.raises(SystemExit) as exit_info:
            decision_tool.main(argv)
        assert exit_info.value.code == 0
        return json.loads(capsys.readouterr().out)

    assert invoke("primary_outcome", "mortality")["warnings"] == [{"code": "prior_missing"}]
    bundled = invoke("comparator", "usual_care")
    assert bundled["warnings"] == [
        {"code": "prior_missing"},
        {"code": "level_c_bundled", "with": ["d-0001"]},
    ]
    assert [event["event"] for event in _audit(project)].count("DECISION_BUNDLE_WARNED") == 1


def test_show_outputs_masked_markdown_and_bundle_warning(tmp_path, run_script):
    project = _project(tmp_path)
    first = _record(
        run_script, project, field="primary_outcome", chosen="mortality", level="C",
        step=5, question_ref="protocol_choice",
    )
    second = _record(
        run_script, project, field="comparator", chosen="usual_care 010-1234-5678", level="C",
        step=5, question_ref="protocol_choice",
    )
    assert first.returncode == second.returncode == 0

    proc = run_script(DECISION, "show", "--project-dir", str(project), "--step", "5")
    assert proc.returncode == 0, proc.stderr
    assert not proc.stdout.lstrip().startswith("{")
    assert proc.stdout.splitlines()[0] == "| id | step | level | field | chosen | source | at |"
    assert proc.stdout.index("mortality") < proc.stdout.index("usual_care")
    assert "010-1234-5678" not in proc.stdout
    assert "[MASKED:phone_kr]" in proc.stdout
    assert "Level C bundle warning (Step 5): d-0001, d-0002" in proc.stdout

    empty = _project(tmp_path / "empty")
    empty_show = run_script(DECISION, "show", "--project-dir", str(empty))
    assert empty_show.returncode == 0
    assert "| id | step | level | field | chosen | source | at |" in empty_show.stdout


def test_show_reports_incremental_level_c_bundle_once_as_maximal_group(tmp_path, run_script):
    project = _project(tmp_path)
    for field, chosen in (
        ("primary_outcome", "mortality"),
        ("comparator", "usual_care"),
        ("time_zero", "admission"),
    ):
        recorded = _record(
            run_script, project, field=field, chosen=chosen, level="C",
            step=5, question_ref="protocol_bundle",
        )
        assert recorded.returncode == 0, recorded.stdout

    shown = run_script(DECISION, "show", "--project-dir", str(project))
    assert shown.returncode == 0, shown.stderr
    bundle_lines = [
        line for line in shown.stdout.splitlines()
        if line.startswith("- Level C bundle warning")
    ]
    assert bundle_lines == [
        "- Level C bundle warning (Step 5): d-0001, d-0002, d-0003",
    ]
