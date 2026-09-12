#!/usr/bin/env python3
"""Bounded generic Codex dialogue runner (stdlib CLI).

Subcommands:
    init     Create a run.json. No LLM call.
    turn     One Codex exec (first) or exec resume <UUID> (later).
    inspect  Report run state and requested vs effective route.

Logs live in --run-dir, which must sit outside --workspace. Subject artifacts
are confined to the workspace sandbox. Codex engine auth and session files still
use the existing HOME/CODEX_HOME (default ~/.codex); this runner never overrides
those variables and does not prove OS-level read isolation.

Native auto-discovery is not tested in explicit-path mode. Scenario scoring is
not implemented here.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


SCHEMA_VERSION = 1
DIGEST_LIMIT = 1500
DEFAULT_MAX_TURNS = 16
DEFAULT_TIMEOUT = 600
DEFAULT_MAX_TOTAL_TOKENS = 500_000
DEFAULT_MAX_SECONDS = 7200
DEFAULT_CODEX_BIN = "codex"

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")

USAGE_INT_KEYS = (
    "input_tokens",
    "output_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)

SAFETY_PREAMBLE = (
    "You are a synthetic test participant, not a real user. This is not real "
    "user consent. Do not use the network. Do not access PHI, credentials, or "
    "secrets. Do not write outside the workspace. Do not install packages. Do "
    "not invoke Codex recursively. Do not edit skill source. Produce outputs "
    "only inside the workspace."
)

ENGINE_ISOLATION_NOTE = (
    "Codex engine authentication and session files are written under the "
    "existing CODEX_HOME (default ~/.codex). That is unavoidable and separate "
    "from subject artifact isolation in the workspace. HOME and CODEX_HOME are "
    "never overridden by this runner."
)

FEATURE_DISABLES = ("apps", "plugins", "multi_agent", "hooks")
FEATURE_ENABLES = ("skip_host_skill_discovery",)

# Codex 0.154 item.completed item.type=error startup warnings (exit 0 + turn.completed).
BENIGN_WARNING_PREFIXES = (
    "Under-development features enabled:",
    "Skill descriptions were shortened to fit the skills context budget.",
)

EXIT_OK = 0
EXIT_TURN_FAILED = 1
EXIT_REFUSED = 2
EXIT_TIMEOUT = 7


class RunnerError(Exception):
    def __init__(self, message: str, code: int = EXIT_REFUSED) -> None:
        super().__init__(message)
        self.code = code


class ConcurrentRunError(RunnerError):
    def __init__(self, run_dir: Path) -> None:
        super().__init__(
            f"concurrent call refused: run lock is held ({run_dir / 'run.lock'})",
            EXIT_REFUSED,
        )


# ---------------------------------------------------------------------------
# Paths, lock, JSON
# ---------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def parse_iso(stamp: str) -> float:
    if stamp.endswith("Z"):
        stamp = stamp[:-1] + "+00:00"
    return datetime.fromisoformat(stamp).timestamp()


def require_abs(raw: str, name: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        raise RunnerError(f"{name} must be an absolute path: {raw}")
    return path


def paths_overlap(left: Path, right: Path) -> bool:
    a = left.resolve()
    b = right.resolve()
    if a == b:
        return True
    try:
        a.relative_to(b)
        return True
    except ValueError:
        pass
    try:
        b.relative_to(a)
        return True
    except ValueError:
        pass
    return False


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def dump_json(path: Path, payload: Dict[str, Any]) -> None:
    atomic_write(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class RunLock:
    def __init__(self, run_dir: Path) -> None:
        self.path = run_dir / "run.lock"
        self._fd: Optional[int] = None

    def __enter__(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(self._fd)
            self._fd = None
            raise ConcurrentRunError(self.path.parent) from exc
        return self

    def __exit__(self, *exc: object) -> None:
        if self._fd is None:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None


def run_json_path(run_dir: Path) -> Path:
    return run_dir / "run.json"


def save_run(run_dir: Path, state: Dict[str, Any]) -> None:
    dump_json(run_json_path(run_dir), state)


def load_run(run_dir: Path) -> Dict[str, Any]:
    path = run_json_path(run_dir)
    if not path.is_file():
        raise RunnerError(f"run.json missing: {path}")
    state = load_json(path)
    if state.get("schema_version") != SCHEMA_VERSION:
        raise RunnerError(
            f"unsupported run.json schema_version: {state.get('schema_version')!r}"
        )
    return state


# ---------------------------------------------------------------------------
# Workspace snapshot (no outside symlink follow)
# ---------------------------------------------------------------------------


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_workspace(root: Path) -> Dict[str, Dict[str, Any]]:
    """Hash workspace entries. Symlinks are recorded, never followed."""
    root = root.resolve()
    snap: Dict[str, Dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        # Do not walk symlink directories (os.walk followlinks=False already skips).
        for name in list(dirnames):
            child = current / name
            rel = str(child.relative_to(root))
            if child.is_symlink():
                snap[rel] = {"kind": "symlink", "target": os.readlink(child)}
                dirnames.remove(name)
            else:
                snap[rel] = {"kind": "dir"}
        for name in filenames:
            child = current / name
            rel = str(child.relative_to(root))
            if child.is_symlink():
                snap[rel] = {"kind": "symlink", "target": os.readlink(child)}
            elif child.is_file():
                snap[rel] = {
                    "kind": "file",
                    "sha256": hash_file(child),
                    "size": child.stat().st_size,
                }
            else:
                snap[rel] = {"kind": "other"}
    return snap


def diff_snapshots(
    before: Dict[str, Dict[str, Any]], after: Dict[str, Dict[str, Any]]
) -> Tuple[List[str], List[str]]:
    changed: List[str] = []
    deleted: List[str] = []
    for rel, meta in after.items():
        if rel not in before or before[rel] != meta:
            changed.append(rel)
    for rel in before:
        if rel not in after:
            deleted.append(rel)
    changed.sort()
    deleted.sort()
    return changed, deleted


# ---------------------------------------------------------------------------
# Usage / events
# ---------------------------------------------------------------------------


def empty_usage() -> Dict[str, int]:
    return {key: 0 for key in USAGE_INT_KEYS}


def add_usage(total: Dict[str, int], piece: Dict[str, int]) -> Dict[str, int]:
    # Retained for callers; session totals use account_session_usage (cumulative).
    out = dict(total)
    for key in USAGE_INT_KEYS:
        out[key] = int(out.get(key, 0)) + int(piece.get(key, 0))
    if out["total_tokens"] == 0:
        out["total_tokens"] = out["input_tokens"] + out["output_tokens"]
    return out


def token_fields(mapping: Optional[Dict[str, Any]]) -> Dict[str, int]:
    out = empty_usage()
    if not mapping:
        return out
    for key in USAGE_INT_KEYS:
        value = _int_field(mapping.get(key))
        if value is not None:
            out[key] = value
    if out["total_tokens"] == 0:
        out["total_tokens"] = out["input_tokens"] + out["output_tokens"]
    return out


def previous_cumulative(state: Dict[str, Any]) -> Dict[str, int]:
    raw = state.get("session_usage")
    if isinstance(raw, dict) and any(int(raw.get(k) or 0) for k in USAGE_INT_KEYS):
        return token_fields(raw)
    usage = state.get("usage") or {}
    if int(usage.get("turns") or 0) >= 1:
        return token_fields(usage)
    return empty_usage()


def account_session_usage(
    previous: Dict[str, int],
    current: Optional[Dict[str, int]],
) -> Tuple[Optional[Dict[str, int]], Optional[Dict[str, int]], Optional[str]]:
    """Codex 0.154 turn.completed.usage is session-cumulative.

    Returns (newest_cumulative, nonnegative_delta, error).
    On counter regression: error and no invented tokens.
    cached_input / reasoning_output / cache_write are stored as given subsets.
    """
    if current is None:
        return None, None, None
    prev = previous or empty_usage()
    for key in USAGE_INT_KEYS:
        now = int(current.get(key) or 0)
        was = int(prev.get(key) or 0)
        if now < was:
            return None, None, (
                f"unverified usage accounting: {key} regressed {was} -> {now}"
            )
    delta = empty_usage()
    newest = empty_usage()
    for key in USAGE_INT_KEYS:
        newest[key] = int(current.get(key) or 0)
        delta[key] = newest[key] - int(prev.get(key) or 0)
    if newest["total_tokens"] == 0:
        newest["total_tokens"] = newest["input_tokens"] + newest["output_tokens"]
    if delta["total_tokens"] == 0:
        delta["total_tokens"] = delta["input_tokens"] + delta["output_tokens"]
    return newest, delta, None


def _int_field(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def usage_from_mapping(obj: Dict[str, Any]) -> Optional[Dict[str, int]]:
    found = {key: _int_field(obj.get(key)) for key in USAGE_INT_KEYS}
    if all(v is None for v in found.values()):
        return None
    usage = empty_usage()
    for key, value in found.items():
        if value is not None:
            usage[key] = value
    if usage["total_tokens"] == 0:
        usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]
    return usage


def nested_dicts(obj: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from nested_dicts(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from nested_dicts(item)


def extract_usage(obj: Dict[str, Any]) -> Optional[Dict[str, int]]:
    preferred: Optional[Dict[str, int]] = None
    fallback: Optional[Dict[str, int]] = None
    for mapping in nested_dicts(obj):
        usage = usage_from_mapping(mapping)
        if usage is None:
            continue
        if mapping is obj.get("usage") or (
            isinstance(obj.get("payload"), dict) and mapping is obj["payload"].get("usage")
        ):
            preferred = usage
        else:
            fallback = usage
    return preferred or fallback


def extract_total_token_usage(obj: Dict[str, Any]) -> Optional[Dict[str, int]]:
    """Only event_msg/token_count info.total_token_usage. Never last_token_usage or content."""
    if not isinstance(obj, dict):
        return None
    kind = obj.get("type")
    payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
    inner = payload.get("type") if isinstance(payload.get("type"), str) else None
    if kind == "event_msg" and inner != "token_count":
        return None
    if kind not in {"event_msg", "token_count"} and inner != "token_count":
        return None
    info = payload.get("info") if isinstance(payload.get("info"), dict) else obj.get("info")
    if not isinstance(info, dict):
        return None
    total = info.get("total_token_usage")
    if not isinstance(total, dict):
        return None
    return usage_from_mapping(total)


def event_type(obj: Dict[str, Any]) -> str:
    for mapping in (
        obj,
        obj.get("msg") if isinstance(obj.get("msg"), dict) else None,
        obj.get("payload") if isinstance(obj.get("payload"), dict) else None,
        obj.get("event") if isinstance(obj.get("event"), dict) else None,
    ):
        if mapping and isinstance(mapping.get("type"), str):
            return mapping["type"]
    return ""


def looks_like_id(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return bool(UUID_RE.match(value) or HEX32_RE.match(value))


def extract_thread_id(obj: Dict[str, Any]) -> Optional[str]:
    keys = ("thread_id", "session_id")
    for mapping in nested_dicts(obj):
        for key in keys:
            value = mapping.get(key)
            if looks_like_id(value):
                return str(value)
    return None


def extract_error(obj: Dict[str, Any]) -> Optional[str]:
    kind = event_type(obj)
    if kind in {"error", "turn.failed", "turn_failed", "stream_error"}:
        for mapping in nested_dicts(obj):
            for key in ("message", "error", "reason"):
                value = mapping.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return kind
    return None


def item_dict(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    item = obj.get("item")
    return item if isinstance(item, dict) else None


def is_benign_warning(message: str) -> bool:
    return any(message.startswith(prefix) for prefix in BENIGN_WARNING_PREFIXES)


def classify_item_error(obj: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """Unknown item.type=error is fatal. Two known 0.154 startup warnings are not."""
    item = item_dict(obj)
    if not item or item.get("type") != "error":
        return None, None
    raw = item.get("message") or item.get("text") or item.get("error") or ""
    message = raw.strip() if isinstance(raw, str) else ""
    if message and is_benign_warning(message):
        return None, message
    return (message or "item.type=error"), None


# ---------------------------------------------------------------------------
# Prompt, command, env
# ---------------------------------------------------------------------------


def skill_root_of(skill: Path) -> Path:
    return skill.resolve().parent


def wrap_prompt(user_prompt: str, *, initial: bool, skill: Path) -> str:
    parts = [SAFETY_PREAMBLE]
    if initial:
        root = skill_root_of(skill)
        parts.append(
            f"Read the target skill at {skill.resolve()}. "
            f"RF_SKILL_ROOT is {root} (resolved parent directory of SKILL.md)."
        )
    parts.append(user_prompt.rstrip() + "\n")
    return "\n\n".join(parts)


def build_env(workspace: Path) -> Dict[str, str]:
    env = os.environ.copy()
    # R and other runtimes need a temp directory inside the write sandbox.
    env["TMPDIR"] = tempfile.mkdtemp(prefix=".dialogue-tmp-", dir=str(workspace))
    env["RF_CONFIG_DIR"] = str(workspace / ".rf-test-config")
    env["RF_TELEMETRY_DISABLED"] = "1"
    if "R_LIBS_USER" in os.environ:
        env["R_LIBS_USER"] = os.environ["R_LIBS_USER"]
    # HOME / CODEX_HOME: pass through only. Never set, unset, or rewrite.
    return env


def feature_flags() -> List[str]:
    flags: List[str] = []
    for name in FEATURE_DISABLES:
        flags.extend(["--disable", name])
    for name in FEATURE_ENABLES:
        flags.extend(["--enable", name])
    return flags


def build_command(
    *,
    codex_bin: str,
    model: str,
    effort: str,
    last_response: Path,
    session_id: Optional[str],
) -> List[str]:
    cmd: List[str] = [codex_bin, "exec"]
    if session_id:
        cmd.extend(["resume", session_id])
    cmd.extend(
        [
            "--ignore-user-config",
            "-m",
            model,
            "-c",
            f'model_reasoning_effort="{effort}"',
            "-c",
            'approval_policy="never"',
            "-c",
            "sandbox_workspace_write.network_access=false",
            "-c",
            "sandbox_workspace_write.exclude_slash_tmp=true",
            "-c",
            "sandbox_workspace_write.exclude_tmpdir_env_var=true",
        ]
    )
    if session_id:
        # resume has no --sandbox and no -C; keep cwd via subprocess cwd.
        cmd.extend(["-c", 'sandbox_mode="workspace-write"'])
    else:
        cmd.extend(["--sandbox", "workspace-write"])
    cmd.extend(["--skip-git-repo-check", "--json"])
    cmd.extend(feature_flags())
    cmd.extend(["-o", str(last_response), "-"])
    return cmd


def kill_process_group(proc: subprocess.Popen) -> None:
    if proc.pid is None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=2)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass


def pipe_to_file(
    stream: Any,
    path: Path,
    on_line: Optional[Callable[[str], None]],
) -> None:
    with path.open("w", encoding="utf-8", errors="replace") as handle:
        while True:
            line = stream.readline()
            if line == "":
                break
            handle.write(line)
            handle.flush()
            if on_line is not None:
                on_line(line)


# ---------------------------------------------------------------------------
# Digest / route
# ---------------------------------------------------------------------------


def effective_label(route: Dict[str, Any], field: str) -> str:
    effective = route.get("effective") or {}
    if effective.get("verified") and effective.get(field):
        return str(effective[field])
    if effective.get(field):
        return f"{effective[field]} (unverified)"
    return "unverified"


def compact_digest(
    *,
    turn: int,
    status: str,
    session_id: Optional[str],
    route: Dict[str, Any],
    usage: Optional[Dict[str, int]],
    changed: List[str],
    deleted: List[str],
    error: Optional[str],
    response_snippet: str,
) -> str:
    paths = list(changed) + [f"-{item}" for item in deleted]
    lines = [
        f"turn={turn} status={status} session={session_id or 'none'}",
        (
            f"model requested={route['requested']['model']} "
            f"effective={effective_label(route, 'model')}"
        ),
        (
            f"effort requested={route['requested']['effort']} "
            f"effective={effective_label(route, 'effort')}"
        ),
        (
            "usage unverified (no stream or rollout total_token_usage)"
            if usage is None
            else (
                f"usage in={usage.get('input_tokens', 0)} "
                f"out={usage.get('output_tokens', 0)} "
                f"cached={usage.get('cached_input_tokens', 0)} "
                f"total={usage.get('total_tokens', 0)}"
            )
        ),
        "changed: " + (", ".join(paths) if paths else "(none)"),
    ]
    if error:
        lines.append(f"error: {error}")
    body = "\n".join(lines) + "\n---\n" + (response_snippet or "")
    if not body.endswith("\n"):
        body += "\n"
    if len(body) > DIGEST_LIMIT:
        body = body[: DIGEST_LIMIT - 4] + "...\n"
    return body


def snippet_from(path: Path) -> str:
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace")
    return text.strip()


def copy_last_response(src: Path, dest: Path) -> None:
    if src.is_file():
        dest.write_text(src.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")


# ---------------------------------------------------------------------------
# Session inspect (model/effort/cwd only; no content leak)
# ---------------------------------------------------------------------------


def sessions_root() -> Path:
    raw = os.environ.get("CODEX_HOME")
    if raw:
        return Path(raw) / "sessions"
    return Path.home() / ".codex" / "sessions"


def find_session_files(session_id: str) -> List[Path]:
    root = sessions_root()
    if not root.is_dir() or not session_id:
        return []
    # ~/.codex/sessions/YYYY/MM/DD/*UUID*.jsonl — no home-wide walk.
    return sorted(root.glob(f"*/*/*/*{session_id}*.jsonl"))


def _payload(obj: Dict[str, Any]) -> Dict[str, Any]:
    payload = obj.get("payload")
    return payload if isinstance(payload, dict) else obj


def inspect_rollout_usage(session_id: str) -> Optional[Dict[str, int]]:
    """Last observed info.total_token_usage from exact-UUID session files."""
    if not session_id:
        return None
    last: Optional[Dict[str, int]] = None
    for path in find_session_files(session_id):
        try:
            handle = path.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                usage = extract_total_token_usage(obj)
                if usage is not None:
                    last = usage
    return last


def inspect_session_route(
    session_id: str, workspace: Path
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "verified": False,
        "source": "unverified",
        "model": None,
        "effort": None,
        "cwd": None,
        "cwd_match": None,
        "files_considered": 0,
        "note": "JSONL may omit effective route; absence is unverified, not assumed.",
    }
    files = find_session_files(session_id)
    report["files_considered"] = len(files)
    if not files:
        return report
    model = None
    effort = None
    cwd = None
    matched = False
    for path in files:
        try:
            handle = path.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                kind = obj.get("type")
                if kind not in {"session_meta", "turn_context"}:
                    continue
                payload = _payload(obj)
                sid = payload.get("session_id") or payload.get("id")
                if looks_like_id(sid) and sid != session_id and kind == "session_meta":
                    continue
                if kind == "session_meta" and looks_like_id(
                    payload.get("session_id") or payload.get("id")
                ):
                    matched = True
                if isinstance(payload.get("cwd"), str):
                    cwd = payload["cwd"]
                if kind == "turn_context":
                    if isinstance(payload.get("model"), str):
                        model = payload["model"]
                    if isinstance(payload.get("effort"), str):
                        effort = payload["effort"]
                    matched = True
    report["model"] = model
    report["effort"] = effort
    report["cwd"] = cwd
    if cwd is not None:
        try:
            report["cwd_match"] = Path(cwd).resolve() == workspace.resolve()
        except OSError:
            report["cwd_match"] = False
    if matched and (model is not None or effort is not None or cwd is not None):
        report["verified"] = model is not None and effort is not None
        report["source"] = "session_meta/turn_context"
        if not report["verified"]:
            report["source"] = "partial"
    return report


def read_cli_version(codex_bin: str) -> str:
    """Read-only `codex --version`. Never a model call. Unknown if it fails."""
    try:
        proc = subprocess.run(
            [codex_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=8,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if proc.returncode != 0:
        return "unknown"
    lines = (proc.stdout or "").strip().splitlines()
    if not lines:
        lines = (proc.stderr or "").strip().splitlines()
    text = lines[0].strip() if lines else ""
    return text or "unknown"


def evaluate_turn_result(
    *,
    timed_out: bool,
    returncode: Optional[int],
    holder: Dict[str, Any],
    session_id: Optional[str],
    response_text: str,
    route_mismatch: bool,
    usage_error: Optional[str],
    empty_events: bool,
) -> Tuple[str, Optional[str], int, bool]:
    """status, closed_reason, exit_code, recoverable_partial."""
    if timed_out:
        if session_id:
            return "timeout", None, EXIT_TIMEOUT, True
        return "timeout", "timeout_no_session", EXIT_TIMEOUT, False
    if holder.get("mismatch"):
        return "session_mismatch", "session_mismatch", EXIT_TURN_FAILED, False
    if holder.get("malformed"):
        return "malformed", "malformed_json", EXIT_TURN_FAILED, False
    if usage_error:
        return "unverified_usage", "unverified_usage_accounting", EXIT_TURN_FAILED, False
    if route_mismatch:
        return "route_mismatch", "route_mismatch", EXIT_TURN_FAILED, False
    if returncode not in (0, None):
        return "nonzero", "nonzero_exit", EXIT_TURN_FAILED, False
    if empty_events:
        return "empty", "empty_jsonl", EXIT_TURN_FAILED, False
    if holder.get("error"):
        return "error", "codex_error", EXIT_TURN_FAILED, False
    has_response = bool(response_text)
    complete = (
        bool(holder.get("thread_started"))
        and bool(holder.get("turn_completed"))
        and has_response
        and bool(session_id)
    )
    if complete:
        return "ok", None, EXIT_OK, False
    if session_id:
        return "partial", None, EXIT_TURN_FAILED, True
    return "no_session", "missing_session", EXIT_TURN_FAILED, False


def apply_usage_reconciliation(state: Dict[str, Any]) -> Optional[str]:
    """Update unverified/partial usage from latest rollout token_count. Regression fails closed.

    Does not promote timeout/partial to success. Does not rewrite events/prompts/response.
    """
    acct = state.get("usage_accounting") or {}
    if not acct and state.get("status") == "partial":
        # Pilot runs created before accounting metadata must not bypass recovery.
        acct = {"status": "unverified", "source": "legacy_partial",
                "note": "legacy partial run has no finalized usage accounting"}
        state["usage_accounting"] = acct
    if acct.get("status") != "unverified":
        return None
    session_id = state.get("session_id")
    if not session_id:
        return None
    recovered = inspect_rollout_usage(session_id)
    if recovered is None:
        return None
    newest, delta, err = account_session_usage(previous_cumulative(state), recovered)
    if err:
        return err
    if newest is None or delta is None:
        return None
    turns = int((state.get("usage") or {}).get("turns") or 0)
    merged = dict(newest)
    merged["turns"] = turns
    merged["elapsed_seconds"] = round(elapsed_seconds(state), 3)
    note = (
        "reconciled from token_count info.total_token_usage; "
        "observed lower bound, not a finalized billing count"
    )
    accounting = {
        "status": "observed_lower_bound",
        "source": "rollout_token_count",
        "note": note,
    }
    state["session_usage"] = newest
    state["usage"] = merged
    state["usage_accounting"] = accounting
    records = state.get("records") or []
    if records:
        last = records[-1]
        last["usage"] = delta
        last["session_usage"] = recovered
        last["accounting"] = accounting
    return None


def apply_route_inspection(state: Dict[str, Any]) -> Dict[str, Any]:
    requested = state["route"]["requested"]
    session_id = state.get("session_id")
    workspace = Path(state["workspace"])
    if not session_id:
        state["route"]["effective"] = {
            "model": None,
            "effort": None,
            "cwd": None,
            "verified": False,
            "source": "unverified",
        }
        state["route"]["mismatch"] = False
        return state
    found = inspect_session_route(session_id, workspace)
    effective = {
        "model": found.get("model"),
        "effort": found.get("effort"),
        "cwd": found.get("cwd"),
        "verified": bool(found.get("verified")),
        "source": found.get("source") or "unverified",
        "cwd_match": found.get("cwd_match"),
        "files_considered": found.get("files_considered", 0),
    }
    mismatch = False
    reasons: List[str] = []
    if effective["model"] and effective["model"] != requested["model"]:
        mismatch = True
        reasons.append("model")
    if effective["effort"] and effective["effort"] != requested["effort"]:
        mismatch = True
        reasons.append("effort")
    if effective.get("cwd_match") is False:
        mismatch = True
        reasons.append("cwd")
    state["route"]["effective"] = effective
    state["route"]["mismatch"] = mismatch
    state["route"]["mismatch_fields"] = reasons
    return state


# ---------------------------------------------------------------------------
# Admission
# ---------------------------------------------------------------------------


def known_total_tokens(usage: Dict[str, Any]) -> int:
    total = int(usage.get("total_tokens") or 0)
    if total:
        return total
    return int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)


def elapsed_seconds(state: Dict[str, Any]) -> float:
    started = state.get("started_at")
    if not started:
        return 0.0
    return max(0.0, time.time() - parse_iso(started))


def admission_reject(state: Dict[str, Any]) -> Optional[str]:
    if state.get("status") == "closed":
        return f"run is closed ({state.get('closed_reason') or 'unspecified'})"
    acct = state.get("usage_accounting") or {}
    if acct.get("status") == "unverified":
        return (
            "usage accounting unverified; inspect to reconcile from "
            "session token_count metadata"
        )
    limits = state["limits"]
    usage = state["usage"]
    turns = int(usage.get("turns") or 0)
    if turns >= int(limits["max_turns"]):
        return f"max_turns {limits['max_turns']} reached"
    elapsed = elapsed_seconds(state)
    if elapsed >= float(limits["max_seconds"]):
        return f"max_seconds {limits['max_seconds']} reached"
    if known_total_tokens(usage) >= int(limits["max_total_tokens"]):
        return (
            f"max_total_tokens {limits['max_total_tokens']} reached "
            "(soft admission cap; not an in-flight hard token cap)"
        )
    return None


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------


def close_run(state: Dict[str, Any], reason: str) -> None:
    state["status"] = "closed"
    state["closed"] = True
    state["closed_reason"] = reason
    state["closed_at"] = utc_now()


def cmd_init(args: argparse.Namespace) -> int:
    run_dir = require_abs(args.run_dir, "--run-dir")
    workspace = require_abs(args.workspace, "--workspace")
    skill = require_abs(args.skill, "--skill")
    if not workspace.is_dir():
        raise RunnerError(f"--workspace must be an existing directory: {workspace}")
    if not skill.is_file():
        raise RunnerError(f"--skill must be an existing file: {skill}")
    if paths_overlap(run_dir, workspace):
        raise RunnerError(
            f"--run-dir and --workspace overlap: run-dir={run_dir} workspace={workspace}"
        )
    explicit = {
        "max_turns": "--max-turns" in sys.argv,
        "timeout": "--timeout" in sys.argv,
        "max_total_tokens": "--max-total-tokens" in sys.argv,
        "max_seconds": "--max-seconds" in sys.argv,
        "codex_bin": "--codex-bin" in sys.argv,
    }
    # effort=max is stored only because the caller passed --effort; never defaulted.
    with RunLock(run_dir):
        if run_json_path(run_dir).exists():
            raise RunnerError(f"run.json already exists: {run_json_path(run_dir)}")
        state = {
            "schema_version": SCHEMA_VERSION,
            "run_id": str(uuid.uuid4()),
            "started_at": utc_now(),
            "status": "ready",
            "closed": False,
            "closed_reason": None,
            "workspace": str(workspace.resolve()),
            "skill": str(skill.resolve()),
            "skill_root": str(skill_root_of(skill)),
            "codex_bin": args.codex_bin,
            "codex_cli_version": read_cli_version(args.codex_bin),
            "session_id": None,
            "session_usage": None,
            "usage_accounting": {"status": "none", "source": None, "note": None},
            "route": {
                "requested": {"model": args.model, "effort": args.effort},
                "effective": {
                    "model": None,
                    "effort": None,
                    "verified": False,
                    "source": "unverified",
                },
                "mismatch": False,
            },
            "limits": {
                "max_turns": args.max_turns,
                "timeout": args.timeout,
                "max_total_tokens": args.max_total_tokens,
                "max_seconds": args.max_seconds,
                "explicit": explicit,
                "note": (
                    "Token/time/turn limits are soft admission caps checked before "
                    "a new Codex call. They do not guarantee an in-flight hard cap."
                ),
            },
            "usage": {
                **empty_usage(),
                "turns": 0,
                "elapsed_seconds": 0,
            },
            "records": [],
            "engine_isolation": {
                "home_overridden": False,
                "codex_home_overridden": False,
                "note": ENGINE_ISOLATION_NOTE,
            },
            "native_auto_discovery": "not_tested_explicit_path_mode",
        }
        save_run(run_dir, state)
    json.dump(state, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return EXIT_OK


def _on_event_line(
    line: str,
    *,
    run_dir: Path,
    state: Dict[str, Any],
    persist_lock: threading.Lock,
    holder: Dict[str, Any],
) -> None:
    raw = line.strip()
    if not raw:
        return
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        holder["malformed"] = True
        holder["error"] = holder.get("error") or "malformed JSONL"
        return
    if not isinstance(obj, dict):
        holder["malformed"] = True
        holder["error"] = holder.get("error") or "malformed JSONL"
        return
    holder["events"] += 1
    kind = event_type(obj)
    err = extract_error(obj)
    if err:
        holder["error"] = err
    fatal_item, warning = classify_item_error(obj)
    if warning:
        holder["warnings"].append(warning)
    if fatal_item:
        holder["error"] = holder.get("error") or fatal_item
    if kind in {"turn.completed", "turn_completed"}:
        holder["turn_completed"] = True
        usage = extract_usage(obj)
        if usage is not None:
            holder["session_usage"] = usage
            holder["usage"] = usage
    observed = extract_total_token_usage(obj)
    if observed is not None:
        holder["observed_usage"] = observed
    if kind in {"thread.started", "thread_started"}:
        holder["thread_started"] = True
        sid = extract_thread_id(obj)
        if sid:
            with persist_lock:
                existing = state.get("session_id")
                if not existing:
                    state["session_id"] = sid
                    save_run(run_dir, state)
                    holder["session_id"] = sid
                elif existing != sid:
                    holder["mismatch"] = True
                    holder["error"] = (
                        holder.get("error")
                        or f"session mismatch: stored {existing} got {sid}"
                    )
                else:
                    holder["session_id"] = sid


def cmd_turn(args: argparse.Namespace) -> int:
    run_dir = require_abs(args.run_dir, "--run-dir")
    prompt_file = require_abs(args.prompt_file, "--prompt-file")
    if not prompt_file.is_file():
        raise RunnerError(f"--prompt-file must be an existing file: {prompt_file}")
    with RunLock(run_dir):
        state = load_run(run_dir)
        workspace = Path(state["workspace"])
        skill = Path(state["skill"])
        if not workspace.is_dir():
            raise RunnerError(f"workspace missing: {workspace}")
        if paths_overlap(run_dir, workspace):
            raise RunnerError("run-dir overlaps workspace")
        rejected = admission_reject(state)
        if rejected:
            raise RunnerError(f"admission rejected: {rejected}")
        turn_no = int(state["usage"]["turns"]) + 1
        turn_dir = run_dir / "turns" / f"{turn_no:03d}"
        turn_dir.mkdir(parents=True, exist_ok=True)
        user_prompt = prompt_file.read_text(encoding="utf-8")
        initial = state.get("session_id") is None
        stdin_payload = wrap_prompt(user_prompt, initial=initial, skill=skill)
        prompt_path = turn_dir / "prompt.md"
        events_path = turn_dir / "events.jsonl"
        stderr_path = turn_dir / "stderr.log"
        last_path = turn_dir / "last-response.md"
        summary_path = turn_dir / "summary.json"
        prompt_path.write_text(stdin_payload, encoding="utf-8")
        cmd = build_command(
            codex_bin=state["codex_bin"],
            model=state["route"]["requested"]["model"],
            effort=state["route"]["requested"]["effort"],
            last_response=last_path,
            session_id=state.get("session_id"),
        )
        if "--last" in cmd or "--ephemeral" in cmd:
            raise RunnerError("internal error: forbidden resume flags", EXIT_TURN_FAILED)
        env = build_env(workspace)
        before = snapshot_workspace(workspace)
        holder: Dict[str, Any] = {
            "session_id": state.get("session_id"),
            "malformed": False,
            "mismatch": False,
            "error": None,
            "usage": empty_usage(),
            "session_usage": None,
            "observed_usage": None,
            "events": 0,
            "thread_started": False,
            "turn_completed": False,
            "warnings": [],
        }
        persist_lock = threading.Lock()
        started = time.monotonic()
        started_iso = utc_now()
        timed_out = False
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(workspace),
            env=env,
            start_new_session=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdin is not None
        assert proc.stdout is not None
        assert proc.stderr is not None
        proc.stdin.write(stdin_payload)
        proc.stdin.close()

        def on_line(line: str) -> None:
            _on_event_line(
                line,
                run_dir=run_dir,
                state=state,
                persist_lock=persist_lock,
                holder=holder,
            )

        t_out = threading.Thread(
            target=pipe_to_file, args=(proc.stdout, events_path, on_line), daemon=True
        )
        t_err = threading.Thread(
            target=pipe_to_file, args=(proc.stderr, stderr_path, None), daemon=True
        )
        t_out.start()
        t_err.start()
        timeout = float(state["limits"]["timeout"])
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_process_group(proc)
            returncode = proc.poll()
            if returncode is None:
                returncode = -9
        t_out.join(timeout=5)
        t_err.join(timeout=5)
        duration = time.monotonic() - started
        after = snapshot_workspace(workspace)
        changed, deleted = diff_snapshots(before, after)
        copy_last_response(last_path, run_dir / "last-response.md")
        response_text = snippet_from(last_path)
        session_id = state.get("session_id") or holder.get("session_id")
        if session_id:
            state["session_id"] = session_id
            apply_route_inspection(state)

        raw = holder.get("session_usage")
        accounting_source: Optional[str] = "turn.completed" if raw is not None else None
        accounting_status: Optional[str] = "finalized" if raw is not None else None
        if raw is None and holder.get("observed_usage") is not None:
            raw = holder.get("observed_usage")
            accounting_source = "stream_token_count"
            accounting_status = "observed_lower_bound"
        if raw is None and session_id:
            recovered = inspect_rollout_usage(session_id)
            if recovered is not None:
                raw = recovered
                accounting_source = "rollout_token_count"
                accounting_status = "observed_lower_bound"
        incomplete = timed_out or not bool(holder.get("turn_completed"))
        if raw is None and incomplete:
            accounting_status = "unverified"
            accounting_source = None

        newest, delta, usage_error = account_session_usage(
            previous_cumulative(state),
            raw,
        )
        if accounting_status == "unverified":
            turn_usage = None
        else:
            turn_usage = delta if delta is not None else empty_usage()
        empty_events = holder["events"] == 0 or not events_path.stat().st_size
        status, closed_reason, exit_code, recoverable = evaluate_turn_result(
            timed_out=timed_out,
            returncode=returncode,
            holder=holder,
            session_id=session_id,
            response_text=response_text,
            route_mismatch=bool(state.get("route", {}).get("mismatch")),
            usage_error=usage_error,
            empty_events=empty_events,
        )
        error = holder.get("error")
        if timed_out:
            error = error or f"watchdog timeout {int(timeout)}s"
        elif usage_error:
            error = usage_error
        elif status == "nonzero":
            error = error or f"codex exit {returncode}"
        elif status == "empty":
            error = error or "empty JSONL"
        elif status == "no_session":
            error = error or "thread.started UUID missing"
        elif status == "partial":
            error = error or "truncated turn.completed or empty last response"
        elif status == "route_mismatch":
            error = error or "verified route mismatch"
        digest = compact_digest(
            turn=turn_no,
            status=status,
            session_id=session_id,
            route=state["route"],
            usage=turn_usage,
            changed=changed,
            deleted=deleted,
            error=error,
            response_snippet=response_text,
        )
        record = {
            "turn": turn_no,
            "started_at": started_iso,
            "ended_at": utc_now(),
            "duration_seconds": round(duration, 3),
            "returncode": returncode,
            "status": status,
            "session_id": session_id,
            "cmd": cmd,
            "usage": turn_usage,
            "session_usage": raw,
            "accounting": {
                "status": accounting_status,
                "source": accounting_source,
                "note": (
                    "observed lower bound from token_count info.total_token_usage; "
                    "not a finalized billing count"
                    if accounting_status == "observed_lower_bound"
                    else (
                        "no stream or rollout total_token_usage after incomplete turn; "
                        "inspect to reconcile"
                        if accounting_status == "unverified"
                        else None
                    )
                ),
            },
            "changed_paths": changed,
            "deleted_paths": deleted,
            "error": error,
            "warnings": list(holder.get("warnings") or []),
            "timed_out": timed_out,
            "files": {
                "prompt": str(prompt_path.relative_to(run_dir)),
                "events": str(events_path.relative_to(run_dir)),
                "stderr": str(stderr_path.relative_to(run_dir)),
                "summary": str(summary_path.relative_to(run_dir)),
                "last_response": str(last_path.relative_to(run_dir)),
            },
        }
        dump_json(summary_path, {**record, "digest": digest})
        with persist_lock:
            state["session_id"] = session_id
            if newest is not None and usage_error is None:
                state["session_usage"] = newest
                merged = dict(newest)
                merged["turns"] = turn_no
                merged["elapsed_seconds"] = round(elapsed_seconds(state), 3)
                state["usage"] = merged
                state["usage_accounting"] = {
                    "status": accounting_status,
                    "source": accounting_source,
                    "note": record["accounting"]["note"],
                }
            else:
                state["usage"]["turns"] = turn_no
                state["usage"]["elapsed_seconds"] = round(elapsed_seconds(state), 3)
                if accounting_status == "unverified":
                    state["usage_accounting"] = {
                        "status": "unverified",
                        "source": None,
                        "note": record["accounting"]["note"],
                    }
            state["records"].append(
                {k: v for k, v in record.items() if k != "cmd"} | {"cmd": cmd}
            )
            if closed_reason:
                close_run(state, closed_reason)
            elif recoverable:
                state["status"] = "partial"
                state["closed"] = False
            elif status == "ok":
                state["status"] = "active"
                state["closed"] = False
            save_run(run_dir, state)
        sys.stdout.write(digest)
        return exit_code


def cmd_inspect(args: argparse.Namespace) -> int:
    run_dir = require_abs(args.run_dir, "--run-dir")
    with RunLock(run_dir):
        state = load_run(run_dir)
        state["usage"]["elapsed_seconds"] = round(elapsed_seconds(state), 3)
        apply_route_inspection(state)
        if state["route"].get("mismatch"):
            close_run(state, "route_mismatch")
            save_run(run_dir, state)
            json.dump(state, sys.stdout, indent=2, ensure_ascii=False)
            sys.stdout.write("\n")
            return EXIT_TURN_FAILED
        recon_err = apply_usage_reconciliation(state)
        if recon_err:
            close_run(state, "unverified_usage_accounting")
            save_run(run_dir, state)
            json.dump(state, sys.stdout, indent=2, ensure_ascii=False)
            sys.stdout.write("\n")
            return EXIT_TURN_FAILED
        save_run(run_dir, state)
        json.dump(state, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Bounded generic Codex dialogue runner. "
            "init does not call the model. turn never uses --last or --ephemeral. "
            + ENGINE_ISOLATION_NOTE
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Create run.json; no LLM call")
    init.add_argument("--run-dir", required=True)
    init.add_argument("--workspace", required=True)
    init.add_argument("--skill", required=True)
    init.add_argument("--model", required=True, help="Mandatory explicit model")
    init.add_argument(
        "--effort",
        required=True,
        help="Mandatory explicit effort. 'max' only when passed here; never defaulted.",
    )
    init.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS)
    init.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    init.add_argument("--max-total-tokens", type=int, default=DEFAULT_MAX_TOTAL_TOKENS)
    init.add_argument("--max-seconds", type=int, default=DEFAULT_MAX_SECONDS)
    init.add_argument("--codex-bin", default=DEFAULT_CODEX_BIN)
    init.set_defaults(func=cmd_init)

    turn = sub.add_parser("turn", help="One Codex exec or exec resume <UUID>")
    turn.add_argument("--run-dir", required=True)
    turn.add_argument("--prompt-file", required=True)
    turn.set_defaults(func=cmd_turn)

    inspect = sub.add_parser("inspect", help="Run state + requested/effective route")
    inspect.add_argument("--run-dir", required=True)
    inspect.set_defaults(func=cmd_inspect)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return int(args.func(args))
    except ConcurrentRunError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except RunnerError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
