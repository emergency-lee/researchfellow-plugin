#!/usr/bin/env python3
"""Preflight environment check for ResearchFellow (`/rf doctor`).

Reports interpreter version, optional stats packages, plugin version, and MCP
reachability as JSON on stdout. Stdlib only — package presence is probed with
importlib, never imported for use.

Usage:
    python3 env_check.py [--project-dir DIR] [--mcp-url URL] [--skip-network]
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib import request

DEFAULT_MCP_URL = "https://researchfellow-mcp.vercel.app/api/mcp"
MCP_TIMEOUT_SECONDS = 3
R_TIMEOUT_SECONDS = 3
PACKAGE_NAMES = ("pandas", "statsmodels", "lifelines")
SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = Path(__file__).resolve().parents[1]


def resolve_package_root(script_file: Optional[Path] = None) -> Path:
    """Native Codex package if BUILD-PROVENANCE.json is at SKILL_ROOT, else plugin root."""
    script = Path(script_file).resolve() if script_file is not None else Path(__file__).resolve()
    skill_root = script.parents[1]
    if (skill_root / "BUILD-PROVENANCE.json").is_file():
        return skill_root
    return script.parents[3]


def _native_package(skill_root: Optional[Path] = None) -> bool:
    root = skill_root if skill_root is not None else SKILL_ROOT
    return (root / "BUILD-PROVENANCE.json").is_file()


PLUGIN_ROOT = resolve_package_root()
PLUGIN_JSON = (
    PLUGIN_ROOT / "plugin.json"
    if _native_package()
    else PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
)
REQUIREMENTS_TXT = PLUGIN_ROOT / "requirements.txt"
SETUP_RUNTIME = SCRIPT_DIR / "setup_runtime.py"

DEFAULT_PROJECT_DIR_NAME = "research"
STATE_RELATIVE = Path(".system") / "state.json"
STATS_MINOR_MIN = 10
STATS_MINOR_MAX = 13
PROTECTED_HOME_FILES = ("config.json", "queue.jsonl")

NEXT_ACTION_REAL = (
    "의존성 탐지됨. 실데이터 분석은 hard gate와 해당 계획 검증이 남아 있음. "
    "합성 데모부터 시작하려면 /rf 아이디어 한 줄"
)
NEXT_ACTION_SYNTHETIC = (
    "합성 데모부터 시작: /rf <아이디어 한 줄>. "
    "실데이터용 로컬 런타임: setup_runtime.py --python <python3.10-3.13> "
    "--target ~/.researchfellow/venv"
)
NEXT_ACTION_PROJECT = "프로젝트가 있습니다. /rf 로 이어서 진행"

PING_PAYLOAD = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "ping", "arguments": {}},
}

R_JSONLITE_PROBE = (
    "if (requireNamespace('jsonlite', quietly=TRUE)) "
    "cat(as.character(utils::packageVersion('jsonlite'))) else cat('')"
)


def default_venv_path() -> Path:
    return Path.home() / ".researchfellow" / "venv"


def _python_info() -> Dict[str, Any]:
    version_info = sys.version_info
    major, minor, micro = version_info.major, version_info.minor, version_info.micro
    return {
        "version": f"{major}.{minor}.{micro}",
        "ok": version_info >= (3, 10),
        "executable": sys.executable,
        "supported_for_stats": _supported_stats_version(major, minor),
    }


def _supported_stats_version(major: int, minor: int) -> bool:
    return major == 3 and STATS_MINOR_MIN <= minor <= STATS_MINOR_MAX


def _package_version(name: str) -> Optional[str]:
    if importlib.util.find_spec(name) is None:
        return None
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _plugin_version() -> Optional[str]:
    try:
        payload = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    version = payload.get("version")
    if version is None:
        return None
    return str(version)


def _split_version(text: str) -> Tuple[int, ...]:
    core = text.split("+", 1)[0].split("-", 1)[0].strip()
    nums: List[int] = []
    for part in core.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        nums.append(int(digits))
    return tuple(nums) or (0,)


def _cmp_version(left: str, right: str) -> int:
    a = _split_version(left)
    b = _split_version(right)
    width = max(len(a), len(b))
    a = a + (0,) * (width - len(a))
    b = b + (0,) * (width - len(b))
    return (a > b) - (a < b)


def _op_holds(installed: str, op: str, spec: str) -> bool:
    cmp = _cmp_version(installed, spec)
    if op == ">=":
        return cmp >= 0
    if op == ">":
        return cmp > 0
    if op == "<=":
        return cmp <= 0
    if op == "<":
        return cmp < 0
    if op == "==":
        return cmp == 0
    if op == "!=":
        return cmp != 0
    return False


def _parse_requirement_line(line: str) -> Optional[Tuple[str, str]]:
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    if text.startswith("-"):
        return None
    for sep in (";", "["):
        text = text.split(sep, 1)[0].strip()
    name_chars: List[str] = []
    rest = text
    for i, ch in enumerate(text):
        if ch.isalnum() or ch in "._-":
            name_chars.append(ch)
            continue
        rest = text[i:].strip()
        break
    else:
        rest = ""
    name = "".join(name_chars).replace("-", "_").lower()
    if not name:
        return None
    return name, rest


def _load_python_requirements(path: Path = REQUIREMENTS_TXT) -> Dict[str, str]:
    parsed: Dict[str, str] = {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return parsed
    for line in raw.splitlines():
        item = _parse_requirement_line(line)
        if item is None:
            continue
        name, spec = item
        parsed[name] = spec
    return parsed


def _satisfies_spec(installed: Optional[str], spec: str) -> bool:
    if not installed:
        return False
    if not spec:
        return True
    clauses = [part.strip() for part in spec.split(",") if part.strip()]
    for clause in clauses:
        op = None
        for candidate in (">=", "<=", "==", "!=", ">", "<"):
            if clause.startswith(candidate):
                op = candidate
                bound = clause[len(candidate) :].strip()
                break
        if op is None:
            return False
        if not _op_holds(installed, op, bound):
            return False
    return True


def _dependency_ready(
    python: Dict[str, Any], packages: Dict[str, Optional[str]]
) -> bool:
    if not python.get("supported_for_stats"):
        return False
    reqs = _load_python_requirements()
    for name in PACKAGE_NAMES:
        installed = packages.get(name)
        spec = reqs.get(name, "")
        if spec:
            if not _satisfies_spec(installed, spec):
                return False
        elif not installed:
            return False
    return True


def _is_venv(path: Path) -> bool:
    if not path.is_dir():
        return False
    if not (path / "pyvenv.cfg").is_file():
        return False
    unix = path / "bin" / "python"
    windows = path / "Scripts" / "python.exe"
    return unix.exists() or windows.exists()


def _venv_python(path: Path) -> Optional[str]:
    unix = path / "bin" / "python"
    if unix.exists():
        return str(unix)
    windows = path / "Scripts" / "python.exe"
    if windows.exists():
        return str(windows)
    return None


def _runtime_info() -> Dict[str, Any]:
    target = default_venv_path()
    exists = _is_venv(target)
    return {
        "recommended_target": str(target),
        "exists": exists,
        "python": _venv_python(target) if exists else None,
        "setup_command": (
            f"{sys.executable} {SETUP_RUNTIME} --python <python3.10-3.13> "
            f"--target {target}"
        ),
        "protected_untouched": list(PROTECTED_HOME_FILES),
    }


def _find_rscript() -> Optional[str]:
    for candidate in (
        "/opt/homebrew/bin/Rscript",
        "/usr/local/bin/Rscript",
        "Rscript",
    ):
        if candidate.startswith("/"):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
            continue
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _r_info() -> Dict[str, Any]:
    note = (
        "jsonlite is JSON I/O only; its presence does not mean R analysis "
        "methods are installed or scientifically validated."
    )
    rscript = _find_rscript()
    if rscript is None:
        return {
            "rscript": None,
            "available": False,
            "packages": {"jsonlite": None},
            "methods_ready": False,
            "note": note,
        }
    jsonlite_version: Optional[str] = None
    try:
        proc = subprocess.run(
            [rscript, "--vanilla", "-e", R_JSONLITE_PROBE],
            capture_output=True,
            text=True,
            timeout=R_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode == 0:
            text = (proc.stdout or "").strip()
            jsonlite_version = text or None
    except (OSError, subprocess.TimeoutExpired):
        jsonlite_version = None
    return {
        "rscript": rscript,
        "available": True,
        "packages": {"jsonlite": jsonlite_version},
        "methods_ready": False,
        "note": note,
    }


def _parse_sse(text: str) -> Any:
    chunks: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        chunks.append(data)
    if not chunks:
        raise ValueError("SSE response had no data")
    parsed = None
    last_error: Optional[Exception] = None
    for chunk in chunks:
        try:
            parsed = json.loads(chunk)
        except json.JSONDecodeError as exc:
            last_error = exc
            continue
        if isinstance(parsed, dict) and (
            "result" in parsed or "server_version" in parsed
        ):
            return parsed
    if parsed is not None:
        return parsed
    if last_error is not None:
        raise last_error
    raise ValueError("SSE data was not JSON")


def _extract_server_version(obj: Any) -> Optional[str]:
    if isinstance(obj, dict):
        if obj.get("server_version") is not None:
            return str(obj["server_version"])
        result = obj.get("result")
        if isinstance(result, dict):
            found = _extract_server_version(result)
            if found is not None:
                return found
            structured = result.get("structuredContent") or result.get("structured_content")
            found = _extract_server_version(structured)
            if found is not None:
                return found
            for item in result.get("content") or []:
                if not isinstance(item, dict) or item.get("type") != "text":
                    continue
                text = item.get("text") or ""
                try:
                    nested = json.loads(text)
                except (TypeError, json.JSONDecodeError):
                    continue
                found = _extract_server_version(nested)
                if found is not None:
                    return found
    return None


def _mcp_post(url: str, payload: Dict[str, Any]) -> Any:
    req = request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    with request.urlopen(req, timeout=MCP_TIMEOUT_SECONDS) as res:
        raw = res.read()
        content_type = (res.headers.get("Content-Type") or "").lower()
    text = raw.decode("utf-8", errors="replace")
    if "text/event-stream" in content_type or text.lstrip().startswith("data:"):
        return _parse_sse(text)
    return json.loads(text)


def check_mcp(url: str, *, skip_network: bool = False) -> Dict[str, Any]:
    if skip_network:
        return {"url": url, "reachable": False, "server_version": None}
    try:
        parsed = _mcp_post(url, PING_PAYLOAD)
        return {
            "url": url,
            "reachable": True,
            "server_version": _extract_server_version(parsed),
        }
    except Exception:
        return {"url": url, "reachable": False, "server_version": None}


def _resolve_project_dir(project_dir: Optional[str]) -> Path:
    if project_dir:
        return Path(project_dir).expanduser().resolve()
    return (Path.cwd() / DEFAULT_PROJECT_DIR_NAME).resolve()


def _read_schema_version(state_path: Path) -> Optional[int]:
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    if not isinstance(payload, dict):
        return None
    raw = payload.get("schema_version")
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def _project_info(project_dir: Optional[str] = None) -> Dict[str, Any]:
    resolved = _resolve_project_dir(project_dir)
    state_path = resolved / STATE_RELATIVE
    if not state_path.is_file():
        return {"dir": str(resolved), "exists": False, "schema_version": None}
    return {
        "dir": str(resolved),
        "exists": True,
        "schema_version": _read_schema_version(state_path),
    }


def _next_action(*, exists: bool, synthetic: bool, real: bool) -> str:
    if exists and synthetic:
        return NEXT_ACTION_PROJECT
    if real:
        return NEXT_ACTION_REAL
    return NEXT_ACTION_SYNTHETIC


def _validation_block() -> Dict[str, Any]:
    return {
        "hard_gates": "not_assessed",
        "plan_specific": "not_assessed",
        "scientific": False,
        "note": (
            "Package presence is not scientific validation, IRB approval, "
            "or a completed real-data analysis."
        ),
    }


def build_report(
    *,
    mcp_url: str = DEFAULT_MCP_URL,
    project_dir: Optional[str] = None,
    skip_network: bool = False,
) -> Dict[str, Any]:
    python = _python_info()
    packages = {name: _package_version(name) for name in PACKAGE_NAMES}
    synthetic = bool(python["ok"])
    dependency_ready = _dependency_ready(python, packages)
    real = bool(dependency_ready)
    project = _project_info(project_dir)
    return {
        "python": python,
        "packages": packages,
        "plugin_version": _plugin_version(),
        "mcp": check_mcp(mcp_url, skip_network=skip_network),
        "modes": {"synthetic": synthetic, "real": real},
        "next_action": _next_action(
            exists=bool(project["exists"]),
            synthetic=synthetic,
            real=real,
        ),
        "project": project,
        "runtime": _runtime_info(),
        "r": _r_info(),
        "dependency_ready": dependency_ready,
        "validation": _validation_block(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ResearchFellow environment preflight")
    parser.add_argument("--project-dir", help="Path to the project directory")
    parser.add_argument("--mcp-url", default=DEFAULT_MCP_URL, help="MCP server URL")
    parser.add_argument(
        "--skip-network",
        action="store_true",
        help="Skip MCP reachability probe (no remote calls)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    report = build_report(
        mcp_url=args.mcp_url,
        project_dir=args.project_dir,
        skip_network=args.skip_network,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["python"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
