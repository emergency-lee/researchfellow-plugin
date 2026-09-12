"""setup_runtime.py — user-local venv installer, no global mutation."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import setup_runtime

SCRIPT = "setup_runtime.py"

SUPPORTED_CANDIDATES = (
    "/opt/homebrew/bin/python3.12",
    "/opt/homebrew/bin/python3.13",
    "/opt/homebrew/bin/python3.11",
)


def _pyinfo(
    major=3,
    minor=12,
    micro=9,
    executable="/x/python3.12",
    prefix="/x/base",
    base_prefix="/x/base",
):
    return {
        "major": major,
        "minor": minor,
        "micro": micro,
        "executable": executable,
        "prefix": prefix,
        "base_prefix": base_prefix,
    }


def _supported_python() -> str:
    if sys.version_info.major == 3 and 10 <= sys.version_info.minor <= 13:
        return sys.executable
    for candidate in SUPPORTED_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    pytest.skip("no Python 3.10–3.13 interpreter for venv smoke")


def _fake_venv(path: Path) -> Path:
    bin_dir = path / "bin"
    bin_dir.mkdir(parents=True)
    (path / "pyvenv.cfg").write_text("home = /x\ninclude-system-site-packages = false\n")
    python = bin_dir / "python"
    python.write_text("", encoding="utf-8")
    python.chmod(python.stat().st_mode | stat.S_IEXEC)
    return python


def _patch_supported(monkeypatch, executable="/x/python3.12"):
    monkeypatch.setattr(
        setup_runtime, "resolve_interpreter", lambda value: Path(executable)
    )

    def fake_probe(exe: Path):
        exe_path = Path(exe)
        if exe_path.parent.name == "bin":
            prefix = str(exe_path.parent.parent)
            return _pyinfo(
                executable=str(exe),
                prefix=prefix,
                base_prefix="/x/base-python",
            )
        return _pyinfo(executable=str(exe))

    monkeypatch.setattr(setup_runtime, "probe_python", fake_probe)


def _pip_ok(argv):
    return subprocess.CompletedProcess(list(argv), 0, stdout="ok", stderr="")


def _r_ok_verify(argv):
    expr = argv[argv.index("-e") + 1] if "-e" in argv else ""
    if "install.packages" in expr:
        return subprocess.CompletedProcess(list(argv), 0, stdout="", stderr="")
    return subprocess.CompletedProcess(
        list(argv), 0, stdout="jsonlite\tOK\t1.8.9\n", stderr=""
    )


def test_refuse_existing_non_venv_does_not_delete(tmp_path, monkeypatch, capsys):
    target = tmp_path / "occupied"
    target.mkdir()
    marker = target / "keep-me.txt"
    marker.write_text("preserve", encoding="utf-8")
    nested = target / "nested"
    nested.mkdir()
    (nested / "data.csv").write_text("id\n1\n", encoding="utf-8")
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    _patch_supported(monkeypatch)

    def boom(*args, **kwargs):
        raise AssertionError("must not create venv or pip-install over a non-venv")

    monkeypatch.setattr(setup_runtime, "create_venv", boom)
    monkeypatch.setattr(setup_runtime, "install_python_requirements", boom)
    monkeypatch.setattr(setup_runtime, "run_argv", boom)

    code = setup_runtime.main(
        [
            "--python",
            "python3.12",
            "--target",
            str(target),
            "--requirements",
            str(req),
        ]
    )
    assert code != 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"] == "non_venv_target"
    assert marker.read_text(encoding="utf-8") == "preserve"
    assert (nested / "data.csv").read_text(encoding="utf-8") == "id\n1\n"
    assert not (target / "pyvenv.cfg").exists()
    assert list(target.iterdir())  # nothing deleted


def test_refuse_existing_file_target(tmp_path, monkeypatch, capsys):
    target = tmp_path / "a-file"
    target.write_text("hello", encoding="utf-8")
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    _patch_supported(monkeypatch)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code != 0
    assert target.read_text(encoding="utf-8") == "hello"
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"] == "non_venv_target"


def test_failed_package_install_nonzero_leaves_venv(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    vpy = _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    _patch_supported(monkeypatch)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if "-m" in argv and "pip" in argv:
            return subprocess.CompletedProcess(
                list(argv),
                1,
                stdout="",
                stderr="https://user:s3cret@pypi.example/simple boom",
            )
        raise AssertionError(f"unexpected argv: {argv}")

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code != 0
    raw = capsys.readouterr().out
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["error"] == "package_install_failed"
    assert "s3cret" not in raw
    assert "boom" not in raw
    assert "pypi.example" not in raw
    assert (target / "pyvenv.cfg").is_file()
    assert vpy.exists()
    assert any(a[0] == str(vpy) and "-m" in a and "pip" in a for a in calls)
    assert all(Path(a[0]).name != "pip" for a in calls)
    assert all("venv" not in a for a in calls)


def test_reuse_existing_venv_skips_create(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    vpy = _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    _patch_supported(monkeypatch)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if "-m" in argv and "venv" in argv:
            raise AssertionError("must not recreate an existing venv")
        if "-m" in argv and "pip" in argv:
            return _pip_ok(argv)
        raise AssertionError(argv)

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code == 0, capsys.readouterr()
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["reused"] is True
    assert payload["created"] is False
    assert payload["python"]["venv_python"] == str(vpy)
    assert payload["guidance"]["python"] == str(vpy)
    notes = " ".join(payload["guidance"]["notes"]).lower()
    assert "scientific" in notes


def test_reuse_rejects_venv_python_314_before_pip(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    vpy = _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    monkeypatch.setattr(
        setup_runtime, "resolve_interpreter", lambda value: Path("/x/python3.12")
    )

    def fake_probe(exe: Path):
        if Path(exe) == vpy:
            return _pyinfo(
                3,
                14,
                7,
                str(exe),
                prefix=str(target),
                base_prefix="/x/base",
            )
        return _pyinfo(executable=str(exe))

    monkeypatch.setattr(setup_runtime, "probe_python", fake_probe)

    def boom(*args, **kwargs):
        raise AssertionError("must not pip into an unsupported venv python")

    monkeypatch.setattr(setup_runtime, "run_argv", boom)
    monkeypatch.setattr(setup_runtime, "install_python_requirements", boom)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code != 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"] == "unsupported_interpreter"
    assert (target / "pyvenv.cfg").is_file()


def test_reuse_rejects_forged_prefix_before_pip(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    vpy = _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    monkeypatch.setattr(
        setup_runtime, "resolve_interpreter", lambda value: Path("/x/python3.12")
    )

    def fake_probe(exe: Path):
        if Path(exe) == vpy:
            return _pyinfo(
                executable=str(exe),
                prefix="/opt/homebrew/opt/python@3.12",
                base_prefix="/opt/homebrew/opt/python@3.12",
            )
        return _pyinfo(executable=str(exe))

    monkeypatch.setattr(setup_runtime, "probe_python", fake_probe)

    def boom(*args, **kwargs):
        raise AssertionError("must not pip when sys.prefix is not the venv")

    monkeypatch.setattr(setup_runtime, "install_python_requirements", boom)
    monkeypatch.setattr(setup_runtime, "run_argv", boom)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code != 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"] == "venv_prefix_mismatch"


def test_unsupported_python_314_does_not_create_target(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    monkeypatch.setattr(
        setup_runtime, "resolve_interpreter", lambda value: Path("/opt/homebrew/bin/python3.14")
    )
    monkeypatch.setattr(
        setup_runtime,
        "probe_python",
        lambda exe: _pyinfo(3, 14, 7, str(exe)),
    )

    def boom(*args, **kwargs):
        raise AssertionError("must not mutate on unsupported interpreter")

    monkeypatch.setattr(setup_runtime, "run_argv", boom)
    code = setup_runtime.main(
        ["--python", "python3.14", "--target", str(target), "--requirements", str(req)]
    )
    assert code != 0
    assert not target.exists()
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"] == "unsupported_interpreter"


def test_does_not_touch_config_or_queue(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    rf = home / ".researchfellow"
    rf.mkdir(parents=True)
    cfg = rf / "config.json"
    queue = rf / "queue.jsonl"
    cfg.write_text('{"token":"keep"}', encoding="utf-8")
    queue.write_text("{}\n", encoding="utf-8")
    target = rf / "venv"
    vpy = _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    _patch_supported(monkeypatch)

    def fake_run(argv, **kwargs):
        assert "config.json" not in argv
        assert "queue.jsonl" not in argv
        if "-m" in argv and "pip" in argv:
            assert argv[0] == str(vpy)
            return _pip_ok(argv)
        raise AssertionError(argv)

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code == 0
    assert cfg.read_text(encoding="utf-8") == '{"token":"keep"}'
    assert queue.read_text(encoding="utf-8") == "{}\n"
    payload = json.loads(capsys.readouterr().out)
    assert "config.json" in payload["untouched"]


def test_r_library_not_used_unless_invoked(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    _patch_supported(monkeypatch)
    called = {"r": False}

    def fake_run(argv, **kwargs):
        if "-m" in argv and "pip" in argv:
            return _pip_ok(argv)
        raise AssertionError(argv)

    def r_boom(*args, **kwargs):
        called["r"] = True
        raise AssertionError("R installer must not run without --r-library")

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    monkeypatch.setattr(setup_runtime, "install_r_packages", r_boom)
    code = setup_runtime.main(
        ["--python", "python3.12", "--target", str(target), "--requirements", str(req)]
    )
    assert code == 0
    assert called["r"] is False
    payload = json.loads(capsys.readouterr().out)
    assert payload["r"] is None


def test_r_install_argv_has_no_double_dash_separator(tmp_path, monkeypatch):
    recorded = []

    def fake_run(argv, **kwargs):
        recorded.append(list(argv))
        return _r_ok_verify(argv)

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    monkeypatch.setattr(setup_runtime, "_find_rscript", lambda: "/opt/homebrew/bin/Rscript")
    lib = tmp_path / "r-library"
    versions = setup_runtime.install_r_packages(lib, ["jsonlite"])
    assert versions == {"jsonlite": "1.8.9"}
    assert recorded, "Rscript was not invoked"
    assert len(recorded) >= 2
    for argv in recorded:
        assert argv[0] == "/opt/homebrew/bin/Rscript"
        assert "--vanilla" in argv
        assert "--" not in argv
        dash_e = argv.index("-e")
        trailing = argv[dash_e + 2 :]
        assert trailing[0] == str(lib.resolve())
        assert trailing[1:] == ["jsonlite"]
        assert ".Rprofile" not in argv
        assert ".Renviron" not in argv
    assert any("install.packages" in a[a.index("-e") + 1] for a in recorded)
    assert any("requireNamespace" in a[a.index("-e") + 1] for a in recorded)


def test_live_r_argv_library_is_first_commandarg(tmp_path):
    rscript = setup_runtime._find_rscript()
    if rscript is None:
        pytest.skip("Rscript not available")
    lib = tmp_path / "researchfellow-library"
    argv = setup_runtime.build_rscript_argv(
        rscript,
        setup_runtime.R_ARGV_PROBE_EXPR,
        lib,
        ["jsonlite"],
    )
    joined = " ".join(argv)
    assert "install.packages" not in joined
    assert "--" not in argv
    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=10,
        stdin=subprocess.DEVNULL,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert lines == [str(lib.resolve()), "jsonlite"]
    assert not any(p.name == "jsonlite" for p in tmp_path.rglob("*") if p.is_dir())
    assert not lib.exists() or not any(lib.iterdir())


def test_refuse_system_r_library(tmp_path):
    with pytest.raises(setup_runtime.SetupError) as exc:
        setup_runtime.install_r_packages(
            Path("/opt/homebrew/lib/R/4.6/site-library"),
            ["jsonlite"],
        )
    assert exc.value.category == "system_r_library"


def test_refuse_r_library_file(tmp_path):
    lib = tmp_path / "not-a-dir"
    lib.write_text("nope", encoding="utf-8")
    with pytest.raises(setup_runtime.SetupError) as exc:
        setup_runtime.install_r_packages(lib, ["jsonlite"])
    assert exc.value.category == "r_library_is_file"
    assert lib.read_text(encoding="utf-8") == "nope"


def test_failed_r_install_nonzero(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    rlib = tmp_path / "r-library"
    _patch_supported(monkeypatch)

    def fake_run(argv, **kwargs):
        if "-m" in argv and "pip" in argv:
            return _pip_ok(argv)
        if "Rscript" in argv[0] or argv[0].endswith("Rscript"):
            return subprocess.CompletedProcess(
                list(argv), 1, stdout="", stderr="https://user:rsecret@cran.example fail"
            )
        raise AssertionError(argv)

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    monkeypatch.setattr(setup_runtime, "_find_rscript", lambda: "/opt/homebrew/bin/Rscript")
    code = setup_runtime.main(
        [
            "--python",
            "python3.12",
            "--target",
            str(target),
            "--requirements",
            str(req),
            "--r-library",
            str(rlib),
        ]
    )
    assert code != 0
    raw = capsys.readouterr().out
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["error"] == "r_install_failed"
    assert "rsecret" not in raw
    assert "cran.example" not in raw
    assert (target / "pyvenv.cfg").is_file()


def test_r_install_exit0_missing_namespace_is_nonzero(tmp_path, monkeypatch, capsys):
    target = tmp_path / "venv"
    _fake_venv(target)
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    rlib = tmp_path / "r-library"
    _patch_supported(monkeypatch)

    def fake_run(argv, **kwargs):
        if "-m" in argv and "pip" in argv:
            return _pip_ok(argv)
        expr = argv[argv.index("-e") + 1] if "-e" in argv else ""
        if "install.packages" in expr:
            return subprocess.CompletedProcess(list(argv), 0, stdout="warning", stderr="")
        if "requireNamespace" in expr:
            return subprocess.CompletedProcess(
                list(argv), 0, stdout="jsonlite\tMISSING\t\n", stderr=""
            )
        raise AssertionError(argv)

    monkeypatch.setattr(setup_runtime, "run_argv", fake_run)
    monkeypatch.setattr(setup_runtime, "_find_rscript", lambda: "/opt/homebrew/bin/Rscript")
    code = setup_runtime.main(
        [
            "--python",
            "python3.12",
            "--target",
            str(target),
            "--requirements",
            str(req),
            "--r-library",
            str(rlib),
        ]
    )
    assert code != 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"] == "r_package_missing"


def test_parse_r_packages_includes_jsonlite_without_requirements_file(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_runtime, "REQUIREMENTS_R_TXT", tmp_path / "missing-requirements-r.txt")
    names = setup_runtime.parse_r_packages(tmp_path / "missing-requirements-r.txt")
    assert names[0] == "jsonlite"
    assert names.count("jsonlite") == 1


def test_smoke_creates_minimal_venv_without_network(tmp_path, monkeypatch, capsys):
    python = _supported_python()
    target = tmp_path / "rf-venv"
    req = tmp_path / "requirements.txt"
    req.write_text("# unit-test stub; pip is mocked\n", encoding="utf-8")
    real_run = setup_runtime.run_argv
    calls = []

    def wrapped(argv, **kwargs):
        calls.append(list(argv))
        if "-m" in argv and "pip" in argv:
            return subprocess.CompletedProcess(list(argv), 0, stdout="mocked", stderr="")
        return real_run(argv, **kwargs)

    monkeypatch.setattr(setup_runtime, "run_argv", wrapped)
    code = setup_runtime.main(
        ["--python", python, "--target", str(target), "--requirements", str(req)]
    )
    assert code == 0, capsys.readouterr()
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["created"] is True
    assert (target / "pyvenv.cfg").is_file()
    assert Path(payload["python"]["prefix"]).resolve() == target.resolve()
    assert any("-m" in a and "venv" in a for a in calls)
    pip_calls = [a for a in calls if "-m" in a and "pip" in a]
    assert pip_calls
    assert pip_calls[0][0].startswith(str(target))
    assert "--clear" not in calls[0]
    assert not any(a[0] == "pip" for a in calls)


def test_run_argv_rejects_shell_string():
    with pytest.raises(setup_runtime.SetupError):
        setup_runtime.run_argv("rm -rf /", timeout=1)


def test_legacy_requirements_and_sibling_scripts():
    script = Path(setup_runtime.__file__).resolve()
    assert setup_runtime.resolve_package_root(script) == script.parents[3]
    assert setup_runtime.REQUIREMENTS_TXT == script.parents[3] / "requirements.txt"
    assert setup_runtime.REQUIREMENTS_TXT.is_file()
    assert setup_runtime.REQUIREMENTS_R_TXT == script.parents[3] / "requirements-r.txt"
    guidance = setup_runtime._guidance(
        venv_python=Path("/x/venv/bin/python"), r_library=None
    )
    assert str(script.parent / "env_check.py") in guidance["env_check"]
    assert str(script.parent / "analysis_runner.py") in guidance["analysis_example"]


def test_native_requirements_resolve_to_skill_root(tmp_path):
    skill = tmp_path / "researchfellow"
    scripts = skill / "scripts"
    scripts.mkdir(parents=True)
    (skill / "BUILD-PROVENANCE.json").write_text("{}", encoding="utf-8")
    script = scripts / "setup_runtime.py"
    script.write_text("", encoding="utf-8")
    assert setup_runtime.resolve_package_root(script) == skill.resolve()
    assert (setup_runtime.resolve_package_root(script) / "requirements.txt") == (
        skill.resolve() / "requirements.txt"
    )


def test_parser_default_requirements_is_resolved_file():
    parser = setup_runtime.build_parser()
    default = parser.get_default("requirements")
    assert default == str(setup_runtime.REQUIREMENTS_TXT)
    assert Path(default).is_file()


def test_cli_refuse_non_venv_via_subprocess(tmp_path, run_script):
    python = _supported_python()
    target = tmp_path / "not-venv"
    target.mkdir()
    marker = target / "stay.txt"
    marker.write_text("stay", encoding="utf-8")
    req = tmp_path / "requirements.txt"
    req.write_text("pandas>=2.0,<3.0\n", encoding="utf-8")
    proc = run_script(
        SCRIPT,
        "--python",
        python,
        "--target",
        str(target),
        "--requirements",
        str(req),
    )
    assert proc.returncode != 0
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    assert payload["error"] == "non_venv_target"
    assert marker.read_text(encoding="utf-8") == "stay"
    assert not (target / "pyvenv.cfg").exists()
