"""Snapshot and non-blocking contracts for the progress renderer."""

from __future__ import annotations

import json
import shutil

import pytest


RENDERER = "progress_renderer.py"


@pytest.mark.parametrize("layout", ["v3", "legacy"])
def test_renderer_matches_snapshots_and_is_byte_stable(tmp_path, fixtures_dir, run_script, layout):
    source = fixtures_dir / "progress" / layout
    project = tmp_path / layout
    shutil.copytree(source, project)
    state_path = project / ".system" / "state.json" if layout == "v3" else project / "state.json"
    audit_path = project / ".system" / "audit.jsonl" if layout == "v3" else project / "audit.jsonl"
    before_state, before_audit = state_path.read_bytes(), audit_path.read_bytes()

    first = run_script(RENDERER, "render", "--project-dir", str(project))
    assert first.returncode == 0
    assert first.stderr == ""
    first_progress = (project / "PROGRESS.md").read_bytes()
    first_log = (project / "RESEARCH_LOG.md").read_bytes()
    expected_progress = (source / "expected_PROGRESS.md").read_bytes().replace(
        b"## Progress\n\n", b"## Progress\n\nEngagement: peer\n\n", 1,
    )
    assert first_progress == expected_progress
    assert first_log == (source / "expected_RESEARCH_LOG.md").read_bytes()
    assert state_path.read_bytes() == before_state
    assert audit_path.read_bytes() == before_audit

    second = run_script(RENDERER, "render", "--project-dir", str(project))
    assert second.returncode == 0
    assert (project / "PROGRESS.md").read_bytes() == first_progress
    assert (project / "RESEARCH_LOG.md").read_bytes() == first_log


@pytest.mark.parametrize("data_class", [None, "supplied_synthetic"])
def test_table_outputs_step_progress_and_optional_data_class(tmp_path, run_script, data_class):
    project = tmp_path / "table-project"
    system = project / ".system"
    system.mkdir(parents=True)
    state = {
        "project_name": "table",
        "steps": {"1": {"status": "completed"}},
        "gates": {},
        "artifacts": {},
        "data_class": data_class,
        "data_provenance": {"source_description": "NEDIS synthetic cohort 010-1234-5678"},
    }
    (system / "state.json").write_text(json.dumps(state), encoding="utf-8")
    proc = run_script(RENDERER, "table", "--project-dir", str(project))
    assert proc.returncode == 0
    lines = proc.stdout.splitlines()
    table_start = lines.index("| Step | Name | Status |")
    assert "Engagement: peer" in lines
    if data_class is not None:
        assert lines[:4] == [
            "Data class: supplied_synthetic — NEDIS synthetic cohort [MASKED:phone_kr]",
            "",
            "Engagement: peer",
            "",
        ]
        assert "010-1234-5678" not in proc.stdout
    else:
        assert not any(line.startswith("Data class:") for line in lines)
    assert lines[table_start] == "| Step | Name | Status |"
    step_rows = [line for line in lines[table_start + 2:] if line.startswith("| ")]
    assert len(step_rows) == 13
    assert step_rows[0] == "| 1 | PICO Structuring | done |"


def test_render_adds_non_null_data_class_only_to_progress(tmp_path, fixtures_dir, run_script):
    source = fixtures_dir / "progress" / "legacy"
    project = tmp_path / "legacy-data-class"
    shutil.copytree(source, project)
    state_path = project / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["data_class"] = "supplied_synthetic"
    state["data_provenance"] = {"source_description": "NEDIS synthetic cohort"}
    state_path.write_text(json.dumps(state), encoding="utf-8")

    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0
    progress = (project / "PROGRESS.md").read_text(encoding="utf-8")
    assert "Data class: supplied_synthetic — NEDIS synthetic cohort" in progress
    assert "Engagement: peer" in progress
    assert (project / "RESEARCH_LOG.md").read_bytes() == (source / "expected_RESEARCH_LOG.md").read_bytes()


def test_renderer_deliberation_lines_and_tolerant_assumption_projection(tmp_path, run_script):
    project = tmp_path / "deliberation"
    system = project / ".system"
    system.mkdir(parents=True)
    state = {
        "project_name": "deliberation",
        "steps": {},
        "gates": {},
        "artifacts": {"real_results": {"path": "10_analysis/real_results/results.json"}},
    }
    (system / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (system / "audit.jsonl").write_text("", encoding="utf-8")
    decisions = [
        {"id": "d-0001", "at": "2026-01-01T00:00:00Z", "kind": "decision",
         "level": "B", "field": "primary_analysis", "chosen": "A"},
        {"id": "d-0002", "at": "2026-01-02T00:00:00Z", "kind": "decision",
         "level": "B", "field": "estimand", "chosen": "B", "because": ["d-0001"]},
        {"id": "d-0003", "at": "2026-01-03T00:00:00Z", "kind": "decision",
         "level": "B", "field": "primary_analysis", "chosen": "C"},
        {"id": "d-0004", "at": "2026-01-04T00:00:00Z", "kind": "decision",
         "level": "B", "field": "engagement_mode", "chosen": "fast", "source": "user"},
    ]
    (system / "decisions.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in decisions), encoding="utf-8",
    )
    assumptions = [
        {"type": "add", "id": "a-0001", "step": 6, "decision_ref": None,
         "statement": "Unsigned premise", "testability": "untestable", "diagnostic": None},
        {"type": "add", "id": "a-0002", "step": 6, "decision_ref": None,
         "statement": "Signed premise", "testability": "untestable", "diagnostic": None},
        {"type": "sign", "assumption_id": "a-0002", "basis": "My clinical experience",
         "source": "user"},
        {"type": "add", "id": "a-0003", "step": 6, "decision_ref": "d-0001",
         "statement": "Pending diagnostic", "testability": "checkable", "diagnostic": "Check X"},
        {"type": "add", "id": "a-0004", "step": 6, "decision_ref": "d-0001",
         "statement": "Checked diagnostic", "testability": "checkable", "diagnostic": "Check Y"},
        {"type": "check_result", "assumption_id": "a-0004", "outcome": "pass", "ref": "cell:1"},
    ]
    (system / "assumptions.jsonl").write_text(
        "not valid json\n" + "".join(json.dumps(item) + "\n" for item in assumptions),
        encoding="utf-8",
    )

    table = run_script(RENDERER, "table", "--project-dir", str(project))
    assert table.returncode == 0
    for line in (
        "Decisions to reconfirm: 1",
        "Engagement: fast",
        "Open assumptions: 2 (untestable unsigned 1, checks pending 1)",
    ):
        assert line in table.stdout

    rendered = run_script(RENDERER, "render", "--project-dir", str(project))
    assert rendered.returncode == 0
    progress = (project / "PROGRESS.md").read_text(encoding="utf-8")
    assert "Decisions to reconfirm: 1" in progress
    assert "Engagement: fast" in progress
    assert "Open assumptions: 2 (untestable unsigned 1, checks pending 1)" in progress

    (system / "assumptions.jsonl").write_bytes(b"\xff\xfe")
    malformed = run_script(RENDERER, "table", "--project-dir", str(project))
    assert malformed.returncode == 0
    assert "Open assumptions:" not in malformed.stdout


def test_renderer_skips_unknown_events_and_never_quotes_unsafe_details(tmp_path, run_script):
    project = tmp_path / "legacy"
    project.mkdir()
    (project / "state.json").write_text(
        '{"project_name":"safe", "steps": {}, "gates": {}, '
        '"artifacts":{"protocol":{"path":"05_protocol/protocol.md"}}}',
        encoding="utf-8",
    )
    (project / "audit.jsonl").write_text(
        '{"timestamp":"2026-07-17T01:00:00Z","event":"FUTURE_EVENT","details":{"note":"Patient 123"}}\n'
        '{"timestamp":"2026-07-17T02:00:00Z","event":"ARTIFACT_CREATED","details":{"artifact":"protocol","path":"05_protocol/protocol.md","version":1,"note":"Patient 123"}}\n',
        encoding="utf-8",
    )
    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0
    log = (project / "RESEARCH_LOG.md").read_text(encoding="utf-8")
    assert "FUTURE_EVENT" not in log
    assert "Patient 123" not in log
    assert "05_protocol/protocol.md v1" in log


def test_renderer_omits_audit_paths_not_declared_by_state(tmp_path, run_script):
    project = tmp_path / "legacy"
    project.mkdir()
    (project / "state.json").write_text(
        '{"steps":{"13":{"rounds":[{"round":14,'
        '"response_letter":"13_revision/round-14/response.md",'
        '"diff":"13_revision/round-14/diff.md","closed_at":null}]}},'
        '"gates":{},"artifacts":{"protocol":{"path":"05_protocol/protocol.md"}}}',
        encoding="utf-8",
    )
    (project / "audit.jsonl").write_text(
        '{"timestamp":"2026-07-17T01:00:00Z","event":"ARTIFACT_CREATED",'
        '"details":{"artifact":"protocol","path":"PHI-Jane-Doe-123.txt","version":1}}\n'
        '{"timestamp":"2026-07-17T01:01:00Z","event":"ARTIFACT_CREATED",'
        '"details":{"artifact":"protocol","path":"05_protocol","version":2}}\n'
        '{"timestamp":"2026-07-17T01:02:00Z","event":"ARTIFACT_UPDATED",'
        '"details":{"artifact":"protocol","path":"13_revision/round-14","version":3}}\n',
        encoding="utf-8",
    )
    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0
    log = (project / "RESEARCH_LOG.md").read_text(encoding="utf-8")
    progress = (project / "PROGRESS.md").read_text(encoding="utf-8")
    assert "PHI-Jane-Doe-123.txt" not in log
    assert "( v1)" not in log
    assert "(05_protocol v2)" in log
    assert "(13_revision/round-14 v3)" in log
    assert "Revision round 14 진행 중" in progress


def test_renderer_keeps_exit_zero_for_broken_state(tmp_path, run_script):
    project = tmp_path / "broken"
    project.mkdir()
    (project / "state.json").write_text('{ not json', encoding="utf-8")
    (project / "audit.jsonl").write_text('', encoding="utf-8")
    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0
    assert len(proc.stderr.splitlines()) == 1


def test_renderer_appends_decisions_and_knowledge_check(tmp_path, run_script):
    project = tmp_path / "legacy"
    project.mkdir()
    (project / "state.json").write_text(
        '{"project_name":"decisions", "steps": {}, "gates": {}, "artifacts":{}}',
        encoding="utf-8",
    )
    (project / "audit.jsonl").write_text(
        '{"timestamp":"2026-07-17T01:00:00Z","event":"DECISION_RECORDED",'
        '"details":{"decision_id":"d-0001","step":5,"level":"C","field":"primary_outcome","kind":"decision"}}\n',
        encoding="utf-8",
    )
    long_chosen = "30-day mortality " + ("x" * 100)
    (project / "decisions.jsonl").write_text(
        json.dumps({
            "id": "d-0001",
            "at": "2026-07-17T01:00:00Z",
            "step": 5,
            "level": "C",
            "field": "primary_outcome",
            "chosen": long_chosen,
            "alternatives": ["in-hospital death"],
            "rationale": "clinical importance",
            "impact": "changes endpoint",
            "source": "user",
            "artifact_ref": "protocol",
            "kind": "decision",
            "_phi": {"masked": True, "rules": ["phone_kr"]},
        }, ensure_ascii=False)
        + "\n"
        + json.dumps({
            "id": "d-0002",
            "at": "2026-07-17T01:05:00Z",
            "step": 5,
            "level": "A",
            "field": "knowledge_check",
            "chosen": "Time zero는 노출 시작 시점이다",
            "alternatives": [],
            "rationale": "",
            "impact": "",
            "source": "autonomous",
            "artifact_ref": None,
            "kind": "knowledge_check",
        }, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0, proc.stderr
    log = (project / "RESEARCH_LOG.md").read_text(encoding="utf-8")
    assert "연구 결정이 기록되었습니다 (primary_outcome)" in log
    assert "## Decisions" in log
    assert "| At | Step | Level | Field | Chosen | Source |" in log
    assert "primary_outcome" in log
    assert long_chosen[:80] in log
    assert long_chosen not in log
    assert "## Knowledge Check" in log
    assert "Step 5: Time zero는 노출 시작 시점이다" in log
    assert "clinical importance" not in log
    assert "changes endpoint" not in log
    assert "in-hospital death" not in log


def test_renderer_omits_non_slug_field(tmp_path, run_script):
    project = tmp_path / "legacy"
    project.mkdir()
    (project / "state.json").write_text(
        '{"project_name":"slug", "steps": {}, "gates": {}, "artifacts":{}}',
        encoding="utf-8",
    )
    (project / "audit.jsonl").write_text(
        '{"timestamp":"2026-07-17T01:00:00Z","event":"DECISION_RECORDED",'
        '"details":{"decision_id":"d-0001","step":5,"level":"C","field":"a b","kind":"decision"}}\n',
        encoding="utf-8",
    )
    (project / "decisions.jsonl").write_text(
        json.dumps({
            "id": "d-0001",
            "at": "2026-07-17T01:00:00Z",
            "step": 5,
            "level": "C",
            "field": "a b",
            "chosen": "30-day mortality",
            "source": "user",
            "kind": "decision",
        }, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0, proc.stderr
    log = (project / "RESEARCH_LOG.md").read_text(encoding="utf-8")
    assert "a b" not in log
    assert "(field 생략)" in log
    assert "연구 결정이 기록되었습니다 (field 생략)" in log


def test_renderer_skips_corrupt_decision_lines(tmp_path, run_script):
    project = tmp_path / "legacy"
    project.mkdir()
    (project / "state.json").write_text(
        '{"project_name":"corrupt", "steps": {}, "gates": {}, "artifacts":{}}',
        encoding="utf-8",
    )
    (project / "audit.jsonl").write_text("", encoding="utf-8")
    (project / "decisions.jsonl").write_text(
        json.dumps({
            "id": "d-0001",
            "at": "2026-07-17T01:00:00Z",
            "step": 5,
            "level": "C",
            "field": "primary_outcome",
            "chosen": "visible-chosen",
            "source": "user",
            "kind": "decision",
        }, ensure_ascii=False)
        + "\nthis is not json\n"
        + json.dumps({
            "id": "d-0002",
            "at": "2026-07-17T01:05:00Z",
            "step": 5,
            "level": "A",
            "field": "knowledge_check",
            "chosen": "Time zero는 노출 시작 시점이다",
            "source": "autonomous",
            "kind": "knowledge_check",
        }, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    proc = run_script(RENDERER, "render", "--project-dir", str(project))
    assert proc.returncode == 0, proc.stderr
    log_path = project / "RESEARCH_LOG.md"
    assert log_path.is_file()
    log = log_path.read_text(encoding="utf-8")
    assert "## Decisions" in log
    assert "visible-chosen" in log
    assert "this is not json" not in log
    assert "Time zero는 노출 시작 시점이다" in log
