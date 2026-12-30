"""Codex skill builder: deterministic package, portable paths, drift check."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_codex_skill as bcs  # noqa: E402

BUILDER = SCRIPTS / "build_codex_skill.py"
NATIVE_SKILL = ROOT / "adapters" / "codex" / "SKILL.md"
CANONICAL_SKILL = ROOT / "skills" / "researchfellow" / "SKILL.md"
PY = sys.executable

FIRTH_MANIFEST_NAME = "requirements-r-firth.txt"
MI_MANIFEST_NAME = "requirements-r-mi.txt"
CORE_R_MANIFEST_NAME = "requirements-r.txt"
EVALUATOR_REL = Path("scripts") / "evaluate_search.py"
CI_WORKFLOW = Path(".github") / "workflows" / "ci.yml"
CORE_R_PACKAGES = ("jsonlite", "sandwich")
FIRTH_R_PACKAGES = ("logistf",)
MI_R_PACKAGES = ("mice",)
CI_SCOPED_R_PACKAGES = CORE_R_PACKAGES + FIRTH_R_PACKAGES + MI_R_PACKAGES
REQUIRED_RUNTIME_ROOT = (
    Path("requirements.txt"),
    Path(CORE_R_MANIFEST_NAME),
    Path(FIRTH_MANIFEST_NAME),
    Path(MI_MANIFEST_NAME),
    EVALUATOR_REL,
    Path(".claude-plugin") / "plugin.json",
)


def _wait_native_skill() -> Path:
    for _ in range(20):
        if NATIVE_SKILL.is_file():
            return NATIVE_SKILL
        time.sleep(0.25)
    pytest.skip("parent native adapters/codex/SKILL.md not yet present")


def _expected_plugin_version() -> str:
    return json.loads(
        (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )["version"]


def _run_builder(*args: str, cwd=None):
    return subprocess.run(
        [PY, str(BUILDER), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd or ROOT),
    )


def _require_runtime_root_files() -> None:
    missing = [rel.as_posix() for rel in REQUIRED_RUNTIME_ROOT if not (ROOT / rel).is_file()]
    if missing:
        pytest.fail("required runtime root files missing: " + ", ".join(missing))


def _r_package_names(path: Path) -> list[str]:
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        names.append(stripped.split()[0])
    return names


def _copy_source_archive(dest: Path) -> Path:
    """Exact copy of actual worktree sources. No fake manifests/evaluator."""
    _wait_native_skill()
    _require_runtime_root_files()
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BUILDER, dest / "scripts" / "build_codex_skill.py")
    shutil.copytree(
        ROOT / "skills" / "researchfellow",
        dest / "skills" / "researchfellow",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"),
    )
    shutil.copytree(ROOT / "skills/plain-science", dest / "skills/plain-science")
    (dest / "adapters" / "codex").mkdir(parents=True, exist_ok=True)
    shutil.copy2(NATIVE_SKILL, dest / "adapters" / "codex" / "SKILL.md")
    shutil.copy2(ROOT / "requirements.txt", dest / "requirements.txt")
    shutil.copy2(ROOT / CORE_R_MANIFEST_NAME, dest / CORE_R_MANIFEST_NAME)
    (dest / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        ROOT / ".claude-plugin" / "plugin.json",
        dest / ".claude-plugin" / "plugin.json",
    )
    shutil.copy2(ROOT / FIRTH_MANIFEST_NAME, dest / FIRTH_MANIFEST_NAME)
    shutil.copy2(ROOT / MI_MANIFEST_NAME, dest / MI_MANIFEST_NAME)
    shutil.copy2(ROOT / EVALUATOR_REL, dest / EVALUATOR_REL)
    return dest


def _run_copied_builder(archive: Path, *args: str):
    builder = archive / "scripts" / "build_codex_skill.py"
    return subprocess.run(
        [PY, str(builder), *args],
        capture_output=True,
        text=True,
        cwd=str(archive),
    )


def _file_bytes(root: Path) -> dict:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _build_to(dest: Path):
    _wait_native_skill()
    _require_runtime_root_files()
    result = _run_builder("--output", str(dest))
    assert result.returncode == 0, result.stderr
    return dest


@pytest.fixture
def built(tmp_path):
    return _build_to(tmp_path / "researchfellow")


def _text_files(root: Path):
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".md", ".txt", ".html", ".yaml", ".yml"}:
            yield path


def test_transform_replaces_claude_root_and_aliases():
    raw = (
        "python3 ${CLAUDE_PLUGIN_ROOT}/skills/researchfellow/scripts/foo.py\n"
        "Start with /rf (or /researchfellow).\n"
        "show the 5+1 starting points with AskUserQuestion\n"
    )
    out = bcs.transform_text(raw)
    assert "${RF_SKILL_ROOT}/scripts/foo.py" in out
    assert "CLAUDE_PLUGIN_ROOT" not in out
    assert "AskUserQuestion" not in out
    assert "/rf" not in out
    assert "/researchfellow" not in out
    assert "$researchfellow" in out
    assert "ordinary short chat question" in out


def test_workflow_relpaths_point_to_siblings_and_parents():
    text = (
        "see `references/guardrails.md` and "
        "`templates/project-init.json` and `scripts/env_check.py` "
        "and ${RF_SKILL_ROOT}/scripts/telemetry.py"
    )
    out = bcs.fix_workflow_relpaths(text)
    assert "`guardrails.md`" in out
    assert "`../templates/project-init.json`" in out
    assert "`../scripts/env_check.py`" in out
    assert "${RF_SKILL_ROOT}/scripts/telemetry.py" in out
    assert "references/" not in out


def test_build_writes_native_metadata_and_workflow(built):
    assert (built / "SKILL.md").is_file()
    assert (built / "references" / "workflow.md").is_file()
    assert (built / "agents" / "openai.yaml").is_file()
    assert (built / "BUILD-PROVENANCE.json").is_file()
    assert (built / "scripts" / "telemetry.py").is_file()
    yaml = (built / "agents" / "openai.yaml").read_text(encoding="utf-8")
    assert "default_prompt:" in yaml
    assert "$researchfellow" in yaml
    native = _wait_native_skill().read_bytes()
    assert (built / "SKILL.md").read_bytes() == native


def test_no_claude_env_remaining(built):
    for path in _text_files(built):
        text = path.read_text(encoding="utf-8")
        assert "CLAUDE_PLUGIN_ROOT" not in text, path
        assert "AskUserQuestion" not in text, path


def test_source_retained_after_build(built):
    src = CANONICAL_SKILL.read_text(encoding="utf-8")
    assert "${CLAUDE_PLUGIN_ROOT}/skills/researchfellow" in src
    assert "AskUserQuestion" in src
    assert "/rf" in src
    native = _wait_native_skill()
    assert native.is_file()


def test_workflow_uses_portable_root_and_relpaths(built):
    text = (built / "references" / "workflow.md").read_text(encoding="utf-8")
    assert "${RF_SKILL_ROOT}/scripts/" in text
    assert "CLAUDE_PLUGIN_ROOT" not in text
    assert "`knowledge-harness.md`" in text or "(knowledge-harness.md)" in text
    assert "references/knowledge-harness.md" not in text
    assert "../templates/project-init.json" in text
    assert "$researchfellow" in text
    assert "ordinary short chat question" in text


def test_copied_docs_transformed(built):
    entry = (built / "references" / "entry-points.md").read_text(encoding="utf-8")
    assert "AskUserQuestion" not in entry
    assert "$researchfellow" in entry
    synth = (built / "references" / "synthetic-data.md").read_text(encoding="utf-8")
    assert "${RF_SKILL_ROOT}/scripts/synth_builder.py" in synth
    assert "CLAUDE_PLUGIN_ROOT" not in synth
    assert "ordinary short chat question" in synth


def test_pycache_excluded(built):
    for path in built.rglob("*"):
        assert path.name != "__pycache__"
        assert path.suffix != ".pyc"


def test_artifact_file_closure_and_provenance(built):
    expected = json.loads(
        (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )["version"]
    payload = json.loads((built / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert "canonical_git_head" not in payload
    assert payload["plugin_version"] == expected
    assert "scripts/build_codex_skill.py" in payload["source_hashes"]
    assert payload["source_hashes"]["scripts/build_codex_skill.py"] == bcs.sha256_file(
        BUILDER
    )
    recomputed = bcs.sha256_bytes(
        json.dumps(
            payload["source_hashes"], sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    )
    assert payload["content_digest"] == recomputed
    assert "skills/researchfellow/SKILL.md" in payload["source_hashes"]
    assert "adapters/codex/SKILL.md" in payload["source_hashes"]
    assert payload["source_hashes"]["skills/researchfellow/SKILL.md"] == bcs.sha256_file(
        CANONICAL_SKILL
    )
    assert payload["source_hashes"]["requirements.txt"] == bcs.sha256_file(
        ROOT / "requirements.txt"
    )
    assert payload["source_hashes"]["requirements-r.txt"] == bcs.sha256_file(
        ROOT / "requirements-r.txt"
    )
    assert payload["source_hashes"][".claude-plugin/plugin.json"] == bcs.sha256_file(
        ROOT / ".claude-plugin" / "plugin.json"
    )
    assert payload["source_hashes"][FIRTH_MANIFEST_NAME] == bcs.sha256_file(
        ROOT / FIRTH_MANIFEST_NAME
    )
    assert payload["source_hashes"][MI_MANIFEST_NAME] == bcs.sha256_file(
        ROOT / MI_MANIFEST_NAME
    )
    assert payload["source_hashes"][EVALUATOR_REL.as_posix()] == bcs.sha256_file(
        ROOT / EVALUATOR_REL
    )
    assert (built / FIRTH_MANIFEST_NAME).read_bytes() == (
        ROOT / FIRTH_MANIFEST_NAME
    ).read_bytes()
    assert (built / MI_MANIFEST_NAME).read_bytes() == (ROOT / MI_MANIFEST_NAME).read_bytes()
    assert (built / EVALUATOR_REL).read_bytes() == (ROOT / EVALUATOR_REL).read_bytes()
    generated = payload["generated_paths"]
    assert generated == sorted(generated)
    for rel in generated:
        dest = built / rel
        assert dest.is_file(), rel
    assert "BUILD-PROVENANCE.json" in generated
    assert "references/workflow.md" in generated
    assert "agents/openai.yaml" in generated
    assert "SKILL.md" in generated
    assert "plugin.json" in generated
    assert "requirements.txt" in generated
    assert "requirements-r.txt" in generated
    assert FIRTH_MANIFEST_NAME in generated
    assert MI_MANIFEST_NAME in generated
    assert EVALUATOR_REL.as_posix() in generated


def test_check_clean_then_drift(built):
    clean = _run_builder("--check", "--output", str(built))
    assert clean.returncode == 0, clean.stderr
    before = {
        p.relative_to(built).as_posix(): (p.stat().st_mtime_ns, p.read_bytes())
        for p in built.rglob("*")
        if p.is_file()
    }
    again = _run_builder("--check", "--output", str(built))
    assert again.returncode == 0
    after = {
        p.relative_to(built).as_posix(): (p.stat().st_mtime_ns, p.read_bytes())
        for p in built.rglob("*")
        if p.is_file()
    }
    assert before == after
    target = built / "references" / "workflow.md"
    target.write_bytes(target.read_bytes() + b"\n# drift\n")
    drifted = _run_builder("--check", "--output", str(built))
    assert drifted.returncode != 0
    assert "drift" in drifted.stderr.lower()


def test_refuses_overwrite_canonical_source():
    _wait_native_skill()
    src = CANONICAL_SKILL.read_bytes()
    result = _run_builder("--output", str(ROOT / "skills" / "researchfellow"))
    assert result.returncode != 0
    assert CANONICAL_SKILL.read_bytes() == src
    assert NATIVE_SKILL.is_file()
    assert "refus" in result.stderr.lower() or "protect" in result.stderr.lower()


def test_refuses_overwrite_scripts_tree():
    scripts_dir = ROOT / "scripts"
    builder_before = BUILDER.read_bytes()
    evaluator_before = (ROOT / EVALUATOR_REL).read_bytes()
    result = _run_builder("--output", str(scripts_dir))
    assert result.returncode != 0
    assert BUILDER.read_bytes() == builder_before
    assert (ROOT / EVALUATOR_REL).read_bytes() == evaluator_before
    assert "refus" in result.stderr.lower() or "protect" in result.stderr.lower()


def test_refuses_default_when_explicit_points_at_dialogue_skill():
    _wait_native_skill()
    sibling = ROOT / "codex" / "skill-dialogue-test"
    if not sibling.exists():
        pytest.skip("sibling skill-dialogue-test not present")
    marker = sibling / "SKILL.md"
    before = marker.read_bytes() if marker.is_file() else None
    result = _run_builder("--output", str(sibling))
    assert result.returncode != 0
    if before is not None:
        assert marker.read_bytes() == before


def test_safe_refresh_leaves_unknown_files(tmp_path):
    dest = tmp_path / "researchfellow"
    _build_to(dest)
    extra = dest / "notes-from-other-worker.txt"
    extra.write_text("keep me\n", encoding="utf-8")
    result = _run_builder("--output", str(dest))
    assert result.returncode == 0, result.stderr
    assert extra.read_text(encoding="utf-8") == "keep me\n"


def _load_script(path: Path, name: str):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_standalone_env_check_skip_network(built, monkeypatch):
    import subprocess

    script = built / "scripts" / "env_check.py"
    help_proc = subprocess.run(
        [PY, str(script), "--help"], capture_output=True, text=True, check=False
    )
    assert help_proc.returncode == 0, help_proc.stderr
    assert "--skip-network" in help_proc.stdout

    def boom(*_a, **_k):
        raise AssertionError("urlopen called")

    mod = _load_script(script, "env_check_native")
    monkeypatch.setattr(mod.request, "urlopen", boom)
    report = mod.build_report(skip_network=True)
    expected = _expected_plugin_version()
    assert report["plugin_version"] == expected
    assert report["mcp"]["reachable"] is False
    specs = mod._load_python_requirements()
    assert specs["pandas"].startswith(">=")
    assert "statsmodels" in specs and "lifelines" in specs
    setup_path = str((built / "scripts" / "setup_runtime.py").resolve())
    assert setup_path in report["runtime"]["setup_command"]
    assert "skills/researchfellow/scripts" not in report["runtime"]["setup_command"]

    proc = subprocess.run(
        [PY, str(script), "--skip-network"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode in (0, 1), proc.stderr
    cli = json.loads(proc.stdout)
    assert cli["plugin_version"] == expected
    assert cli["mcp"]["reachable"] is False
    assert setup_path in cli["runtime"]["setup_command"]
    assert set(cli["packages"]) >= {"pandas", "statsmodels", "lifelines"}


def test_standalone_setup_requirements_path_without_install(built):
    script = built / "scripts" / "setup_runtime.py"
    mod = _load_script(script, "setup_runtime_native")
    assert mod.PLUGIN_ROOT == built.resolve()
    assert mod.REQUIREMENTS_TXT == (built / "requirements.txt").resolve()
    assert mod.REQUIREMENTS_TXT.is_file()
    assert mod.REQUIREMENTS_R_TXT == (built / "requirements-r.txt").resolve()
    default = mod.build_parser().get_default("requirements")
    assert default == str(mod.REQUIREMENTS_TXT)
    assert "pandas" in mod.REQUIREMENTS_TXT.read_text(encoding="utf-8")
    guidance = mod._guidance(venv_python=Path("/x/python"), r_library=None)
    assert str((built / "scripts" / "env_check.py").resolve()) in guidance["env_check"]
    assert str((built / "scripts" / "analysis_runner.py").resolve()) in guidance[
        "analysis_example"
    ]


def test_unrelated_git_commit_does_not_change_output_or_check(tmp_path):
    archive = _copy_source_archive(tmp_path / "archive")
    dest_a = tmp_path / "destA"
    dest_b = tmp_path / "destB"

    def git(*args: str):
        return subprocess.run(
            ["git", "-C", str(archive), *args],
            capture_output=True,
            text=True,
            check=True,
        )

    git("init")
    git("config", "user.name", "rf-test")
    git("config", "user.email", "rf-test@example.com")
    git("config", "commit.gpgsign", "false")
    git("add", "-A")
    git("commit", "--no-verify", "-m", "initial")

    first = _run_copied_builder(archive, "--output", str(dest_a))
    assert first.returncode == 0, first.stderr

    (archive / "unrelated.txt").write_text("noise\n", encoding="utf-8")
    git("add", "unrelated.txt")
    git("commit", "--no-verify", "-m", "unrelated")

    second = _run_copied_builder(archive, "--output", str(dest_b))
    assert second.returncode == 0, second.stderr
    assert _file_bytes(dest_a) == _file_bytes(dest_b)

    check = _run_copied_builder(archive, "--check", "--output", str(dest_a))
    assert check.returncode == 0, check.stderr


def test_source_edit_changes_digest_and_fails_check(tmp_path):
    archive = _copy_source_archive(tmp_path / "archive")
    dest = tmp_path / "dest"
    first = _run_copied_builder(archive, "--output", str(dest))
    assert first.returncode == 0, first.stderr
    before = json.loads((dest / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))

    skill = archive / "skills" / "researchfellow" / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "\n# mutated\n", encoding="utf-8")

    drifted = _run_copied_builder(archive, "--check", "--output", str(dest))
    assert drifted.returncode != 0
    assert "drift" in drifted.stderr.lower()

    rebuilt = _run_copied_builder(archive, "--output", str(dest))
    assert rebuilt.returncode == 0, rebuilt.stderr
    after = json.loads((dest / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    assert after["content_digest"] != before["content_digest"]


def test_builder_hash_is_generation_input(built):
    payload = json.loads((built / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    assert payload["source_hashes"]["scripts/build_codex_skill.py"] == bcs.sha256_file(
        BUILDER
    )


def test_build_from_source_archive_without_git(tmp_path):
    archive = _copy_source_archive(tmp_path / "archive")
    assert not (archive / ".git").exists()
    dest = tmp_path / "dest"
    built = _run_copied_builder(archive, "--output", str(dest))
    assert built.returncode == 0, built.stderr
    payload = json.loads((dest / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert payload["content_digest"]
    assert payload["plugin_version"]
    assert payload["source_hashes"]
    assert payload["generated_paths"]
    assert "canonical_git_head" not in payload
    check = _run_copied_builder(archive, "--check", "--output", str(dest))
    assert check.returncode == 0, check.stderr


def test_plan_build_includes_actual_07_runtime_files():
    _require_runtime_root_files()
    planned, hashes = bcs.plan_build(ROOT)
    for rel in (FIRTH_MANIFEST_NAME, MI_MANIFEST_NAME, EVALUATOR_REL.as_posix()):
        src = ROOT / rel
        assert planned[rel] == src.read_bytes()
        assert hashes[rel] == bcs.sha256_file(src)


def test_r_manifest_names_match_ci_scoped_install():
    core = _r_package_names(ROOT / CORE_R_MANIFEST_NAME)
    firth = _r_package_names(ROOT / FIRTH_MANIFEST_NAME)
    mi = _r_package_names(ROOT / MI_MANIFEST_NAME)
    assert core == list(CORE_R_PACKAGES)
    assert firth == list(FIRTH_R_PACKAGES)
    assert mi == list(MI_R_PACKAGES)
    assert "logistf" not in core
    assert "mice" not in core
    ci = (ROOT / CI_WORKFLOW).read_text(encoding="utf-8")
    match = re.search(r"pkgs <- c\(([^)]+)\)", ci)
    assert match, "CI scoped install list not found"
    ci_pkgs = tuple(re.findall(r'"([^"]+)"', match.group(1)))
    declared = CORE_R_PACKAGES + FIRTH_R_PACKAGES + MI_R_PACKAGES
    assert ci_pkgs == CI_SCOPED_R_PACKAGES
    assert set(ci_pkgs) == set(declared)


def test_runtime_root_files_constant_includes_07_names():
    dests = {dest.as_posix() for _, dest in bcs.RUNTIME_ROOT_FILES}
    srcs = {src.as_posix() for src, _ in bcs.RUNTIME_ROOT_FILES}
    assert FIRTH_MANIFEST_NAME in srcs
    assert FIRTH_MANIFEST_NAME in dests
    assert MI_MANIFEST_NAME in srcs
    assert MI_MANIFEST_NAME in dests
    assert EVALUATOR_REL.as_posix() in srcs
    assert EVALUATOR_REL.as_posix() in dests
    assert "requirements.txt" in dests
    assert CORE_R_MANIFEST_NAME in dests
    assert "plugin.json" in dests


def test_plain_science_is_local_and_portable(built):
    for skill, target in [(ROOT / "skills/researchfellow", "../../plain-science/SKILL.md"),
                          (built, "plain-science/guide.md")]:
        refs = skill / "references"
        assert "manuscript-editing.md" in (skill / "SKILL.md").read_text()
        assert (refs / "workflow-steps.md").read_text().count("](manuscript-editing.md)") == 3
        assert f"]({target})" in (refs / "manuscript-editing.md").read_text()
        guide = (refs / target).resolve()
        assert guide.read_bytes() == (ROOT / "skills/plain-science/SKILL.md").read_bytes()
        for topic in ("wording", "structure", "evidence"):
            rel = f"references/{topic}.md"
            assert f"]({rel})" in guide.read_text()
            assert (guide.parent / rel).read_bytes() == (ROOT / "skills/plain-science" / rel).read_bytes()
    assert list(built.rglob("SKILL.md")) == [built / "SKILL.md"]


def test_plugin_version_is_082(built):
    assert _expected_plugin_version() == "0.8.2"
    payload = json.loads((built / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    assert payload["plugin_version"] == "0.8.2"
    copied = json.loads((built / "plugin.json").read_text(encoding="utf-8"))
    assert copied["version"] == "0.8.2"


def test_marketplace_version_matches_plugin_manifest():
    root = Path(__file__).resolve().parents[1] / ".claude-plugin"
    plugin = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((root / "marketplace.json").read_text(encoding="utf-8"))
    versions = {entry.get("version") for entry in market.get("plugins", [])}
    assert versions == {plugin["version"]}


def test_generated_evaluator_is_stdlib_cli(built):
    script = built / EVALUATOR_REL
    assert script.read_bytes() == (ROOT / EVALUATOR_REL).read_bytes()
    help_proc = subprocess.run(
        [PY, str(script), "--help"], capture_output=True, text=True, check=False
    )
    assert help_proc.returncode == 0, help_proc.stderr
    assert "--reference" in help_proc.stdout
    assert "--runs" in help_proc.stdout
    assert "--output" in help_proc.stdout
    text = script.read_text(encoding="utf-8")
    assert "import argparse" in text
    assert "skills.researchfellow" not in text


@pytest.mark.parametrize(
    "rel",
    [FIRTH_MANIFEST_NAME, MI_MANIFEST_NAME, "scripts/evaluate_search.py"],
)
def test_missing_runtime_root_file_refuses_build(tmp_path, rel):
    """Miniature builder check: copy actual sources, then drop one required file."""
    archive = _copy_source_archive(tmp_path / "archive")
    (archive / rel).unlink()
    result = _run_copied_builder(archive, "--output", str(tmp_path / "out"))
    assert result.returncode == 2
    assert "runtime source missing" in result.stderr


@pytest.mark.parametrize(
    "rel",
    [FIRTH_MANIFEST_NAME, MI_MANIFEST_NAME, "scripts/evaluate_search.py"],
)
def test_optional_runtime_edit_changes_digest_and_fails_check(tmp_path, rel):
    """Miniature builder check: mutate one actual copied runtime file."""
    archive = _copy_source_archive(tmp_path / "archive")
    dest = tmp_path / "dest"
    first = _run_copied_builder(archive, "--output", str(dest))
    assert first.returncode == 0, first.stderr
    before = json.loads((dest / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    path = archive / rel
    path.write_bytes(path.read_bytes() + b"\n# mutated\n")
    drifted = _run_copied_builder(archive, "--check", "--output", str(dest))
    assert drifted.returncode != 0
    assert "drift" in drifted.stderr.lower()
    rebuilt = _run_copied_builder(archive, "--output", str(dest))
    assert rebuilt.returncode == 0, rebuilt.stderr
    after = json.loads((dest / "BUILD-PROVENANCE.json").read_text(encoding="utf-8"))
    assert after["content_digest"] != before["content_digest"]
    assert after["source_hashes"][rel] != before["source_hashes"][rel]
    assert after["source_hashes"][rel] == bcs.sha256_file(path)
