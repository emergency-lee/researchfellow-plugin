#!/usr/bin/env python3
"""Create or reuse a user-local ResearchFellow stats runtime.

User-invoked only. Never installs with system pip, never edits shell rc files,
.Rprofile, .Renviron, or ~/.researchfellow/config.json. Does not delete an
existing non-venv target.

Usage:
    python3 setup_runtime.py --python /path/to/python3.12
    python3 setup_runtime.py --python python3.12 --target ~/.researchfellow/venv
    python3 setup_runtime.py --python python3.12 --r-library ~/.researchfellow/r-library
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = Path(__file__).resolve().parents[1]


def resolve_package_root(script_file: Optional[Path] = None) -> Path:
    """Native Codex package if BUILD-PROVENANCE.json is at SKILL_ROOT, else plugin root."""
    script = Path(script_file).resolve() if script_file is not None else Path(__file__).resolve()
    skill_root = script.parents[1]
    if (skill_root / "BUILD-PROVENANCE.json").is_file():
        return skill_root
    return script.parents[3]


PLUGIN_ROOT = resolve_package_root()
REQUIREMENTS_TXT = PLUGIN_ROOT / "requirements.txt"
REQUIREMENTS_R_TXT = PLUGIN_ROOT / "requirements-r.txt"
DEFAULT_TARGET = Path.home() / ".researchfellow" / "venv"
PROTECTED_NAMES = frozenset({"config.json", "queue.jsonl"})
STATS_MINOR_MIN = 10
STATS_MINOR_MAX = 13
R_CORE_PACKAGES = ("jsonlite",)
R_PACKAGE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9.]*$")
SYSTEM_R_PREFIXES = (
    "/usr/lib",
    "/usr/local/lib/R",
    "/Library/Frameworks/R.framework",
    "/opt/homebrew/lib/R",
    "/opt/homebrew/Cellar/r",
)
PROBE_TIMEOUT = 15
VENV_TIMEOUT = 120
PIP_TIMEOUT = 600
R_TIMEOUT = 600
R_VERIFY_TIMEOUT = 30

# commandArgs(TRUE) after Rscript -e EXPR <lib> <pkgs...>. Do not insert a
# standalone "--": Rscript includes that token in commandArgs(TRUE).
R_ARGS_PREFIX = (
    "args <- commandArgs(TRUE); "
    "if (length(args) && identical(args[[1]], '--')) args <- args[-1]; "
)
R_INSTALL_EXPR = (
    R_ARGS_PREFIX
    + "lib <- args[[1]]; pkgs <- args[-1]; "
    "dir.create(lib, recursive=TRUE, showWarnings=FALSE); "
    "install.packages(pkgs, lib=lib, repos='https://cloud.r-project.org')"
)
R_VERIFY_EXPR = (
    R_ARGS_PREFIX
    + "lib <- args[[1]]; pkgs <- args[-1]; fail <- 0L; "
    "for (p in pkgs) { "
    "ok <- requireNamespace(p, quietly=TRUE, lib.loc=lib); "
    "ver <- if (ok) as.character(utils::packageVersion(p, lib.loc=lib)) else ''; "
    "cat(p, if (ok) 'OK' else 'MISSING', ver, '\\n', sep='\\t'); "
    "if (!ok) fail <- 1L; }; "
    "if (fail) quit(status=2)"
)
R_ARGV_PROBE_EXPR = "writeLines(commandArgs(TRUE))"

_SECRET_URL = re.compile(r"(https?://)([^/@:\s]+):([^/@\s]+)@", re.IGNORECASE)
_SECRET_KV = re.compile(
    r"(?i)((?:token|api[_-]?key|password|secret|authorization)[=:\s]+)\S+"
)

_keep_logs: Optional[Path] = None


class SetupError(Exception):
    def __init__(self, category: str, *, code: int = 1) -> None:
        super().__init__(category)
        self.category = category
        self.code = code


def default_target() -> Path:
    return Path.home() / ".researchfellow" / "venv"


def run_argv(
    argv: Sequence[str],
    *,
    timeout: float,
    env: Optional[Mapping[str, str]] = None,
    cwd: Optional[str] = None,
) -> subprocess.CompletedProcess:
    if not argv or not isinstance(argv, (list, tuple)):
        raise SetupError("internal_argv")
    if isinstance(argv, str):
        raise SetupError("internal_argv")
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=dict(env) if env is not None else None,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
    )


def _emit(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _redact(text: str) -> str:
    text = _SECRET_URL.sub(r"\1<redacted>@", text)
    text = _SECRET_KV.sub(r"\1<redacted>", text)
    return text


def _record_log(label: str, proc: subprocess.CompletedProcess) -> None:
    if _keep_logs is None:
        return
    dest = _keep_logs
    dest.mkdir(parents=True, exist_ok=True)
    if dest.name in PROTECTED_NAMES:
        return
    path = dest / f"{label}.log"
    if path.name in PROTECTED_NAMES:
        return
    body = _redact(
        f"returncode={proc.returncode}\nstdout:\n{proc.stdout or ''}\n"
        f"stderr:\n{proc.stderr or ''}\n"
    )
    path.write_text(body, encoding="utf-8")


def _venv_python(target: Path) -> Path:
    unix = target / "bin" / "python"
    if unix.exists():
        return unix
    windows = target / "Scripts" / "python.exe"
    if windows.exists():
        return windows
    raise SetupError("venv_python_missing")


def is_venv(path: Path) -> bool:
    if not path.is_dir():
        return False
    if not (path / "pyvenv.cfg").is_file():
        return False
    unix = path / "bin" / "python"
    windows = path / "Scripts" / "python.exe"
    return unix.exists() or windows.exists()


def classify_target(path: Path) -> str:
    if not path.exists():
        return "missing"
    if is_venv(path):
        return "venv"
    return "non-venv"


def resolve_interpreter(value: str) -> Path:
    candidate = Path(value).expanduser()
    if candidate.exists():
        return candidate.resolve()
    found = shutil.which(value)
    if found:
        return Path(found).resolve()
    raise SetupError("interpreter_not_found")


def probe_python(executable: Path) -> Dict[str, Any]:
    argv = [
        str(executable),
        "-c",
        (
            "import json,sys; "
            "v=sys.version_info; "
            "print(json.dumps({"
            "'major':v.major,'minor':v.minor,'micro':v.micro,"
            "'executable':sys.executable,"
            "'prefix':sys.prefix,"
            "'base_prefix':sys.base_prefix}))"
        ),
    ]
    try:
        proc = run_argv(argv, timeout=PROBE_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise SetupError("interpreter_probe_failed") from exc
    _record_log("python-probe", proc)
    if proc.returncode != 0:
        raise SetupError("interpreter_probe_failed")
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise SetupError("interpreter_probe_failed") from exc
    if not isinstance(payload, dict):
        raise SetupError("interpreter_probe_failed")
    return payload


def python_supported(info: Dict[str, Any]) -> bool:
    major = int(info.get("major", -1))
    minor = int(info.get("minor", -1))
    return major == 3 and STATS_MINOR_MIN <= minor <= STATS_MINOR_MAX


def validate_base_python(info: Dict[str, Any]) -> None:
    if not python_supported(info):
        raise SetupError("unsupported_interpreter")


def validate_venv_python(info: Dict[str, Any], target: Path) -> None:
    if not python_supported(info):
        raise SetupError("unsupported_interpreter")
    prefix_raw = info.get("prefix")
    base_raw = info.get("base_prefix")
    if not prefix_raw:
        raise SetupError("venv_prefix_mismatch")
    prefix = Path(str(prefix_raw)).resolve()
    if prefix != target.resolve():
        raise SetupError("venv_prefix_mismatch")
    if not base_raw:
        raise SetupError("venv_not_isolated")
    if prefix == Path(str(base_raw)).resolve():
        raise SetupError("venv_not_isolated")


def ensure_target(target: Path) -> str:
    if target.name in PROTECTED_NAMES:
        raise SetupError("protected_path")
    kind = classify_target(target)
    if kind == "non-venv":
        raise SetupError("non_venv_target")
    return kind


def create_venv(python: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    proc = run_argv(
        [str(python), "-m", "venv", str(target)],
        timeout=VENV_TIMEOUT,
    )
    _record_log("venv-create", proc)
    if proc.returncode != 0:
        raise SetupError("venv_create_failed")
    if not is_venv(target):
        raise SetupError("venv_create_failed")


def install_python_requirements(venv_python: Path, requirements: Path) -> None:
    if not requirements.is_file():
        raise SetupError("requirements_missing")
    argv = [
        str(venv_python),
        "-m",
        "pip",
        "install",
        "--no-input",
        "--disable-pip-version-check",
        "-r",
        str(requirements),
    ]
    try:
        proc = run_argv(argv, timeout=PIP_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise SetupError("pip_timeout") from exc
    _record_log("pip-install", proc)
    if proc.returncode != 0:
        raise SetupError("package_install_failed")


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


def _is_system_r_lib(path: Path) -> bool:
    resolved = str(path.resolve())
    for prefix in SYSTEM_R_PREFIXES:
        if resolved == prefix or resolved.startswith(prefix + "/"):
            return True
    return False


def parse_r_packages(path: Path = REQUIREMENTS_R_TXT) -> List[str]:
    names: List[str] = []
    seen = set()
    for name in R_CORE_PACKAGES:
        names.append(name)
        seen.add(name)
    if not path.is_file():
        return names
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return names
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        token = re.split(r"[\s,>=<]+", text, maxsplit=1)[0].strip()
        if not R_PACKAGE_NAME.match(token):
            continue
        if token not in seen:
            names.append(token)
            seen.add(token)
    return names


def r_trailing_args(library: Path, packages: Sequence[str]) -> List[str]:
    return [str(library.resolve()), *[str(name) for name in packages]]


def build_rscript_argv(
    rscript: str,
    expr: str,
    library: Path,
    packages: Sequence[str],
) -> List[str]:
    return [rscript, "--vanilla", "-e", expr, *r_trailing_args(library, packages)]


def parse_r_verify_output(text: str, packages: Sequence[str]) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for line in (text or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name, status = parts[0].strip(), parts[1].strip()
        version = parts[2].strip() if len(parts) > 2 else ""
        if status == "OK" and name and version:
            found[name] = version
    missing = [name for name in packages if name not in found]
    if missing:
        raise SetupError("r_package_missing")
    return found


def verify_r_packages(
    rscript: str,
    library: Path,
    packages: Sequence[str],
) -> Dict[str, str]:
    argv = build_rscript_argv(rscript, R_VERIFY_EXPR, library, packages)
    try:
        proc = run_argv(argv, timeout=R_VERIFY_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise SetupError("r_verify_timeout") from exc
    _record_log("r-verify", proc)
    versions = parse_r_verify_output(proc.stdout or "", packages)
    if proc.returncode != 0:
        raise SetupError("r_package_missing")
    return versions


def install_r_packages(library: Path, packages: Sequence[str]) -> Dict[str, str]:
    if library.name in PROTECTED_NAMES:
        raise SetupError("protected_path")
    if library.exists() and library.is_file():
        raise SetupError("r_library_is_file")
    if _is_system_r_lib(library):
        raise SetupError("system_r_library")
    rscript = _find_rscript()
    if rscript is None:
        raise SetupError("r_script_missing")
    library.mkdir(parents=True, exist_ok=True)
    argv = build_rscript_argv(rscript, R_INSTALL_EXPR, library, packages)
    try:
        proc = run_argv(argv, timeout=R_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise SetupError("r_install_timeout") from exc
    _record_log("r-install", proc)
    if proc.returncode != 0:
        raise SetupError("r_install_failed")
    return verify_r_packages(rscript, library, packages)


def _guidance(
    *,
    venv_python: Path,
    r_library: Optional[Path],
) -> Dict[str, Any]:
    env: Dict[str, str] = {}
    if r_library is not None:
        env["R_LIBS_USER"] = str(r_library)
    python_cmd = f"{venv_python} {SCRIPT_DIR / 'env_check.py'}"
    runner = SCRIPT_DIR / "analysis_runner.py"
    notes = [
        f"Use this interpreter explicitly: {venv_python}",
        "Do not assume `python3` is the stats environment.",
        "Dependency installation is not scientific validation or IRB approval.",
        "Hard gates and plan-specific validation remain pending.",
    ]
    if r_library is not None:
        notes.append(
            f"For R, set R_LIBS_USER={r_library} (jsonlite only unless "
            "requirements-r.txt listed more; that is not all R methods)."
        )
        notes.append("Do not edit .Rprofile or .Renviron; pass R_LIBS_USER in the command env.")
    return {
        "python": str(venv_python),
        "env_check": python_cmd,
        "analysis_example": f"{venv_python} {runner} --mode synthetic --project-dir research",
        "env": env,
        "notes": notes,
    }


def setup(
    *,
    python: str,
    target: Path,
    requirements: Path,
    r_library: Optional[Path] = None,
) -> Dict[str, Any]:
    interpreter = resolve_interpreter(python)
    base_info = probe_python(interpreter)
    validate_base_python(base_info)
    kind = ensure_target(target)
    created = False
    if kind == "missing":
        create_venv(interpreter, target)
        created = True
    venv_python = _venv_python(target)
    venv_info = probe_python(venv_python)
    validate_venv_python(venv_info, target)
    install_python_requirements(venv_python, requirements)
    r_block: Optional[Dict[str, Any]] = None
    if r_library is not None:
        packages = parse_r_packages()
        versions = install_r_packages(r_library, packages)
        r_block = {
            "library": str(r_library),
            "packages": versions,
            "methods_ready": False,
            "note": (
                "Installed listed R packages into the user library only. "
                "jsonlite is I/O; this does not install or validate all R methods."
            ),
        }
    result = {
        "ok": True,
        "python": {
            "requested": str(interpreter),
            "version": (
                f"{venv_info.get('major')}.{venv_info.get('minor')}."
                f"{venv_info.get('micro')}"
            ),
            "supported": True,
            "venv_python": str(venv_python),
            "prefix": str(venv_info.get("prefix")),
        },
        "target": str(target),
        "created": created,
        "reused": not created,
        "requirements": str(requirements),
        "r": r_block,
        "guidance": _guidance(venv_python=venv_python, r_library=r_library),
        "untouched": ["config.json", "queue.jsonl", ".Rprofile", ".Renviron"],
    }
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create or reuse a user-local ResearchFellow Python venv"
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Base interpreter used to create the venv (Python 3.10–3.13)",
    )
    parser.add_argument(
        "--target",
        default=str(default_target()),
        help="User-local venv path (default: ~/.researchfellow/venv)",
    )
    parser.add_argument(
        "--requirements",
        default=str(REQUIREMENTS_TXT),
        help="requirements.txt to install into the venv",
    )
    parser.add_argument(
        "--r-library",
        default=None,
        help="Optional user R library path; install jsonlite (and requirements-r.txt if present)",
    )
    parser.add_argument(
        "--keep-logs",
        default=None,
        help="Optional directory for redacted pip/R logs (off by default)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    global _keep_logs
    args = build_parser().parse_args(argv)
    target = Path(args.target).expanduser()
    requirements = Path(args.requirements).expanduser()
    r_library = Path(args.r_library).expanduser() if args.r_library else None
    _keep_logs = Path(args.keep_logs).expanduser() if args.keep_logs else None
    try:
        result = setup(
            python=args.python,
            target=target,
            requirements=requirements,
            r_library=r_library,
        )
    except SetupError as exc:
        _emit(
            {
                "ok": False,
                "error": exc.category,
                "target": str(target),
                "guidance": {
                    "notes": [
                        "Fix the error and re-run. Existing non-venv paths are never deleted.",
                        "Pass --python with a 3.10–3.13 interpreter; do not use host python3 if it is 3.14+.",
                    ]
                },
            }
        )
        return exc.code
    except subprocess.TimeoutExpired:
        _emit({"ok": False, "error": "timeout", "target": str(target)})
        return 1
    _emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
