#!/usr/bin/env python3
"""Build a deterministic self-contained Codex skill from canonical ResearchFellow.

Default output: <repo>/codex/researchfellow
Native SKILL.md is copied from adapters/codex/SKILL.md (not authored here).
Canonical skills/researchfellow/SKILL.md is transformed into references/workflow.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


REPO_ROOT = Path(__file__).resolve().parent.parent
CANONICAL_REL = Path("skills") / "researchfellow"
NATIVE_SKILL_REL = Path("adapters") / "codex" / "SKILL.md"
DEFAULT_OUTPUT_REL = Path("codex") / "researchfellow"
COPY_DIRS = ("scripts", "templates", "references", "assets")
TEXT_SUFFIXES = {".md", ".txt", ".html"}
SKIP_DIR_NAMES = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo"}
WORKFLOW_REL = Path("references") / "workflow.md"
AGENTS_REL = Path("agents") / "openai.yaml"
PROVENANCE_NAME = "BUILD-PROVENANCE.json"
NATIVE_SKILL_OUT = Path("SKILL.md")
PLUGIN_JSON_SRC = Path(".claude-plugin") / "plugin.json"
BUILDER_REL = Path("scripts") / "build_codex_skill.py"
SOURCE_REPO_URL = "https://github.com/emergency-lee/researchfellow-plugin"
PROVENANCE_SCHEMA_VERSION = 2
RUNTIME_ROOT_FILES: Tuple[Tuple[Path, Path], ...] = (
    (Path("requirements.txt"), Path("requirements.txt")),
    (Path("requirements-r.txt"), Path("requirements-r.txt")),
    (Path("requirements-r-firth.txt"), Path("requirements-r-firth.txt")),
    (Path("requirements-r-mi.txt"), Path("requirements-r-mi.txt")),
    (PLUGIN_JSON_SRC, Path("plugin.json")),
    (Path("scripts") / "evaluate_search.py", Path("scripts") / "evaluate_search.py"),
)

CLAUDE_ROOT = "${CLAUDE_PLUGIN_ROOT}/skills/researchfellow"
RF_ROOT = "${RF_SKILL_ROOT}"

_ALIAS_PHRASES: Tuple[Tuple[str, str], ...] = (
    (r"/rf \(or /researchfellow\)", "$researchfellow"),
    (r"`/rf` \(or `/researchfellow`\)", "`$researchfellow`"),
    (r"`/rf` or `/researchfellow`", "`$researchfellow`"),
    (r"on `/rf` or `/researchfellow`", "on `$researchfellow`"),
    (r"/rf\s*\(=\s*/researchfellow\)", "$researchfellow"),
    (r"`/rf`와 `/researchfellow`", "`$researchfellow`"),
)
_RESEARCHFELLOW_CMD = re.compile(r"(?<![\w./])\/researchfellow(?![\w./-])")
_RF_CMD = re.compile(r"(?<![\w./$])\/rf(?![\w-])")
_REF_PREFIX = re.compile(r"(?<![\w./])references/")
_TEMPLATES_PREFIX = re.compile(r"(?<![\w./])templates/")
_SCRIPTS_PREFIX = re.compile(r"(?<![\w./])scripts/")


class BuildError(Exception):
    """Refused or invalid build request."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def transform_text(text: str) -> str:
    """Portable-path / host-bridge transforms for copied text documents."""
    text = text.replace(CLAUDE_ROOT, RF_ROOT)
    text = text.replace("${CLAUDE_PLUGIN_ROOT}", RF_ROOT)
    text = text.replace("AskUserQuestion", "an ordinary short chat question")
    for pattern, repl in _ALIAS_PHRASES:
        text = re.sub(pattern, repl, text)
    text = _RESEARCHFELLOW_CMD.sub("$researchfellow", text)
    text = _RF_CMD.sub("$researchfellow", text)
    return text


def fix_workflow_relpaths(text: str) -> str:
    """Canonical SKILL.md now lives under references/; fix relative prefixes."""
    text = _REF_PREFIX.sub("", text)
    text = _TEMPLATES_PREFIX.sub("../templates/", text)
    text = _SCRIPTS_PREFIX.sub("../scripts/", text)
    return text


def _is_skipped_file(name: str) -> bool:
    if name.startswith("."):
        return True
    return Path(name).suffix in SKIP_SUFFIXES


def iter_source_files(canonical: Path, rel_dir: str) -> Iterable[Path]:
    base = canonical / rel_dir
    if not base.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".")
        )
        for name in sorted(filenames):
            if _is_skipped_file(name):
                continue
            yield Path(dirpath) / name


def encode_text_file(src: Path, *, workflow: bool = False) -> bytes:
    raw = src.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw
    text = transform_text(text)
    if workflow:
        text = fix_workflow_relpaths(text)
    return text.encode("utf-8")


def agents_yaml() -> bytes:
    return (
        "interface:\n"
        '  display_name: "ResearchFellow"\n'
        '  short_description: "Retrospective clinical research co-researcher"\n'
        '  default_prompt: "Use $researchfellow"\n'
    ).encode("utf-8")


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def validate_output(repo: Path, output: Path, *, explicit: bool) -> None:
    output = output.resolve()
    default = (repo / DEFAULT_OUTPUT_REL).resolve()
    if output.is_file():
        raise BuildError(f"refusing to overwrite file: {output}")

    blocked_exact = {
        repo.resolve(),
        (repo / "skills").resolve(),
        (repo / CANONICAL_REL).resolve(),
        (repo / "adapters").resolve(),
        (repo / "adapters" / "codex").resolve(),
        (repo / "tests").resolve(),
        (repo / "scripts").resolve(),
        (repo / "codex").resolve(),
        (repo / "codex" / "skill-dialogue-test").resolve(),
    }
    if output in blocked_exact:
        raise BuildError(f"refusing to overwrite protected path: {output}")

    blocked_trees = [
        (repo / CANONICAL_REL).resolve(),
        (repo / "adapters").resolve(),
        (repo / "tests").resolve(),
        (repo / "scripts").resolve(),
        (repo / "codex" / "skill-dialogue-test").resolve(),
    ]
    for tree in blocked_trees:
        if tree.exists() and _inside(output, tree):
            raise BuildError(f"refusing to overwrite protected path: {output}")
        if tree.exists() and _inside(tree, output):
            raise BuildError(
                f"refusing output that would contain source trees: {output}"
            )

    if not explicit and output != default:
        raise BuildError(f"refusing output outside expected skill target: {output}")


def _posix(path: Path) -> str:
    return path.as_posix()


def plan_build(repo: Path) -> Tuple[Dict[str, bytes], Dict[str, str]]:
    """Return (relative output path -> bytes, source relpath -> sha256)."""
    canonical = repo / CANONICAL_REL
    native = repo / NATIVE_SKILL_REL
    if not canonical.is_dir():
        raise BuildError(f"canonical skill missing: {canonical}")
    if not native.is_file():
        raise BuildError(f"native Codex SKILL missing: {native}")

    planned: Dict[str, bytes] = {}
    source_hashes: Dict[str, str] = {}

    native_bytes = native.read_bytes()
    planned[_posix(NATIVE_SKILL_OUT)] = native_bytes
    source_hashes[_posix(NATIVE_SKILL_REL)] = sha256_bytes(native_bytes)

    skill_src = canonical / "SKILL.md"
    if not skill_src.is_file():
        raise BuildError(f"canonical SKILL.md missing: {skill_src}")
    source_hashes[_posix(CANONICAL_REL / "SKILL.md")] = sha256_file(skill_src)
    planned[_posix(WORKFLOW_REL)] = encode_text_file(skill_src, workflow=True)

    for rel_dir in COPY_DIRS:
        for src in iter_source_files(canonical, rel_dir):
            rel = src.relative_to(canonical)
            source_hashes[_posix(CANONICAL_REL / rel)] = sha256_file(src)
            if src.suffix.lower() in TEXT_SUFFIXES:
                planned[_posix(rel)] = encode_text_file(src)
            else:
                planned[_posix(rel)] = src.read_bytes()

    # Ship the sibling writing skill as local reading material, not a nested
    # discoverable SKILL.md. Keep its own relative links intact.
    writing = Path("skills/plain-science")
    guide = Path("references/plain-science")
    for rel in ("SKILL.md", "references/wording.md", "references/structure.md", "references/evidence.md"):
        src = writing / rel
        dest = guide / ("guide.md" if rel == "SKILL.md" else rel)
        planned[_posix(dest)] = (repo / src).read_bytes()
        source_hashes[_posix(src)] = sha256_bytes(planned[_posix(dest)])
    editing = "references/manuscript-editing.md"
    planned[editing] = planned[editing].replace(
        b"../../plain-science/SKILL.md", b"plain-science/guide.md"
    )

    for src_rel, dest_rel in RUNTIME_ROOT_FILES:
        src = repo / src_rel
        if not src.is_file():
            raise BuildError(f"runtime source missing: {src}")
        planned[_posix(dest_rel)] = src.read_bytes()
        source_hashes[_posix(src_rel)] = sha256_file(src)

    planned[_posix(AGENTS_REL)] = agents_yaml()
    return planned, source_hashes


def plugin_version_from_source(repo: Path) -> str:
    src = repo / PLUGIN_JSON_SRC
    try:
        payload = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    version = payload.get("version")
    return str(version) if version is not None else ""


def digest_source_hashes(source_hashes: Dict[str, str]) -> str:
    blob = json.dumps(
        source_hashes, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256_bytes(blob)


def make_provenance(
    repo: Path,
    planned: Dict[str, bytes],
    source_hashes: Dict[str, str],
) -> dict:
    hashes = dict(source_hashes)
    hashes[_posix(BUILDER_REL)] = sha256_file(repo / BUILDER_REL)
    hashes = {k: hashes[k] for k in sorted(hashes)}
    generated = sorted(set(planned) | {PROVENANCE_NAME})
    return {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "plugin_version": plugin_version_from_source(repo),
        "source_hashes": hashes,
        "generated_paths": generated,
        "content_digest": digest_source_hashes(hashes),
        "source_repo_url": SOURCE_REPO_URL,
    }


def provenance_bytes(payload: dict) -> bytes:
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def check_drift(output: Path, planned: Dict[str, bytes]) -> int:
    if not output.is_dir():
        print(f"drift: output missing: {output}", file=sys.stderr)
        return 1
    drifted = False
    for rel, data in sorted(planned.items()):
        dest = output / rel
        if not dest.is_file():
            print(f"drift: missing {rel}", file=sys.stderr)
            drifted = True
            continue
        existing = dest.read_bytes()
        if existing != data:
            print(f"drift: content {rel}", file=sys.stderr)
            drifted = True
    return 1 if drifted else 0


def _write_file(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)


def write_planned(output: Path, planned: Dict[str, bytes]) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for rel, data in sorted(planned.items()):
        _write_file(output / rel, data)


def build(
    repo: Path,
    output: Path,
    *,
    check: bool,
    explicit_output: bool,
) -> int:
    planned, source_hashes = plan_build(repo)
    payload = make_provenance(repo, planned, source_hashes)
    planned[PROVENANCE_NAME] = provenance_bytes(payload)
    if check:
        return check_drift(output, planned)
    validate_output(repo, output, explicit=explicit_output)
    write_planned(output, planned)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a self-contained Codex skill from ResearchFellow",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="skill directory (default: <repo>/codex/researchfellow)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate drift without modifying output",
    )
    args = parser.parse_args(argv)
    repo = REPO_ROOT
    explicit = args.output is not None
    output = args.output if explicit else repo / DEFAULT_OUTPUT_REL
    if not output.is_absolute():
        output = (Path.cwd() / output).resolve()
    else:
        output = output.resolve()
    try:
        return build(repo, output, check=args.check, explicit_output=explicit)
    except BuildError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
