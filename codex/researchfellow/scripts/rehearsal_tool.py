#!/usr/bin/env python3
"""Rehearsal persistence helper — practice state only.

Stdlib CLI. JSON on stdout; nonzero exits are the contract.

Subcommands:
    rehearsal_tool.py init       --project-dir research --project-name NAME \\
                                 --consented-at ISO --seed INT
    rehearsal_tool.py checkpoint --project-dir research --stage STAGE \\
                                 --next-action ACTION --artifact REL [--artifact REL]
    rehearsal_tool.py status     --project-dir research
    rehearsal_tool.py snapshot-revision --project-dir research --round N \\
                                 --manuscript REL
    rehearsal_tool.py diff-revision --project-dir research --round N \\
                                 --manuscript REL

Owner boundary: rehearsal files live under research/rehearsal/. The only
canonical-tree write is the `rehearsal` object on `.system/state.json`
(active/seed/consented_at). Real steps, artifacts, gates and execution_mode
are never mutated. generated_at is not set here — that timestamp belongs to
actual synthetic generation, not rehearsal enablement.

Audit event is REHEARSAL_INITIALIZED (not SYNTHETIC_DATA_GENERATED).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Dict, List, Optional, Tuple

from rf_paths import REHEARSAL_DIR, STEP_DIRS, SYSTEM_DIR, detect_layout, resolve_system_dir

SCRIPT_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = SCRIPT_DIR.parent / "templates" / "project-init.json"
WATERMARK = "NOT REAL DATA — REHEARSAL ONLY"
AUDIT_EVENT = "REHEARSAL_INITIALIZED"
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFLICT = 2
REVISION_DIRNAME = STEP_DIRS[13]
REVISION_CLOSED_MARKERS = ("response.md", "diff.md", "changes.diff")
REVISION_LEAVES = (
    "manuscript-before.md", "snapshot.json", "changes.diff", "change-record.json",
    "response.md", "diff.md",
)


def _emit(payload: Any, exit_code: int) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def _fail(message: str, exit_code: int = EXIT_ERROR, **extra: Any) -> None:
    payload: Dict[str, Any] = {"ok": False, "error": message}
    payload.update(extra)
    _emit(payload, exit_code)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except (ValueError, OSError):
        return False


def _project_root(project_dir: str) -> Path:
    root = Path(project_dir)
    if root.exists() and not root.is_dir():
        _fail(f"project directory is not a directory: {project_dir}")
    return root


def _reject_if_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        _fail(f"{label} must not be a symlink")


def _reject_symlink_chain(path: Path, root: Path, label: str) -> None:
    """Fail if path or any ancestor down to root is a symlink (in-project targets included)."""
    current = path
    for _ in range(64):
        _reject_if_symlink(current, label)
        if current == root or current.parent == current:
            return
        try:
            current.relative_to(root)
        except ValueError:
            return
        current = current.parent


def _managed_components(root: Path) -> List[Tuple[Path, str]]:
    return [
        (root / SYSTEM_DIR, ".system"),
        (_canonical_state_path(root), "canonical state.json"),
        (_rehearsal_root(root), "rehearsal"),
        (_rehearsal_system(root), "rehearsal/.system"),
        (_revision_dir(root), f"rehearsal/{REVISION_DIRNAME}"),
    ]


def _managed_leaves(root: Path) -> List[Tuple[Path, str]]:
    rehearsal = _rehearsal_root(root)
    rsys = _rehearsal_system(root)
    return [
        (rsys / "audit.jsonl", "rehearsal audit"),
        (rsys / "checkpoint.json", "rehearsal checkpoint"),
        (rsys / "decisions.jsonl", "rehearsal decisions"),
        (rehearsal / "decisions.jsonl", "rehearsal decisions"),
    ]


def _physical_rehearsal(root: Path) -> Path:
    rehearsal = _rehearsal_root(root)
    _reject_if_symlink(rehearsal, "rehearsal")
    if rehearsal.exists() and not rehearsal.is_dir():
        _fail("rehearsal is not a directory")
    return rehearsal.resolve() if rehearsal.exists() else rehearsal


def _canonical_state_path(root: Path) -> Path:
    return root / SYSTEM_DIR / "state.json"


def _rehearsal_root(root: Path) -> Path:
    return root / REHEARSAL_DIR


def _rehearsal_system(root: Path) -> Path:
    return _rehearsal_root(root) / SYSTEM_DIR


def _revision_dir(root: Path) -> Path:
    return _rehearsal_root(root) / REVISION_DIRNAME


def _round_dir(root: Path, round_n: int) -> Path:
    return _revision_dir(root) / f"round-{round_n}"


def _positive_round(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _atomic_write_bytes(path: Path, data: bytes, *, root: Path, label: str) -> None:
    _reject_symlink_chain(path, root, label)
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    _reject_symlink_chain(path, root, label)
    fd, tmp_path = tempfile.mkstemp(prefix=".rehearsal.", suffix=".tmp", dir=str(directory))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink():
            os.unlink(tmp_path)
            _fail(f"{label} must not be a symlink")
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _guard_revision_round(root: Path, round_n: int) -> None:
    _guard_project(root)
    rnd = _round_dir(root, round_n)
    _reject_symlink_chain(rnd, root, f"rehearsal/{REVISION_DIRNAME}/round-{round_n}")
    for name in REVISION_LEAVES:
        _reject_symlink_chain(rnd / name, root, f"rehearsal revision {name}")


def _require_active_rehearsal(root: Path) -> Dict[str, Any]:
    if not root.is_dir():
        _fail(f"project directory not found: {root}")
    _guard_project(root)
    state_path = _canonical_state_path(root)
    if not state_path.is_file() or state_path.is_symlink():
        _fail("rehearsal is not initialized")
    state = _load_state_file(state_path)
    _validate_existing_state(state, str(root))
    rehearsal = state.get("rehearsal") if isinstance(state.get("rehearsal"), dict) else {}
    if rehearsal.get("active") is not True:
        _fail("rehearsal is not active")
    if _parse_iso(rehearsal.get("consented_at")) is None:
        _fail("recorded rehearsal consent is required")
    return state


def _closed_without_snapshot(round_dir: Path) -> bool:
    snapshot = round_dir / "snapshot.json"
    before = round_dir / "manuscript-before.md"
    has_snapshot = snapshot.is_file() and not snapshot.is_symlink()
    has_before = before.is_file() and not before.is_symlink()
    if has_snapshot and has_before:
        return False
    for name in REVISION_CLOSED_MARKERS:
        marker = round_dir / name
        if marker.is_file() or marker.is_symlink():
            return True
    return False


def _load_snapshot_record(path: Path) -> Dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        _fail("revision snapshot is missing")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        _fail("revision snapshot is malformed")
    if not isinstance(value, dict):
        _fail("revision snapshot is malformed")
    return value


def _ensure_round_dir(root: Path, round_n: int) -> Path:
    _guard_revision_round(root, round_n)
    physical = _physical_rehearsal(root)
    rev = _revision_dir(root)
    if not rev.exists():
        rev.mkdir(parents=True, exist_ok=True)
    rnd = _round_dir(root, round_n)
    if not rnd.exists():
        rnd.mkdir(parents=True, exist_ok=True)
    _guard_revision_round(root, round_n)
    if not _is_within(rnd, physical):
        _fail(f"revision round escapes rehearsal tree: round-{round_n}")
    return rnd


def _atomic_write_json(path: Path, payload: Dict[str, Any], *, root: Path, label: str) -> None:
    _reject_symlink_chain(path, root, label)
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    _reject_symlink_chain(path, root, label)
    fd, tmp_path = tempfile.mkstemp(prefix=".rehearsal.", suffix=".tmp", dir=str(directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink():
            os.unlink(tmp_path)
            _fail(f"{label} must not be a symlink")
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _needs_leading_newline(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    with path.open("rb") as handle:
        handle.seek(-1, os.SEEK_END)
        return handle.read(1) != b"\n"


def _append_jsonl(path: Path, record: Dict[str, Any], *, root: Path, label: str) -> None:
    _reject_symlink_chain(path, root, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_chain(path, root, label)
    prefix = "\n" if _needs_leading_newline(path) else ""
    with path.open("a", encoding="utf-8") as handle:
        handle.write(prefix + json.dumps(record, ensure_ascii=False) + "\n")


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        return []
    records: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                records.append(value)
    return records


def _safe_rel_parts(raw: str) -> Tuple[str, ...]:
    normalized = raw.replace("\\", "/")
    posix = PurePosixPath(normalized)
    windows = PureWindowsPath(normalized)
    if (not normalized or posix.is_absolute() or windows.is_absolute()
            or ".." in posix.parts or posix.parts[:1] == ("~",)):
        _fail(f"artifact path escapes rehearsal tree: {raw}")
    return posix.parts


def _load_state_file(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        _fail(f"malformed state.json: {path}")
    if not isinstance(value, dict):
        _fail(f"malformed state.json: {path}")
    return value


def _valid_seed(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _new_state(project_name: str, seed: int, consented_at: str) -> Dict[str, Any]:
    try:
        state = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _fail(f"project-init template unreadable: {exc}")
    if not isinstance(state, dict):
        _fail("project-init template is not an object")
    state["schema_version"] = 3
    state["project_id"] = str(uuid.uuid4())
    state["project_name"] = project_name
    state["created_at"] = _utc_now()
    state["execution_mode"] = "planning"
    state["artifacts"] = {}
    state["rehearsal"] = {
        "active": True,
        "generated_at": None,
        "seed": seed,
        "consented_at": consented_at,
    }
    return state


def _enable_rehearsal(state: Dict[str, Any], seed: int, consented_at: str) -> Tuple[Dict[str, Any], bool]:
    existing = state.get("rehearsal")
    current: Dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    existing_seed = current.get("seed")
    existing_consent = current.get("consented_at")
    seed_locked = _valid_seed(existing_seed)
    consent_locked = _parse_iso(existing_consent) is not None
    if seed_locked and existing_seed != seed:
        _fail("existing rehearsal seed is immutable", EXIT_CONFLICT,
              existing={"seed": existing_seed, "consented_at": existing_consent})
    if consent_locked and _parse_iso(existing_consent) != _parse_iso(consented_at):
        _fail("existing rehearsal consent is immutable", EXIT_CONFLICT,
              existing={"seed": existing_seed, "consented_at": existing_consent})
    updated = dict(current)
    updated["active"] = True
    updated["seed"] = seed
    updated["consented_at"] = consented_at
    if "generated_at" not in updated:
        updated["generated_at"] = None
    ordered = {
        "active": True,
        "generated_at": updated.get("generated_at"),
        "seed": seed,
        "consented_at": consented_at,
    }
    for key, value in updated.items():
        if key not in ordered:
            ordered[key] = value
    idempotent = (
        current.get("active") is True
        and current.get("seed") == seed
        and _parse_iso(current.get("consented_at")) == _parse_iso(consented_at)
        and current.get("generated_at") == ordered["generated_at"]
    )
    return ordered, idempotent


def _guard_project(root: Path) -> None:
    layout = detect_layout(str(root)) if root.exists() else "unknown"
    if layout == "legacy":
        _fail("legacy state.json present; refuse silent migration")
    for path, label in _managed_components(root) + _managed_leaves(root):
        _reject_symlink_chain(path, root, label)


def _judge_state(state: Dict[str, Any], project_dir: str) -> Tuple[str, dict, int]:
    try:
        from state_tool import detect_schema, do_validate
    except Exception:
        _fail("state_tool is required to judge state")
    schema, _detail = detect_schema(state)
    report, code = do_validate(state, project_dir)
    return schema, report, code


def _validate_new_state(state: Dict[str, Any], project_dir: str) -> None:
    schema, report, code = _judge_state(state, project_dir)
    if schema != "v3" or code != 0:
        _fail("initialized state failed state_tool validate",
              schema=schema, violations=report.get("violations", []))


def _validate_existing_state(state: Dict[str, Any], project_dir: str) -> None:
    schema, report, code = _judge_state(state, project_dir)
    if schema != "v3":
        _fail("unsupported existing state; refuse silent migration", schema=schema)
    if code != 0:
        _fail("existing state failed state_tool validate",
              schema=schema, violations=report.get("violations", []))


def cmd_init(args: argparse.Namespace) -> None:
    consented_at = args.consented_at
    if _parse_iso(consented_at) is None:
        _fail("invalid --consented-at ISO timestamp")
    root = _project_root(args.project_dir)
    _guard_project(root)
    state_path = _canonical_state_path(root)
    created = not state_path.is_file()
    if created:
        state = _new_state(args.project_name, args.seed, consented_at)
        _validate_new_state(state, str(root))
        idempotent = False
    else:
        state = _load_state_file(state_path)
        _validate_existing_state(state, str(root))
        rehearsal, idempotent = _enable_rehearsal(state, args.seed, consented_at)
        if not idempotent:
            state = dict(state)
            state["rehearsal"] = rehearsal
    if not idempotent:
        _guard_project(root)
        root.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(state_path, state, root=root, label="canonical state.json")
        _append_jsonl(_rehearsal_system(root) / "audit.jsonl", {
            "timestamp": _utc_now(),
            "event": AUDIT_EVENT,
            "details": {
                "seed": args.seed,
                "consented_at": consented_at,
                "project_name": args.project_name,
                "created_state": created,
            },
        }, root=root, label="rehearsal audit")
    rehearsal = state.get("rehearsal") if isinstance(state.get("rehearsal"), dict) else {}
    _emit({
        "ok": True,
        "created_state": created,
        "idempotent": idempotent,
        "rehearsal": {
            "active": rehearsal.get("active"),
            "seed": rehearsal.get("seed"),
            "consented_at": rehearsal.get("consented_at"),
            "generated_at": rehearsal.get("generated_at"),
        },
        "state_path": str(state_path),
    }, EXIT_OK)


def _resolve_artifact(root: Path, raw: str) -> Tuple[str, Path]:
    parts = _safe_rel_parts(raw)
    rel = "/".join(parts)
    physical = _physical_rehearsal(root)
    candidate = _rehearsal_root(root).joinpath(*parts)
    if not (candidate.exists() or candidate.is_symlink()):
        _fail(f"artifact is missing: {rel}")
    try:
        resolved = candidate.resolve(strict=False)
    except OSError:
        _fail(f"artifact path escapes rehearsal tree: {raw}")
    if not _is_within(resolved, physical):
        _fail(f"artifact symlink escapes rehearsal tree: {raw}")
    if not resolved.is_file():
        _fail(f"artifact is missing: {rel}")
    return rel, resolved


def cmd_checkpoint(args: argparse.Namespace) -> None:
    root = _project_root(args.project_dir)
    if not root.is_dir():
        _fail(f"project directory not found: {args.project_dir}")
    _guard_project(root)
    rehearsal = _rehearsal_root(root)
    if rehearsal.is_symlink():
        _fail("rehearsal must not be a symlink")
    if not rehearsal.exists():
        rehearsal.mkdir(parents=True, exist_ok=True)
    _guard_project(root)
    artifacts: Dict[str, str] = {}
    for raw in args.artifact:
        rel, path = _resolve_artifact(root, raw)
        if rel in artifacts:
            continue
        artifacts[rel] = _sha256_file(path)
    checkpoint = {
        "watermark": WATERMARK,
        "stage": args.stage,
        "artifacts": artifacts,
        "next_action": args.next_action,
        "updated_at": _utc_now(),
    }
    path = _rehearsal_system(root) / "checkpoint.json"
    _atomic_write_json(path, checkpoint, root=root, label="rehearsal checkpoint")
    payload = dict(checkpoint)
    payload["ok"] = True
    payload["path"] = str(path)
    _emit(payload, EXIT_OK)


def _gate_summary(state: Dict[str, Any]) -> Dict[str, Any]:
    gates = state.get("gates") if isinstance(state.get("gates"), dict) else {}
    summary: Dict[str, Any] = {}
    for key, info in gates.items():
        if isinstance(key, str):
            summary[key] = info.get("status") if isinstance(info, dict) else None
    return summary


def _artifact_drift(rehearsal: Path, checkpoint: Optional[Dict[str, Any]]) -> Dict[str, List[str]]:
    missing: List[str] = []
    changed: List[str] = []
    recorded = checkpoint.get("artifacts") if isinstance(checkpoint, dict) else None
    if not isinstance(recorded, dict):
        return {"missing": missing, "changed": changed}
    physical = rehearsal.resolve() if rehearsal.exists() and not rehearsal.is_symlink() else rehearsal
    for rel, digest in recorded.items():
        if not isinstance(rel, str):
            continue
        try:
            parts = PurePosixPath(rel.replace("\\", "/")).parts
        except Exception:
            missing.append(rel)
            continue
        if not parts or ".." in parts:
            missing.append(rel)
            continue
        path = rehearsal.joinpath(*parts)
        try:
            resolved = path.resolve(strict=False)
        except OSError:
            missing.append(rel)
            continue
        if not resolved.is_file() or not _is_within(resolved, physical):
            missing.append(rel)
            continue
        if not isinstance(digest, str) or _sha256_file(resolved) != digest:
            changed.append(rel)
    return {"missing": missing, "changed": changed}


def cmd_status(args: argparse.Namespace) -> None:
    root = _project_root(args.project_dir)
    if not root.is_dir():
        _fail(f"project directory not found: {args.project_dir}")
    _guard_project(root)
    state_path = _canonical_state_path(root)
    if state_path.is_file():
        state = _load_state_file(state_path)
        schema = state.get("schema_version")
        real = {
            "present": True,
            "execution_mode": state.get("execution_mode"),
            "schema": f"v{schema}" if schema in (2, 3) else schema,
            "gates": _gate_summary(state),
        }
        rehearsal_meta = state.get("rehearsal") if isinstance(state.get("rehearsal"), dict) else {}
    else:
        real = {"present": False, "execution_mode": None, "schema": None, "gates": {}}
        rehearsal_meta = {}
        state = {}
    rehearsal = _rehearsal_root(root)
    checkpoint_path = _rehearsal_system(root) / "checkpoint.json"
    _reject_if_symlink(checkpoint_path, "rehearsal checkpoint")
    checkpoint = None
    if checkpoint_path.is_file() and not checkpoint_path.is_symlink():
        try:
            loaded = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            loaded = None
        if isinstance(loaded, dict):
            checkpoint = loaded
    decisions_path = Path(resolve_system_dir(str(rehearsal))) / "decisions.jsonl"
    _reject_if_symlink(decisions_path, "rehearsal decisions")
    _reject_if_symlink(_rehearsal_system(root) / "decisions.jsonl", "rehearsal decisions")
    _reject_if_symlink(rehearsal / "decisions.jsonl", "rehearsal decisions")
    records = _read_jsonl(decisions_path) if not decisions_path.is_symlink() else []
    last = records[-3:] if records else []
    _emit({
        "ok": True,
        "real": real,
        "rehearsal": {
            "active": rehearsal_meta.get("active"),
            "seed": rehearsal_meta.get("seed"),
            "consented_at": rehearsal_meta.get("consented_at"),
            "generated_at": rehearsal_meta.get("generated_at"),
            "checkpoint": checkpoint,
            "artifacts": _artifact_drift(rehearsal, checkpoint),
        },
        "practice_decisions": {
            "count": len(records),
            "last": last,
        },
    }, EXIT_OK)


def cmd_snapshot_revision(args: argparse.Namespace) -> None:
    root = _project_root(args.project_dir)
    _require_active_rehearsal(root)
    _guard_revision_round(root, args.round)
    rel, source_path = _resolve_artifact(root, args.manuscript)
    source_bytes = source_path.read_bytes()
    digest = hashlib.sha256(source_bytes).hexdigest()
    round_dir = _round_dir(root, args.round)
    snapshot_path = round_dir / "snapshot.json"
    before_path = round_dir / "manuscript-before.md"
    if _closed_without_snapshot(round_dir):
        _fail(
            "round already has revision artifacts without a snapshot; "
            "use the next round or recover the original externally",
            round=args.round,
        )
    if snapshot_path.is_file() or before_path.is_file():
        if snapshot_path.is_symlink() or before_path.is_symlink():
            _fail("revision snapshot must not be a symlink")
        if not snapshot_path.is_file() or not before_path.is_file():
            _fail("incomplete revision snapshot; refuse overwrite")
        stored = _load_snapshot_record(snapshot_path)
        stored_bytes = before_path.read_bytes()
        stored_hash = stored.get("before_sha256")
        stored_path = stored.get("original_path")
        actual_hash = hashlib.sha256(stored_bytes).hexdigest()
        if stored_hash != actual_hash:
            _fail("revision baseline hash does not match snapshot", exit_code=EXIT_CONFLICT)
        if stored_bytes == source_bytes and stored_path == rel and stored_hash == digest:
            _emit({
                "ok": True,
                "idempotent": True,
                "round": args.round,
                "original_path": rel,
                "before_sha256": digest,
                "snapshot_path": str(snapshot_path),
            }, EXIT_OK)
        _fail("existing revision snapshot conflicts with current manuscript", EXIT_CONFLICT)
    round_dir = _ensure_round_dir(root, args.round)
    snapshot_path = round_dir / "snapshot.json"
    before_path = round_dir / "manuscript-before.md"
    _atomic_write_bytes(before_path, source_bytes, root=root, label="manuscript-before.md")
    snapshot = {
        "watermark": WATERMARK,
        "original_path": rel,
        "before_sha256": digest,
        "created_at": _utc_now(),
        "round": args.round,
    }
    _atomic_write_json(snapshot_path, snapshot, root=root, label="revision snapshot")
    payload = dict(snapshot)
    payload["ok"] = True
    payload["idempotent"] = False
    payload["snapshot_path"] = str(snapshot_path)
    payload["baseline_path"] = str(before_path)
    _emit(payload, EXIT_OK)


def cmd_diff_revision(args: argparse.Namespace) -> None:
    root = _project_root(args.project_dir)
    _require_active_rehearsal(root)
    _guard_revision_round(root, args.round)
    rel, current_path = _resolve_artifact(root, args.manuscript)
    round_dir = _round_dir(root, args.round)
    if _closed_without_snapshot(round_dir):
        _fail(
            "round already has revision artifacts without a snapshot; "
            "use the next round or recover the original externally",
            round=args.round,
        )
    snapshot_path = round_dir / "snapshot.json"
    before_path = round_dir / "manuscript-before.md"
    snapshot = _load_snapshot_record(snapshot_path)
    if before_path.is_symlink() or not before_path.is_file():
        _fail("revision baseline is missing")
    if not _is_within(before_path, _physical_rehearsal(root)):
        _fail("revision baseline escapes rehearsal tree")
    stored_path = snapshot.get("original_path")
    if stored_path != rel:
        _fail("manuscript path does not match revision snapshot")
    before_bytes = before_path.read_bytes()
    actual_hash = hashlib.sha256(before_bytes).hexdigest()
    stored_hash = snapshot.get("before_sha256")
    if stored_hash != actual_hash:
        _fail("revision baseline hash does not match snapshot")
    after_bytes = current_path.read_bytes()
    after_hash = hashlib.sha256(after_bytes).hexdigest()
    try:
        before_text = before_bytes.decode("utf-8")
        after_text = after_bytes.decode("utf-8")
    except UnicodeDecodeError:
        _fail("manuscript is not valid UTF-8")
    diff_lines = list(difflib.unified_diff(
        before_text.splitlines(),
        after_text.splitlines(),
        fromfile="manuscript-before.md",
        tofile=rel,
        lineterm="",
    ))
    changed = before_bytes != after_bytes
    if not changed:
        diff_lines = []
    diff_text = ("\n".join(diff_lines) + "\n") if diff_lines else ""
    record = {
        "watermark": WATERMARK,
        "original_path": rel,
        "before_sha256": stored_hash,
        "after_sha256": after_hash,
        "changed": changed,
        "updated_at": _utc_now(),
        "round": args.round,
    }
    _atomic_write_bytes(
        round_dir / "changes.diff", diff_text.encode("utf-8"),
        root=root, label="changes.diff",
    )
    _atomic_write_json(round_dir / "change-record.json", record, root=root, label="change-record.json")
    payload = dict(record)
    payload["ok"] = True
    payload["snapshot_preserved"] = True
    payload["diff_path"] = str(round_dir / "changes.diff")
    _emit(payload, EXIT_OK)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Persist ResearchFellow rehearsal practice without touching the real DAG.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--project-dir", required=True)
    init.add_argument("--project-name", required=True)
    init.add_argument("--consented-at", required=True,
                      help="ISO timestamp of explicit fake-data consent; no default")
    init.add_argument("--seed", required=True, type=int)
    checkpoint = sub.add_parser("checkpoint")
    checkpoint.add_argument("--project-dir", required=True)
    checkpoint.add_argument("--stage", required=True)
    checkpoint.add_argument("--next-action", required=True)
    checkpoint.add_argument("--artifact", action="append", required=True)
    status = sub.add_parser("status")
    status.add_argument("--project-dir", required=True)
    snapshot = sub.add_parser("snapshot-revision")
    snapshot.add_argument("--project-dir", required=True)
    snapshot.add_argument("--round", required=True, type=_positive_round)
    snapshot.add_argument("--manuscript", required=True)
    diffrev = sub.add_parser("diff-revision")
    diffrev.add_argument("--project-dir", required=True)
    diffrev.add_argument("--round", required=True, type=_positive_round)
    diffrev.add_argument("--manuscript", required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "init":
        cmd_init(args)
    elif args.command == "checkpoint":
        cmd_checkpoint(args)
    elif args.command == "status":
        cmd_status(args)
    elif args.command == "snapshot-revision":
        cmd_snapshot_revision(args)
    elif args.command == "diff-revision":
        cmd_diff_revision(args)
    else:  # pragma: no cover
        _fail(f"unknown command {args.command}")


if __name__ == "__main__":
    main()
