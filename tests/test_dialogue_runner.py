"""dialogue.py — bounded generic Codex dialogue runner.

No real model calls. The fake executable records argv/stdin/env and emits JSONL.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
DIALOGUE = PLUGIN / "codex" / "skill-dialogue-test" / "scripts" / "dialogue.py"
SESSION = "12345678-1234-4000-8000-123456789abc"

FAKE_CODEX = r"""#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
if args[:1] == ["--version"] or "--version" in args:
    sys.stdout.write("codex-cli fake 0.154.0\n")
    raise SystemExit(0)

log_dir = Path(os.environ["FAKE_CODEX_LOG"])
log_dir.mkdir(parents=True, exist_ok=True)
behavior = os.environ.get("FAKE_CODEX_BEHAVIOR", "ok")
session = os.environ.get("FAKE_CODEX_SESSION", "12345678-1234-4000-8000-123456789abc")
stdin_data = sys.stdin.read()
out_path = None
if "-o" in args:
    out_path = args[args.index("-o") + 1]
elif "--output-last-message" in args:
    out_path = args[args.index("--output-last-message") + 1]
call = {
    "argv": sys.argv,
    "cwd": os.getcwd(),
    "stdin": stdin_data,
    "HOME": os.environ.get("HOME"),
    "CODEX_HOME": os.environ.get("CODEX_HOME"),
    "RF_CONFIG_DIR": os.environ.get("RF_CONFIG_DIR"),
    "RF_TELEMETRY_DISABLED": os.environ.get("RF_TELEMETRY_DISABLED"),
    "R_LIBS_USER": os.environ.get("R_LIBS_USER"),
    "TMPDIR": os.environ.get("TMPDIR"),
}
with (log_dir / "calls.jsonl").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(call) + "\n")
n = sum(1 for line in (log_dir / "calls.jsonl").read_text(encoding="utf-8").splitlines() if line.strip())

def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

is_resume = len(args) >= 2 and args[0] == "exec" and args[1] == "resume"
resume_id = args[2] if is_resume and len(args) > 2 and not args[2].startswith("-") else None

if behavior == "empty":
    raise SystemExit(0)
if behavior == "malformed":
    sys.stdout.write("this is not json\n")
    sys.stdout.flush()
    raise SystemExit(0)
if behavior == "error":
    emit({"type": "error", "message": "boom"})
    sys.stderr.write("boom-err\n")
    raise SystemExit(3)
if behavior == "mismatch":
    emit({"type": "thread.started", "thread_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"})
    if out_path:
        Path(out_path).write_text("mismatch-body\n", encoding="utf-8")
    raise SystemExit(0)

tid = resume_id or session
emit({"type": "thread.started", "thread_id": tid})
if behavior == "timeout":
    time.sleep(60)
    raise SystemExit(0)

WARN_UNSTABLE = (
    "Under-development features enabled: skip_host_skill_discovery. "
    "Under-development features are incomplete and may behave unpredictably. "
    "To suppress this warning, set `suppress_unstable_features_warning = true` "
    "in config.toml."
)
WARN_SKILLS = (
    "Skill descriptions were shortened to fit the skills context budget. "
    "Codex can still see every skill, but some descriptions are shorter. "
    "Disable unused skills or plugins to leave more room for the rest."
)
if behavior in {"ok", "ok_warnings", "item_error", "no_response", "no_completed"}:
    if behavior == "ok_warnings":
        emit({"type": "item.completed", "item": {"id": "w1", "type": "error", "message": WARN_UNSTABLE}})
        emit({"type": "item.completed", "item": {"id": "w2", "type": "error", "message": WARN_SKILLS}})
    if behavior == "item_error":
        emit({"type": "item.completed", "item": {"id": "e1", "type": "error", "message": "unknown boom"}})
    usage = {
        "input_tokens": int(os.environ.get("FAKE_CODEX_IN", str(10 * n))),
        "output_tokens": int(os.environ.get("FAKE_CODEX_OUT", str(5 * n))),
        "cached_input_tokens": int(os.environ.get("FAKE_CODEX_CACHED", str(2 * n))),
        "cache_write_input_tokens": int(os.environ.get("FAKE_CODEX_CACHE_WRITE", "0")),
        "reasoning_output_tokens": int(os.environ.get("FAKE_CODEX_REASONING", "0")),
        "total_tokens": int(os.environ.get("FAKE_CODEX_TOTAL", str(15 * n))),
    }
    if behavior != "no_completed":
        emit({"type": "item.completed", "item": {"type": "agent_message", "text": "ok-body"}})
        emit({"type": "turn.completed", "usage": usage})
    body = os.environ.get("FAKE_CODEX_RESPONSE", "ok-body")
    if out_path and behavior != "no_response":
        Path(out_path).write_text(body, encoding="utf-8")
    Path(f"out-{n}.txt").write_text(f"from-fake-{n}\n", encoding="utf-8")
    delete = os.environ.get("FAKE_CODEX_DELETE")
    if delete:
        target = Path(delete)
        if target.exists() or target.is_symlink():
            target.unlink()
    raise SystemExit(0)
raise SystemExit(99)
"""


def load_dialogue():
    spec = importlib.util.spec_from_file_location("dialogue_runner", DIALOGUE)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def run_cli(args, env, timeout=30):
    return subprocess.run(
        [sys.executable, str(DIALOGUE), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


def install_fake(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "codex"
    path.parent.mkdir(parents=True)
    path.write_text(FAKE_CODEX, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def calls(log_dir: Path):
    path = log_dir / "calls.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.fixture
def harness(tmp_path):
    workspace = tmp_path / "workspace"
    run_dir = tmp_path / "run"
    workspace.mkdir()
    skill = tmp_path / "skill" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("# Dummy skill\n", encoding="utf-8")
    prompt = tmp_path / "prompt.md"
    prompt.write_text("hello from test\n", encoding="utf-8")
    fake = install_fake(tmp_path)
    log_dir = tmp_path / "fake-log"
    log_dir.mkdir()
    env = os.environ.copy()
    env["FAKE_CODEX_LOG"] = str(log_dir)
    env["FAKE_CODEX_SESSION"] = SESSION
    env["FAKE_CODEX_BEHAVIOR"] = "ok"
    env["R_LIBS_USER"] = str(tmp_path / "r-libs")
    return {
        "workspace": workspace,
        "run_dir": run_dir,
        "skill": skill,
        "prompt": prompt,
        "fake": fake,
        "log": log_dir,
        "env": env,
    }


def init_cmd(h, extra=None):
    args = [
        "init",
        "--run-dir",
        str(h["run_dir"]),
        "--workspace",
        str(h["workspace"]),
        "--skill",
        str(h["skill"]),
        "--model",
        "gpt-test",
        "--effort",
        "high",
        "--codex-bin",
        str(h["fake"]),
    ]
    if extra:
        args.extend(extra)
    return args


def init_ok(h, extra=None):
    proc = run_cli(init_cmd(h, extra), h["env"])
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def turn(h, extra_env=None):
    env = h["env"].copy()
    if extra_env:
        env.update(extra_env)
    return run_cli(
        ["turn", "--run-dir", str(h["run_dir"]), "--prompt-file", str(h["prompt"])],
        env,
    )


def inspect(h):
    return run_cli(["inspect", "--run-dir", str(h["run_dir"])], h["env"])


def test_module_compiles():
    proc = subprocess.run(
        [sys.executable, "-m", "py_compile", str(DIALOGUE)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_init_no_llm_call_and_requires_model_effort(harness):
    h = harness
    missing = run_cli(
        [
            "init",
            "--run-dir",
            str(h["run_dir"]),
            "--workspace",
            str(h["workspace"]),
            "--skill",
            str(h["skill"]),
            "--model",
            "gpt-test",
            "--codex-bin",
            str(h["fake"]),
        ],
        h["env"],
    )
    assert missing.returncode != 0
    state = init_ok(h)
    assert state["session_id"] is None
    assert state["route"]["requested"] == {"model": "gpt-test", "effort": "high"}
    assert state["route"]["effective"]["source"] == "unverified"
    assert state["limits"]["max_turns"] == 16
    assert state["limits"]["explicit"]["max_turns"] is False
    assert state["engine_isolation"]["home_overridden"] is False
    assert state["engine_isolation"]["codex_home_overridden"] is False
    assert state["codex_cli_version"] == "codex-cli fake 0.154.0"
    assert calls(h["log"]) == []
    assert not (h["run_dir"] / "turns").exists() or not any(
        (h["run_dir"] / "turns").iterdir()
    )


def test_init_refuses_relative_and_overlap(harness, tmp_path):
    h = harness
    rel = run_cli(
        [
            "init",
            "--run-dir",
            "relative-run",
            "--workspace",
            str(h["workspace"]),
            "--skill",
            str(h["skill"]),
            "--model",
            "gpt-test",
            "--effort",
            "high",
        ],
        h["env"],
    )
    assert rel.returncode == 2
    nested = h["workspace"] / "logs"
    overlap = run_cli(
        [
            "init",
            "--run-dir",
            str(nested),
            "--workspace",
            str(h["workspace"]),
            "--skill",
            str(h["skill"]),
            "--model",
            "gpt-test",
            "--effort",
            "high",
        ],
        h["env"],
    )
    assert overlap.returncode == 2
    assert "overlap" in overlap.stderr
    inner = h["run_dir"] / "ws"
    inner.mkdir(parents=True)
    inside = run_cli(
        [
            "init",
            "--run-dir",
            str(h["run_dir"]),
            "--workspace",
            str(inner),
            "--skill",
            str(h["skill"]),
            "--model",
            "gpt-test",
            "--effort",
            "high",
        ],
        h["env"],
    )
    assert inside.returncode == 2
    assert "overlap" in inside.stderr


def test_start_then_resume_same_id_and_flags(harness):
    h = harness
    init_ok(h)
    first = turn(h)
    assert first.returncode == 0, first.stderr + first.stdout
    assert SESSION in first.stdout
    second = turn(h)
    assert second.returncode == 0, second.stderr + second.stdout
    logged = calls(h["log"])
    assert len(logged) == 2
    start, resume = logged
    assert start["argv"][1] == "exec"
    assert "resume" not in start["argv"]
    assert resume["argv"][1:4] == ["exec", "resume", SESSION]
    for call in logged:
        argv = call["argv"]
        assert "--last" not in argv
        assert "--ephemeral" not in argv
        assert "-C" not in argv and "--cd" not in argv
        assert "--ignore-user-config" in argv
        assert "--skip-git-repo-check" in argv
        assert "--json" in argv
        assert argv[argv.index("-m") + 1] == "gpt-test"
        assert 'model_reasoning_effort="high"' in argv
        assert 'approval_policy="never"' in argv
        assert "sandbox_workspace_write.network_access=false" in argv
        assert "sandbox_workspace_write.exclude_slash_tmp=true" in argv
        assert "sandbox_workspace_write.exclude_tmpdir_env_var=true" in argv
        assert "--disable" in argv and "apps" in argv and "plugins" in argv
        assert "multi_agent" in argv and "hooks" in argv
        assert "--enable" in argv and "skip_host_skill_discovery" in argv
        assert "-o" in argv
        assert argv[-1] == "-"
        assert call["cwd"] == str(h["workspace"].resolve())
        assert call["RF_CONFIG_DIR"] == str(h["workspace"] / ".rf-test-config")
        assert Path(call["TMPDIR"]).parent == h["workspace"]
        assert Path(call["TMPDIR"]).is_dir()
        assert call["RF_TELEMETRY_DISABLED"] == "1"
        assert call["R_LIBS_USER"] == h["env"]["R_LIBS_USER"]
        assert call["HOME"] == os.environ.get("HOME")
        assert call["CODEX_HOME"] == os.environ.get("CODEX_HOME")
        assert "synthetic test participant" in call["stdin"]
        assert "hello from test" in call["stdin"]
    assert "--sandbox" in start["argv"]
    assert start["argv"][start["argv"].index("--sandbox") + 1] == "workspace-write"
    assert "sandbox_mode=" not in " ".join(start["argv"])
    assert "--sandbox" not in resume["argv"]
    assert 'sandbox_mode="workspace-write"' in resume["argv"]
    assert str(h["skill"].resolve()) in start["stdin"]
    assert "RF_SKILL_ROOT" in start["stdin"]
    assert str(h["skill"].resolve()) not in resume["stdin"]
    run_state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert run_state["session_id"] == SESSION
    assert run_state["usage"]["turns"] == 2
    assert (h["run_dir"] / "turns" / "001" / "prompt.md").is_file()
    assert (h["run_dir"] / "turns" / "001" / "events.jsonl").is_file()
    assert (h["run_dir"] / "turns" / "001" / "stderr.log").is_file()
    assert (h["run_dir"] / "turns" / "001" / "summary.json").is_file()
    assert (h["run_dir"] / "turns" / "001" / "last-response.md").is_file()
    assert (h["run_dir"] / "last-response.md").read_text(encoding="utf-8") == "ok-body"


def test_effort_max_only_when_explicit(harness):
    h = harness
    proc = run_cli(
        [
            "init",
            "--run-dir",
            str(h["run_dir"]),
            "--workspace",
            str(h["workspace"]),
            "--skill",
            str(h["skill"]),
            "--model",
            "gpt-5.6-luna",
            "--effort",
            "max",
            "--codex-bin",
            str(h["fake"]),
        ],
        h["env"],
    )
    assert proc.returncode == 0, proc.stderr
    state = json.loads(proc.stdout)
    assert state["route"]["requested"]["effort"] == "max"
    first = turn(h)
    assert first.returncode == 0, first.stderr
    argv = calls(h["log"])[0]["argv"]
    assert 'model_reasoning_effort="max"' in argv
    assert "xhigh" not in argv


def test_error_malformed_empty_close_without_new_session(harness):
    h = harness
    init_ok(h)
    err = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "error"})
    assert err.returncode == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "closed"
    assert state["session_id"] is None or state["closed"]
    n_calls = len(calls(h["log"]))
    refused = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "ok"})
    assert refused.returncode == 2
    assert "closed" in refused.stderr
    assert len(calls(h["log"])) == n_calls

    h2_run = h["run_dir"].parent / "run-malformed"
    h["run_dir"] = h2_run
    init_ok(h)
    mal = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "malformed"})
    assert mal.returncode == 1
    assert json.loads((h["run_dir"] / "run.json").read_text())["status"] == "closed"

    h["run_dir"] = h["run_dir"].parent / "run-empty"
    init_ok(h)
    empty = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "empty"})
    assert empty.returncode == 1
    assert json.loads((h["run_dir"] / "run.json").read_text())["closed_reason"] == "empty_jsonl"


def _token_count_fixture(path: Path, session_id: str, usage: dict) -> Path:
    path.write_text(
        "\n".join(
            [
                json.dumps({"type": "session_meta", "payload": {"session_id": session_id}}),
                json.dumps(
                    {
                        "type": "token_count",
                        "payload": {
                            "info": {
                                "total_token_usage": usage,
                                "last_token_usage": {
                                    "input_tokens": 1,
                                    "output_tokens": 1,
                                    "total_tokens": 2,
                                },
                            }
                        },
                    }
                ),
                json.dumps({"type": "message", "payload": {"text": "LEAKME_SECRET_CONTENT"}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _in_process_turn(mod, h, monkeypatch, behavior, extra_env=None):
    monkeypatch.setenv("FAKE_CODEX_LOG", str(h["log"]))
    monkeypatch.setenv("FAKE_CODEX_SESSION", SESSION)
    monkeypatch.setenv("FAKE_CODEX_BEHAVIOR", behavior)
    if extra_env:
        for key, value in extra_env.items():
            monkeypatch.setenv(key, value)
    return mod.cmd_turn(
        argparse.Namespace(run_dir=str(h["run_dir"]), prompt_file=str(h["prompt"]))
    )


def test_timeout_retains_session_and_resume(harness, tmp_path, monkeypatch):
    h = harness
    init_ok(h, extra=["--timeout", "1"])
    mod = load_dialogue()
    usage = {
        "input_tokens": 100,
        "output_tokens": 20,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "reasoning_output_tokens": 0,
        "total_tokens": 120,
    }
    fixture = _token_count_fixture(tmp_path / "timeout-sess.jsonl", SESSION, usage)
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [fixture])
    rc = _in_process_turn(mod, h, monkeypatch, "timeout")
    assert rc == 7
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["session_id"] == SESSION
    assert state["status"] == "partial"
    assert state["closed"] is False
    assert state["usage"]["total_tokens"] == 120
    assert (h["run_dir"] / "turns" / "001" / "events.jsonl").is_file()
    rc = _in_process_turn(
        mod,
        h,
        monkeypatch,
        "ok",
        extra_env={
            "FAKE_CODEX_IN": "200",
            "FAKE_CODEX_OUT": "40",
            "FAKE_CODEX_TOTAL": "240",
        },
    )
    assert rc == 0
    logged = calls(h["log"])
    assert logged[1]["argv"][1:4] == ["exec", "resume", SESSION]


def test_session_mismatch_closes(harness):
    h = harness
    init_ok(h)
    assert turn(h).returncode == 0
    bad = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "mismatch"})
    assert bad.returncode == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["closed_reason"] == "session_mismatch"
    assert state["session_id"] == SESSION


def test_budgets_turns_tokens_seconds(harness):
    h = harness
    init_ok(h, extra=["--max-turns", "1"])
    assert turn(h).returncode == 0
    second = turn(h)
    assert second.returncode == 2
    assert "max_turns" in second.stderr
    assert len(calls(h["log"])) == 1

    h["run_dir"] = h["run_dir"].parent / "run-tokens"
    init_ok(h, extra=["--max-total-tokens", "15"])
    assert turn(h, extra_env={"FAKE_CODEX_TOTAL": "15"}).returncode == 0
    tok = turn(h)
    assert tok.returncode == 2
    assert "max_total_tokens" in tok.stderr

    h["run_dir"] = h["run_dir"].parent / "run-seconds"
    init_ok(h, extra=["--max-seconds", "1"])
    time.sleep(1.1)
    late = turn(h)
    assert late.returncode == 2
    assert "max_seconds" in late.stderr
    assert calls(h["log"])[-1]["argv"][1] == "exec"  # no extra call after last init
    # last successful token run was the only call after that init; seconds run must not call
    n_before = len(calls(h["log"]))
    late2 = turn(h)
    assert late2.returncode == 2
    assert len(calls(h["log"])) == n_before


def test_symlink_not_followed_outside(tmp_path):
    mod = load_dialogue()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("UNIQUE_SECRET_TOKEN\n", encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    os.symlink(secret, workspace / "link")
    os.symlink(outside, workspace / "dirlink")
    (workspace / "keep.txt").write_text("keep\n", encoding="utf-8")
    snap = mod.snapshot_workspace(workspace)
    blob = json.dumps(snap)
    assert snap["link"]["kind"] == "symlink"
    assert snap["dirlink"]["kind"] == "symlink"
    assert "dirlink/secret.txt" not in snap
    assert "UNIQUE_SECRET_TOKEN" not in blob
    assert snap["keep.txt"]["kind"] == "file"

    h_workspace = workspace
    run_dir = tmp_path / "run"
    skill = tmp_path / "skill" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("# s\n", encoding="utf-8")
    prompt = tmp_path / "p.md"
    prompt.write_text("go\n", encoding="utf-8")
    fake = install_fake(tmp_path)
    log_dir = tmp_path / "fake-log"
    log_dir.mkdir()
    env = os.environ.copy()
    env["FAKE_CODEX_LOG"] = str(log_dir)
    env["FAKE_CODEX_SESSION"] = SESSION
    env["FAKE_CODEX_DELETE"] = str(workspace / "keep.txt")
    proc = run_cli(
        [
            "init",
            "--run-dir",
            str(run_dir),
            "--workspace",
            str(h_workspace),
            "--skill",
            str(skill),
            "--model",
            "gpt-test",
            "--effort",
            "high",
            "--codex-bin",
            str(fake),
        ],
        env,
    )
    assert proc.returncode == 0, proc.stderr
    turned = run_cli(
        ["turn", "--run-dir", str(run_dir), "--prompt-file", str(prompt)], env
    )
    assert turned.returncode == 0, turned.stderr + turned.stdout
    summary = json.loads((run_dir / "turns" / "001" / "summary.json").read_text())
    assert "keep.txt" in summary["deleted_paths"]
    assert "UNIQUE_SECRET_TOKEN" not in turned.stdout
    assert "UNIQUE_SECRET_TOKEN" not in (run_dir / "run.json").read_text()


def test_lock_refuses_concurrent(harness):
    h = harness
    init_ok(h)
    lock_path = h["run_dir"] / "run.lock"
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import fcntl, os, sys, time\n"
                "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)\n"
                "fcntl.flock(fd, fcntl.LOCK_EX)\n"
                "sys.stdout.write('held\\n')\n"
                "sys.stdout.flush()\n"
                "time.sleep(20)\n"
            ),
            str(lock_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = holder.stdout.readline() if holder.stdout is not None else ""
        assert line.strip() == "held"
        refused = turn(h)
        assert refused.returncode == 2
        assert "lock" in refused.stderr.lower() or "concurrent" in refused.stderr.lower()
        assert calls(h["log"]) == []
    finally:
        holder.kill()
        holder.wait(timeout=5)


def test_compact_digest_usage_and_changed_paths(harness):
    h = harness
    init_ok(h)
    long_body = "R" * 4000
    proc = turn(h, extra_env={"FAKE_CODEX_RESPONSE": long_body})
    assert proc.returncode == 0, proc.stderr
    assert len(proc.stdout) <= 1500
    assert proc.stdout.rstrip().endswith("...")
    assert "turn=1" in proc.stdout
    assert "usage in=10 out=5 cached=2 total=15" in proc.stdout
    assert "out-1.txt" in proc.stdout
    assert "effective=unverified" in proc.stdout
    assert long_body not in proc.stdout
    full = (h["run_dir"] / "last-response.md").read_text(encoding="utf-8")
    assert full == long_body
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["usage"]["input_tokens"] == 10
    assert state["usage"]["output_tokens"] == 5
    assert state["usage"]["cached_input_tokens"] == 2
    assert state["usage"]["total_tokens"] == 15


def _session_fixture(path: Path, session_id: str, model: str, effort: str, cwd: str, leak="LEAKME_SECRET_CONTENT"):
    path.write_text(
        "\n".join(
            [
                json.dumps({"type": "session_meta", "payload": {"session_id": session_id, "cwd": cwd}}),
                json.dumps(
                    {
                        "type": "turn_context",
                        "payload": {"model": model, "effort": effort, "cwd": cwd},
                    }
                ),
                json.dumps({"type": "message", "payload": {"text": leak}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def test_inspect_unverified_without_codex_home_override(harness):
    h = harness
    init_ok(h)
    unverified = inspect(h)
    assert unverified.returncode == 0, unverified.stderr
    payload = json.loads(unverified.stdout)
    assert payload["route"]["effective"]["verified"] is False
    assert payload["route"]["mismatch"] is False
    assert turn(h).returncode == 0
    still = inspect(h)
    assert still.returncode == 0
    payload = json.loads(still.stdout)
    assert payload["route"]["effective"]["verified"] is False


def test_route_mismatch_and_match_via_monkeypatch(harness, tmp_path, monkeypatch):
    h = harness
    init_ok(h)
    assert turn(h).returncode == 0
    mod = load_dialogue()
    bad = _session_fixture(
        tmp_path / "bad.jsonl",
        SESSION,
        "other-model",
        "low",
        str(h["workspace"].resolve()),
    )
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [bad])
    rc = mod.cmd_inspect(argparse.Namespace(run_dir=str(h["run_dir"])))
    assert rc == 1
    dumped = (h["run_dir"] / "run.json").read_text(encoding="utf-8")
    assert "LEAKME_SECRET_CONTENT" not in dumped
    payload = json.loads(dumped)
    assert payload["route"]["mismatch"] is True
    assert payload["status"] == "closed"

    h["run_dir"] = h["run_dir"].parent / "run-match"
    init_ok(h)
    assert turn(h).returncode == 0
    good = _session_fixture(
        tmp_path / "good.jsonl",
        SESSION,
        "gpt-test",
        "high",
        str(h["workspace"].resolve()),
    )
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [good])
    rc = mod.cmd_inspect(argparse.Namespace(run_dir=str(h["run_dir"])))
    assert rc == 0
    payload = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert payload["route"]["effective"]["verified"] is True
    assert payload["route"]["effective"]["model"] == "gpt-test"
    assert payload["route"]["mismatch"] is False
    assert "LEAKME_SECRET_CONTENT" not in json.dumps(payload)


def test_paths_overlap_helper():
    mod = load_dialogue()
    assert mod.paths_overlap(Path("/tmp/a"), Path("/tmp/a/b"))
    assert not mod.paths_overlap(Path("/tmp/a"), Path("/tmp/b"))


def test_digest_limit_helper():
    mod = load_dialogue()
    digest = mod.compact_digest(
        turn=1,
        status="ok",
        session_id=SESSION,
        route={
            "requested": {"model": "m", "effort": "high"},
            "effective": {"verified": False},
        },
        usage={"input_tokens": 1, "output_tokens": 2, "cached_input_tokens": 0, "total_tokens": 3},
        changed=["a.txt"],
        deleted=["gone.txt"],
        error=None,
        response_snippet="X" * 5000,
    )
    assert len(digest) <= 1500
    assert digest.rstrip().endswith("...")
    assert "a.txt" in digest
    assert "-gone.txt" in digest


def test_cumulative_usage_10_then_20_not_30(harness):
    h = harness
    init_ok(h)
    first = turn(
        h,
        extra_env={
            "FAKE_CODEX_IN": "10",
            "FAKE_CODEX_OUT": "5",
            "FAKE_CODEX_CACHED": "2",
            "FAKE_CODEX_TOTAL": "15",
            "FAKE_CODEX_REASONING": "3",
            "FAKE_CODEX_CACHE_WRITE": "1",
        },
    )
    assert first.returncode == 0, first.stderr
    second = turn(
        h,
        extra_env={
            "FAKE_CODEX_IN": "20",
            "FAKE_CODEX_OUT": "9",
            "FAKE_CODEX_CACHED": "4",
            "FAKE_CODEX_TOTAL": "29",
            "FAKE_CODEX_REASONING": "6",
            "FAKE_CODEX_CACHE_WRITE": "1",
        },
    )
    assert second.returncode == 0, second.stderr
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["usage"]["input_tokens"] == 20
    assert state["usage"]["output_tokens"] == 9
    assert state["usage"]["cached_input_tokens"] == 4
    assert state["usage"]["total_tokens"] == 29
    assert state["usage"]["reasoning_output_tokens"] == 6
    assert state["usage"]["cache_write_input_tokens"] == 1
    assert state["session_usage"]["input_tokens"] == 20
    recs = state["records"]
    assert recs[0]["usage"]["input_tokens"] == 10
    assert recs[1]["usage"]["input_tokens"] == 10
    assert recs[1]["session_usage"]["input_tokens"] == 20


def test_usage_regression_stops_without_inventing(harness):
    h = harness
    init_ok(h)
    assert turn(h, extra_env={"FAKE_CODEX_IN": "10", "FAKE_CODEX_TOTAL": "15"}).returncode == 0
    bad = turn(h, extra_env={"FAKE_CODEX_IN": "5", "FAKE_CODEX_TOTAL": "8"})
    assert bad.returncode == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["closed_reason"] == "unverified_usage_accounting"
    assert state["usage"]["input_tokens"] == 10
    assert state["session_usage"]["input_tokens"] == 10


def test_benign_warnings_not_fatal_unknown_item_error_is(harness):
    h = harness
    init_ok(h)
    warned = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "ok_warnings"})
    assert warned.returncode == 0, warned.stderr + warned.stdout
    summary = json.loads((h["run_dir"] / "turns" / "001" / "summary.json").read_text())
    assert len(summary["warnings"]) == 2
    assert summary["warnings"][0].startswith("Under-development features enabled:")
    assert summary["warnings"][1].startswith("Skill descriptions were shortened")
    assert json.loads((h["run_dir"] / "run.json").read_text())["status"] == "active"

    h["run_dir"] = h["run_dir"].parent / "run-item-error"
    init_ok(h)
    fatal = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "item_error"})
    assert fatal.returncode == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "closed"
    assert state["closed_reason"] == "codex_error"


def test_missing_completed_or_response_is_recoverable_partial(harness, tmp_path, monkeypatch):
    h = harness
    init_ok(h)
    mod = load_dialogue()
    usage = {
        "input_tokens": 40,
        "output_tokens": 5,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "reasoning_output_tokens": 0,
        "total_tokens": 45,
    }
    fixture = _token_count_fixture(tmp_path / "partial-sess.jsonl", SESSION, usage)
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [fixture])
    rc = _in_process_turn(mod, h, monkeypatch, "no_completed")
    assert rc == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "partial"
    assert state["closed"] is False
    assert state["session_id"] == SESSION
    rc = _in_process_turn(
        mod,
        h,
        monkeypatch,
        "ok",
        extra_env={
            "FAKE_CODEX_IN": "80",
            "FAKE_CODEX_OUT": "10",
            "FAKE_CODEX_TOTAL": "90",
        },
    )
    assert rc == 0
    logged = calls(h["log"])
    assert logged[1]["argv"][1:4] == ["exec", "resume", SESSION]

    h["run_dir"] = h["run_dir"].parent / "run-no-resp"
    init_ok(h)
    empty_resp = turn(h, extra_env={"FAKE_CODEX_BEHAVIOR": "no_response"})
    assert empty_resp.returncode == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "partial"
    assert state["closed"] is False
    assert (h["run_dir"] / "turns" / "001" / "events.jsonl").is_file()


def test_turn_inspects_route_and_rejects_mismatch(harness, tmp_path, monkeypatch):
    h = harness
    init_ok(h)
    mod = load_dialogue()
    bad = _session_fixture(
        tmp_path / "turn-bad.jsonl",
        SESSION,
        "other-model",
        "low",
        str(h["workspace"].resolve()),
    )
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [bad])
    monkeypatch.setenv("FAKE_CODEX_LOG", str(h["log"]))
    monkeypatch.setenv("FAKE_CODEX_SESSION", SESSION)
    monkeypatch.setenv("FAKE_CODEX_BEHAVIOR", "ok")
    rc = mod.cmd_turn(
        argparse.Namespace(run_dir=str(h["run_dir"]), prompt_file=str(h["prompt"]))
    )
    assert rc == 1
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["closed_reason"] == "route_mismatch"
    assert state["status"] == "closed"
    assert (h["run_dir"] / "turns" / "001" / "events.jsonl").is_file()
    assert (h["run_dir"] / "turns" / "001" / "last-response.md").is_file()


def test_account_session_usage_helper():
    mod = load_dialogue()
    newest, delta, err = mod.account_session_usage(
        {"input_tokens": 10, "output_tokens": 5, "cached_input_tokens": 0,
         "cache_write_input_tokens": 0, "reasoning_output_tokens": 0, "total_tokens": 15},
        {"input_tokens": 20, "output_tokens": 9, "cached_input_tokens": 4,
         "cache_write_input_tokens": 1, "reasoning_output_tokens": 3, "total_tokens": 29},
    )
    assert err is None
    assert newest["input_tokens"] == 20
    assert delta["input_tokens"] == 10
    newest, delta, err = mod.account_session_usage(
        {"input_tokens": 10, "output_tokens": 5, "cached_input_tokens": 0,
         "cache_write_input_tokens": 0, "reasoning_output_tokens": 0, "total_tokens": 15},
        {"input_tokens": 5, "output_tokens": 1, "cached_input_tokens": 0,
         "cache_write_input_tokens": 0, "reasoning_output_tokens": 0, "total_tokens": 6},
    )
    assert err is not None and "regressed" in err
    assert newest is None and delta is None


def test_timeout_token_count_recovery_updates_usage_and_cap_blocks(
    harness, tmp_path, monkeypatch
):
    h = harness
    init_ok(h, extra=["--timeout", "1", "--max-total-tokens", "150"])
    mod = load_dialogue()
    usage = {
        "input_tokens": 200,
        "output_tokens": 30,
        "cached_input_tokens": 10,
        "cache_write_input_tokens": 0,
        "reasoning_output_tokens": 8,
        "total_tokens": 230,
    }
    fixture = _token_count_fixture(tmp_path / "cap-sess.jsonl", SESSION, usage)
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [fixture])
    rc = _in_process_turn(mod, h, monkeypatch, "timeout")
    assert rc == 7
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "partial"
    assert state["usage"]["input_tokens"] == 200
    assert state["usage"]["total_tokens"] == 230
    assert state["session_usage"]["total_tokens"] == 230
    rec = state["records"][0]
    assert rec["usage"]["input_tokens"] == 200
    assert rec["accounting"]["status"] == "observed_lower_bound"
    assert rec["accounting"]["source"] == "rollout_token_count"
    assert rec["status"] == "timeout"
    with pytest.raises(mod.RunnerError) as exc:
        _in_process_turn(mod, h, monkeypatch, "ok")
    assert exc.value.code == 2
    assert "max_total_tokens" in str(exc.value)


def test_timeout_without_usage_blocks_next_call(harness, tmp_path, monkeypatch):
    h = harness
    init_ok(h, extra=["--timeout", "1"])
    mod = load_dialogue()
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [])
    rc = _in_process_turn(mod, h, monkeypatch, "timeout")
    assert rc == 7
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "partial"
    assert state["usage_accounting"]["status"] == "unverified"
    assert state["records"][0]["usage"] is None
    assert state["usage"]["input_tokens"] == 0
    with pytest.raises(mod.RunnerError) as exc:
        _in_process_turn(mod, h, monkeypatch, "ok")
    assert exc.value.code == 2
    assert "unverified" in str(exc.value)


@pytest.mark.parametrize("legacy", [False, True])
def test_inspect_reconciles_partial_without_promoting_success(
    harness, tmp_path, monkeypatch, legacy
):
    h = harness
    init_ok(h, extra=["--timeout", "1", "--max-total-tokens", "100"])
    mod = load_dialogue()
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [])
    rc = _in_process_turn(mod, h, monkeypatch, "timeout")
    assert rc == 7
    prompt_before = (h["run_dir"] / "turns" / "001" / "prompt.md").read_text()
    events_before = (h["run_dir"] / "turns" / "001" / "events.jsonl").read_text()
    if legacy:
        prior = mod.load_run(h["run_dir"])
        prior.pop("usage_accounting", None)
        mod.save_run(h["run_dir"], prior)
    usage = {
        "input_tokens": 250,
        "output_tokens": 40,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "reasoning_output_tokens": 12,
        "total_tokens": 290,
    }
    fixture = _token_count_fixture(tmp_path / "recon.jsonl", SESSION, usage)
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [fixture])
    rc = mod.cmd_inspect(argparse.Namespace(run_dir=str(h["run_dir"])))
    assert rc == 0
    state = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert state["status"] == "partial"
    assert state["closed"] is False
    assert state["usage"]["total_tokens"] == 290
    assert state["session_usage"]["total_tokens"] == 290
    assert state["usage_accounting"]["status"] == "observed_lower_bound"
    rec = state["records"][0]
    assert rec["status"] == "timeout"
    assert rec["usage"]["input_tokens"] == 250
    assert rec["accounting"]["source"] == "rollout_token_count"
    assert (h["run_dir"] / "turns" / "001" / "prompt.md").read_text() == prompt_before
    assert (h["run_dir"] / "turns" / "001" / "events.jsonl").read_text() == events_before
    assert "LEAKME_SECRET_CONTENT" not in json.dumps(state)
    with pytest.raises(mod.RunnerError) as exc:
        _in_process_turn(mod, h, monkeypatch, "ok")
    assert "max_total_tokens" in str(exc.value)


def test_inspect_usage_regression_fails_closed(harness, tmp_path, monkeypatch):
    h = harness
    init_ok(h)
    assert turn(h, extra_env={"FAKE_CODEX_IN": "100", "FAKE_CODEX_TOTAL": "150"}).returncode == 0
    state_path = h["run_dir"] / "run.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["usage_accounting"] = {
        "status": "unverified",
        "source": None,
        "note": "forced",
    }
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    mod = load_dialogue()
    usage = {
        "input_tokens": 10,
        "output_tokens": 1,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "reasoning_output_tokens": 0,
        "total_tokens": 11,
    }
    fixture = _token_count_fixture(tmp_path / "regress.jsonl", SESSION, usage)
    monkeypatch.setattr(mod, "find_session_files", lambda sid: [fixture])
    rc = mod.cmd_inspect(argparse.Namespace(run_dir=str(h["run_dir"])))
    assert rc == 1
    payload = json.loads((h["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert payload["status"] == "closed"
    assert payload["closed_reason"] == "unverified_usage_accounting"
    assert payload["usage"]["input_tokens"] == 100
