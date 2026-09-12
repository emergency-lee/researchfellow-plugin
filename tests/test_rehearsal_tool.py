"""rehearsal_tool.py — practice persistence isolated from the real DAG."""

from __future__ import annotations

import hashlib
import json
import os

TOOL = "rehearsal_tool.py"
CONSENT = "2026-07-16T12:00:00Z"
SEED = "42"


def _init(run_script, project, *, name="demo", consent=CONSENT, seed=SEED):
    return run_script(
        TOOL, "init",
        "--project-dir", str(project),
        "--project-name", name,
        "--consented-at", consent,
        "--seed", seed,
    )


def _state(project):
    return json.loads((project / ".system" / "state.json").read_text(encoding="utf-8"))


def test_init_creates_valid_v3_state_and_skips_real_stages(tmp_path, run_script):
    project = tmp_path / "research"
    proc = _init(run_script, project)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["created_state"] is True
    assert payload["rehearsal"]["active"] is True
    assert payload["rehearsal"]["seed"] == 42
    assert payload["rehearsal"]["consented_at"] == CONSENT
    assert payload["rehearsal"]["generated_at"] is None
    state = _state(project)
    assert state["execution_mode"] == "planning"
    assert state["artifacts"] == {}
    assert state["project_name"] == "demo"
    assert state["project_id"]
    assert all(info.get("status") == "pending" for info in state["steps"].values())
    assert all(info.get("status") == "pending" for info in state["gates"].values())
    verdict = run_script("state_tool.py", "validate", "--project-dir", str(project))
    assert verdict.returncode == 0, verdict.stdout
    assert json.loads(verdict.stdout)["schema"] == "v3"
    assert not (project / "01_pico").exists()
    assert not (project / "10_analysis").exists()
    assert not (project / ".system" / "audit.jsonl").exists()
    audit = (project / "rehearsal" / ".system" / "audit.jsonl").read_text(encoding="utf-8")
    assert "REHEARSAL_INITIALIZED" in audit
    assert "SYNTHETIC_DATA_GENERATED" not in audit


def test_consent_required_and_invalid_iso(tmp_path, run_script):
    project = tmp_path / "research"
    missing = run_script(
        TOOL, "init",
        "--project-dir", str(project),
        "--project-name", "demo",
        "--seed", "1",
    )
    assert missing.returncode != 0
    bad = _init(run_script, project, consent="not-a-date")
    assert bad.returncode != 0
    assert json.loads(bad.stdout)["ok"] is False
    assert not (project / ".system" / "state.json").exists()


def test_preserves_populated_real_state(tmp_path, run_script, fixtures_dir):
    project = tmp_path / "research"
    system = project / ".system"
    system.mkdir(parents=True)
    src = json.loads((fixtures_dir / "state" / "v2_gates_approved" / "state.json").read_text())
    src["schema_version"] = 3
    src["rehearsal"] = {"active": False, "generated_at": None, "seed": None, "consented_at": None}
    (system / "state.json").write_text(json.dumps(src, indent=2) + "\n", encoding="utf-8")
    before = json.loads((system / "state.json").read_text(encoding="utf-8"))
    proc = _init(run_script, project, name="should-not-overwrite")
    assert proc.returncode == 0, proc.stderr
    after = _state(project)
    for key in ("steps", "artifacts", "gates", "execution_mode", "schema_version", "project_name"):
        assert after[key] == before[key]
    assert after["rehearsal"]["active"] is True
    assert after["rehearsal"]["seed"] == 42
    assert after["rehearsal"]["generated_at"] is None
    assert not (project / "09_data_qc").exists()
    assert not (project / "11_manuscript").exists()


def test_idempotent_and_conflicting_consent(tmp_path, run_script):
    project = tmp_path / "research"
    first = _init(run_script, project)
    assert first.returncode == 0, first.stderr
    state_bytes = (project / ".system" / "state.json").read_bytes()
    audit_bytes = (project / "rehearsal" / ".system" / "audit.jsonl").read_bytes()
    again = _init(run_script, project)
    assert again.returncode == 0, again.stderr
    assert json.loads(again.stdout)["idempotent"] is True
    assert (project / ".system" / "state.json").read_bytes() == state_bytes
    assert (project / "rehearsal" / ".system" / "audit.jsonl").read_bytes() == audit_bytes
    conflict = _init(run_script, project, consent="2026-08-01T00:00:00Z")
    assert conflict.returncode == 2
    assert (project / ".system" / "state.json").read_bytes() == state_bytes
    seed_conflict = _init(run_script, project, seed="99")
    assert seed_conflict.returncode == 2
    assert (project / ".system" / "state.json").read_bytes() == state_bytes


def test_malformed_and_legacy_fail_before_writes(tmp_path, run_script):
    broken = tmp_path / "broken"
    system = broken / ".system"
    system.mkdir(parents=True)
    state_path = system / "state.json"
    state_path.write_text("{not json", encoding="utf-8")
    before = state_path.read_bytes()
    proc = _init(run_script, broken)
    assert proc.returncode != 0
    assert state_path.read_bytes() == before

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "state.json").write_text(json.dumps({
        "schema_version": 2,
        "gates": {"gate.qc": {"status": "pending"}},
    }), encoding="utf-8")
    refused = _init(run_script, legacy)
    assert refused.returncode != 0
    assert not (legacy / ".system" / "state.json").exists()
    assert (legacy / "state.json").is_file()


def test_checkpoint_hash_change_missing_and_status(tmp_path, run_script):
    project = tmp_path / "research"
    assert _init(run_script, project).returncode == 0
    art = project / "rehearsal" / "analysis" / "results.json"
    art.parent.mkdir(parents=True)
    body = b'{"source":"rehearsal"}\n'
    art.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    cp = run_script(
        TOOL, "checkpoint",
        "--project-dir", str(project),
        "--stage", "analysis",
        "--next-action", "practice-manuscript",
        "--artifact", "analysis/results.json",
    )
    assert cp.returncode == 0, cp.stderr
    payload = json.loads(cp.stdout)
    assert payload["watermark"].startswith("NOT REAL DATA")
    assert payload["stage"] == "analysis"
    assert payload["next_action"] == "practice-manuscript"
    assert payload["artifacts"]["analysis/results.json"] == digest
    stored = json.loads((project / "rehearsal" / ".system" / "checkpoint.json").read_text())
    assert stored["artifacts"]["analysis/results.json"] == digest
    assert not (project / "10_analysis").exists()
    decisions = project / "rehearsal" / "decisions.jsonl"
    decisions.write_text(json.dumps({
        "id": "d-0001", "field": "primary_outcome", "chosen": "practice",
    }) + "\n", encoding="utf-8")
    status = json.loads(run_script(TOOL, "status", "--project-dir", str(project)).stdout)
    assert status["real"]["execution_mode"] == "planning"
    assert status["real"]["gates"]["gate.qc"] == "pending"
    assert status["rehearsal"]["artifacts"]["missing"] == []
    assert status["rehearsal"]["artifacts"]["changed"] == []
    assert status["practice_decisions"]["count"] == 1
    assert status["practice_decisions"]["last"][0]["id"] == "d-0001"
    art.write_bytes(b'{"source":"rehearsal","n":1}\n')
    changed = json.loads(run_script(TOOL, "status", "--project-dir", str(project)).stdout)
    assert "analysis/results.json" in changed["rehearsal"]["artifacts"]["changed"]
    art.unlink()
    missing = json.loads(run_script(TOOL, "status", "--project-dir", str(project)).stdout)
    assert "analysis/results.json" in missing["rehearsal"]["artifacts"]["missing"]
    gone = run_script(
        TOOL, "checkpoint",
        "--project-dir", str(project),
        "--stage", "analysis",
        "--next-action", "x",
        "--artifact", "analysis/results.json",
    )
    assert gone.returncode != 0


def test_traversal_and_symlink_guard(tmp_path, run_script):
    project = tmp_path / "research"
    assert _init(run_script, project).returncode == 0
    (project / "01_pico").mkdir()
    (project / "01_pico" / "idea.json").write_text("{}\n", encoding="utf-8")
    trav = run_script(
        TOOL, "checkpoint",
        "--project-dir", str(project),
        "--stage", "x",
        "--next-action", "y",
        "--artifact", "../01_pico/idea.json",
    )
    assert trav.returncode != 0
    outside = tmp_path / "outside.txt"
    outside.write_text("nope", encoding="utf-8")
    os.symlink(outside, project / "rehearsal" / "escape.txt")
    esc = run_script(
        TOOL, "checkpoint",
        "--project-dir", str(project),
        "--stage", "x",
        "--next-action", "y",
        "--artifact", "escape.txt",
    )
    assert esc.returncode != 0
    assert outside.read_text(encoding="utf-8") == "nope"

    other = tmp_path / "other-state.json"
    other.write_text("{}", encoding="utf-8")
    hijack = tmp_path / "hijack"
    (hijack / ".system").mkdir(parents=True)
    os.symlink(other, hijack / ".system" / "state.json")
    bad = _init(run_script, hijack)
    assert bad.returncode != 0
    assert other.read_text(encoding="utf-8") == "{}"


def test_rehearsal_symlink_to_real_sibling_rejected(tmp_path, run_script):
    project = tmp_path / "research"
    manuscript = project / "11_manuscript"
    manuscript.mkdir(parents=True)
    os.symlink("11_manuscript", project / "rehearsal")
    proc = _init(run_script, project)
    assert proc.returncode != 0
    assert json.loads(proc.stdout)["ok"] is False
    assert not (project / ".system" / "state.json").exists()
    assert not (manuscript / ".system").exists()
    assert not (manuscript / ".system" / "audit.jsonl").exists()


def test_audit_symlink_to_outside_rejected(tmp_path, run_script):
    project = tmp_path / "research"
    outside = tmp_path / "outside-audit.jsonl"
    outside.write_text("keep\n", encoding="utf-8")
    (project / "rehearsal" / ".system").mkdir(parents=True)
    os.symlink(outside, project / "rehearsal" / ".system" / "audit.jsonl")
    proc = _init(run_script, project)
    assert proc.returncode != 0
    assert outside.read_text(encoding="utf-8") == "keep\n"
    assert not (project / ".system" / "state.json").exists()
    assert (project / "rehearsal" / ".system" / "audit.jsonl").is_symlink()


def test_status_does_not_follow_checkpoint_or_decisions_symlinks(tmp_path, run_script):
    project = tmp_path / "research"
    assert _init(run_script, project).returncode == 0
    leak = tmp_path / "secret-checkpoint.json"
    leak.write_text(json.dumps({"watermark": "LEAK", "stage": "real"}), encoding="utf-8")
    checkpoint = project / "rehearsal" / ".system" / "checkpoint.json"
    os.symlink(leak, checkpoint)
    status = run_script(TOOL, "status", "--project-dir", str(project))
    assert status.returncode != 0
    assert "LEAK" not in status.stdout
    assert checkpoint.is_symlink()
    assert leak.read_text(encoding="utf-8").find("LEAK") >= 0

    art = project / "rehearsal" / "analysis" / "results.json"
    art.parent.mkdir(parents=True)
    art.write_bytes(b'{"source":"rehearsal"}\n')
    repaired = run_script(
        TOOL, "checkpoint",
        "--project-dir", str(project),
        "--stage", "analysis",
        "--next-action", "x",
        "--artifact", "analysis/results.json",
    )
    assert repaired.returncode != 0
    assert checkpoint.is_symlink()
    assert json.loads(leak.read_text(encoding="utf-8"))["watermark"] == "LEAK"

    checkpoint.unlink()
    secret = tmp_path / "secret-decisions.jsonl"
    secret.write_text(json.dumps({"id": "d-LEAK", "chosen": "secret"}) + "\n", encoding="utf-8")
    os.symlink(secret, project / "rehearsal" / "decisions.jsonl")
    status2 = run_script(TOOL, "status", "--project-dir", str(project))
    assert status2.returncode != 0
    assert "d-LEAK" not in status2.stdout
    assert "secret" not in status2.stdout


def test_invalid_existing_state_preserved_bytes(tmp_path, run_script):
    project = tmp_path / "research"
    path = project / ".system" / "state.json"
    path.parent.mkdir(parents=True)
    path.write_text("{}\n", encoding="utf-8")
    before = path.read_bytes()
    empty = _init(run_script, project)
    assert empty.returncode != 0
    assert path.read_bytes() == before
    assert not (project / "rehearsal" / ".system" / "audit.jsonl").exists()

    path.write_text(json.dumps({
        "schema_version": 99,
        "gates": {"gate.qc": {"status": "pending"}},
    }) + "\n", encoding="utf-8")
    before = path.read_bytes()
    unsupported = _init(run_script, project)
    assert unsupported.returncode != 0
    assert path.read_bytes() == before

    path.write_text(json.dumps({
        "schema_version": 2,
        "gates": {"gate.qc": {"status": "pending", "type": "hard", "retroactive": False}},
    }) + "\n", encoding="utf-8")
    before = path.read_bytes()
    v2 = _init(run_script, project)
    assert v2.returncode != 0
    assert path.read_bytes() == before


def _write_ms(project, text="alpha line\n"):
    path = project / "rehearsal" / "manuscript-draft.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _snap(run_script, project, round_n="1", manuscript="manuscript-draft.md"):
    return run_script(
        TOOL, "snapshot-revision",
        "--project-dir", str(project),
        "--round", str(round_n),
        "--manuscript", manuscript,
    )


def _diff(run_script, project, round_n="1", manuscript="manuscript-draft.md"):
    return run_script(
        TOOL, "diff-revision",
        "--project-dir", str(project),
        "--round", str(round_n),
        "--manuscript", manuscript,
    )


def test_revision_snapshot_bytes_unified_diff_and_no_change(tmp_path, run_script):
    project = tmp_path / "research"
    assert _init(run_script, project).returncode == 0
    real_rev = project / "13_revision"
    real_rev.mkdir()
    original = "line one\nline two\n"
    ms = _write_ms(project, original)
    snap = _snap(run_script, project)
    assert snap.returncode == 0, snap.stderr
    payload = json.loads(snap.stdout)
    assert payload["ok"] is True
    assert payload["idempotent"] is False
    before = project / "rehearsal" / "13_revision" / "round-1" / "manuscript-before.md"
    assert before.read_bytes() == original.encode("utf-8")
    meta = json.loads((project / "rehearsal" / "13_revision" / "round-1" / "snapshot.json").read_text())
    assert meta["watermark"].startswith("NOT REAL DATA")
    assert meta["original_path"] == "manuscript-draft.md"
    assert meta["before_sha256"] == hashlib.sha256(original.encode("utf-8")).hexdigest()
    again = _snap(run_script, project)
    assert again.returncode == 0
    assert json.loads(again.stdout)["idempotent"] is True
    assert before.read_bytes() == original.encode("utf-8")
    unchanged = _diff(run_script, project)
    assert unchanged.returncode == 0, unchanged.stderr
    record = json.loads(unchanged.stdout)
    assert record["changed"] is False
    assert (project / "rehearsal" / "13_revision" / "round-1" / "changes.diff").read_bytes() == b""
    ms.write_text("line one\nline two changed\n", encoding="utf-8")
    changed = _diff(run_script, project)
    assert changed.returncode == 0, changed.stderr
    diff_payload = json.loads(changed.stdout)
    assert diff_payload["changed"] is True
    diff_text = (project / "rehearsal" / "13_revision" / "round-1" / "changes.diff").read_text(encoding="utf-8")
    assert diff_text.startswith("--- ")
    assert "line two" in diff_text and "line two changed" in diff_text
    assert before.read_bytes() == original.encode("utf-8")
    assert list(real_rev.iterdir()) == []
    assert not (project / "11_manuscript").exists()


def test_revision_conflict_and_closed_unsnapshotted_round(tmp_path, run_script):
    project = tmp_path / "research"
    assert _init(run_script, project).returncode == 0
    ms = _write_ms(project, "first\n")
    assert _snap(run_script, project).returncode == 0
    stored = (project / "rehearsal" / "13_revision" / "round-1" / "manuscript-before.md").read_bytes()
    ms.write_text("second\n", encoding="utf-8")
    conflict = _snap(run_script, project)
    assert conflict.returncode == 2
    assert (project / "rehearsal" / "13_revision" / "round-1" / "manuscript-before.md").read_bytes() == stored

    closed = project / "rehearsal" / "13_revision" / "round-2"
    closed.mkdir(parents=True)
    (closed / "diff.md").write_text("Previous manuscript retained conceptually\n", encoding="utf-8")
    _write_ms(project, "later draft\n")
    refused = _snap(run_script, project, round_n="2")
    assert refused.returncode != 0
    assert not (closed / "snapshot.json").exists()
    assert not (closed / "manuscript-before.md").exists()


def test_revision_tamper_traversal_and_sibling_symlink(tmp_path, run_script):
    project = tmp_path / "research"
    assert _init(run_script, project).returncode == 0
    _write_ms(project, "keep me\n")
    assert _snap(run_script, project).returncode == 0
    before = project / "rehearsal" / "13_revision" / "round-1" / "manuscript-before.md"
    snapshot_bytes = (project / "rehearsal" / "13_revision" / "round-1" / "snapshot.json").read_bytes()
    before.write_bytes(b"tampered baseline\n")
    tampered = _diff(run_script, project)
    assert tampered.returncode != 0
    assert (project / "rehearsal" / "13_revision" / "round-1" / "snapshot.json").read_bytes() == snapshot_bytes

    trav = _snap(run_script, project, manuscript="../11_manuscript/manuscript.md")
    assert trav.returncode != 0
    sibling = project / "11_manuscript"
    sibling.mkdir()
    (sibling / "manuscript.md").write_text("real manuscript\n", encoding="utf-8")
    os.symlink(sibling / "manuscript.md", project / "rehearsal" / "linked.md")
    linked = _snap(run_script, project, manuscript="linked.md")
    assert linked.returncode != 0

    other = tmp_path / "research2"
    assert _init(run_script, other).returncode == 0
    _write_ms(other, "keep me\n")
    real_ms = other / "11_manuscript"
    real_ms.mkdir()
    os.symlink(real_ms, other / "rehearsal" / "13_revision")
    hijack = _snap(run_script, other, round_n="3")
    assert hijack.returncode != 0
    assert not (real_ms / "snapshot.json").exists()
    assert not (real_ms / "manuscript-before.md").exists()
    assert not (real_ms / "round-3").exists()


def test_revision_help_and_consent_required(tmp_path, run_script):
    help_proc = run_script(TOOL, "--help")
    assert help_proc.returncode == 0
    assert "snapshot-revision" in help_proc.stdout
    assert "diff-revision" in help_proc.stdout
    snap_help = run_script(TOOL, "snapshot-revision", "--help")
    assert snap_help.returncode == 0
    assert "--round" in snap_help.stdout and "--manuscript" in snap_help.stdout
    project = tmp_path / "research"
    project.mkdir()
    _write_ms(project, "no consent\n")
    missing = _snap(run_script, project)
    assert missing.returncode != 0
    assert not (project / "rehearsal" / "13_revision" / "round-1" / "snapshot.json").exists()
    zero = run_script(
        TOOL, "snapshot-revision",
        "--project-dir", str(project),
        "--round", "0",
        "--manuscript", "manuscript-draft.md",
    )
    assert zero.returncode != 0
