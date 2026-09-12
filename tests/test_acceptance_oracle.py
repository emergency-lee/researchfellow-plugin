"""Independent checks for the test-only numerical oracle.

Closed-form 2-arm risks / Poisson HC0, an adjusted main-effect specimen,
and bootstrap-index determinism. These tests do not claim scientific CI
validity. They do not import ResearchFellow fitting modules.
"""

from __future__ import annotations

import ast
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ORACLE = Path(__file__).resolve().parent / "acceptance_oracle.py"
Z_NORM = 1.959963984540054
FORBIDDEN_IMPORTS = {
    "statsmodels",
    "scipy",
    "pandas",
    "sklearn",
    "analysis_contract",
    "analysis_runner",
    "r_backend",
    "rf_binary_analysis",
    "synth_builder",
    "rf_paths",
}


def _write_csv(path: Path, rows: list[dict[str, object]], fields: list[str]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields + ["is_synthetic"])
        writer.writeheader()
        for row in rows:
            out = {key: row[key] for key in fields}
            out["is_synthetic"] = row.get("is_synthetic", 1)
            writer.writerow(out)
    return path


def _expand(exposed: int, events: int, n: int, **covariates: object) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for i in range(n):
        row: dict[str, object] = {
            "exposed": exposed,
            "event": 1 if i < events else 0,
        }
        row.update(covariates)
        rows.append(row)
    return rows


def _run_oracle(*cli: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ORACLE), *cli],
        capture_output=True,
        text=True,
        check=False,
    )


def _payload(*cli: str) -> dict:
    proc = _run_oracle(*cli)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert proc.stdout, "oracle produced empty stdout"
    return json.loads(proc.stdout)


def _two_arm_poisson_hc0(n0: int, e0: int, n1: int, e1: int) -> tuple[float, float, float, float]:
    r0 = e0 / n0
    r1 = e1 / n1
    rr = r1 / r0
    log_rr = math.log(rr)
    var = (1.0 - r0) / (n0 * r0) + (1.0 - r1) / (n1 * r1)
    se = math.sqrt(var)
    lo = math.exp(log_rr - Z_NORM * se)
    hi = math.exp(log_rr + Z_NORM * se)
    return rr, lo, hi, se


def test_oracle_source_does_not_import_subject_or_fitting_stack():
    source = ORACLE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(FORBIDDEN_IMPORTS)
    assert imported <= {
        "__future__",
        "argparse",
        "csv",
        "json",
        "math",
        "subprocess",
        "sys",
        "typing",
        "numpy",
    }
    assert "glm(" not in source


def test_two_arm_logistic_gcomp_matches_binomial_risks(tmp_path: Path):
    n0, e0, n1, e1 = 120, 12, 80, 24
    rows = _expand(0, e0, n0) + _expand(1, e1, n1)
    path = _write_csv(tmp_path / "two_arm.csv", rows, ["exposed", "event"])
    out = _payload(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--method",
        "logistic_gcomp",
        "--bootstrap-reps",
        "5",
        "--seed",
        "11",
    )
    r0 = e0 / n0
    r1 = e1 / n1
    assert out["method"] == "logistic_gcomp"
    assert out["n"] == n0 + n1
    assert out["events"] == e0 + e1
    assert out["n_exposed"] == n1
    assert out["n_unexposed"] == n0
    assert out["risk0"] == pytest.approx(r0, rel=1e-12, abs=1e-12)
    assert out["risk1"] == pytest.approx(r1, rel=1e-12, abs=1e-12)
    assert out["rr"] == pytest.approx(r1 / r0, rel=1e-12, abs=1e-12)
    assert out["converged"] is True
    assert out["score_residual"] < 1e-9
    assert out["bootstrap_failures"] == 0


def test_two_arm_poisson_rr_and_hc0_from_binomial_risks(tmp_path: Path):
    n0, e0, n1, e1 = 120, 12, 80, 24
    rows = _expand(0, e0, n0) + _expand(1, e1, n1)
    path = _write_csv(tmp_path / "poisson_two_arm.csv", rows, ["exposed", "event"])
    out = _payload(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--method",
        "poisson_hc0",
    )
    rr, lo, hi, se = _two_arm_poisson_hc0(n0, e0, n1, e1)
    assert out["method"] == "poisson_hc0"
    assert out["n"] == n0 + n1
    assert out["events"] == e0 + e1
    assert out["n_exposed"] == n1
    assert out["n_unexposed"] == n0
    assert out["rr"] == pytest.approx(rr, rel=1e-12, abs=1e-12)
    assert out["se_log_rr"] == pytest.approx(se, rel=1e-12, abs=1e-12)
    assert out["ci_lower"] == pytest.approx(lo, rel=1e-12, abs=1e-12)
    assert out["ci_upper"] == pytest.approx(hi, rel=1e-12, abs=1e-12)
    assert out["converged"] is True
    assert out["score_residual"] < 1e-9


def test_adjusted_main_effect_poisson_multiplicative_rr(tmp_path: Path):
    rows = (
        _expand(0, 8, 40, age=0)
        + _expand(1, 16, 40, age=0)
        + _expand(0, 12, 40, age=1)
        + _expand(1, 24, 40, age=1)
    )
    path = _write_csv(tmp_path / "adj_poisson.csv", rows, ["exposed", "event", "age"])
    out = _payload(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--covariate",
        "age",
        "--method",
        "poisson_hc0",
    )
    assert out["n"] == 160
    assert out["rr"] == pytest.approx(2.0, rel=1e-10, abs=1e-12)
    assert out["converged"] is True
    assert out["score_residual"] < 1e-9
    assert out["ci_lower"] < 2.0 < out["ci_upper"]


def test_adjusted_main_effect_logistic_gcomp_null_covariate(tmp_path: Path):
    rows = (
        _expand(0, 6, 30, age=0)
        + _expand(0, 6, 30, age=1)
        + _expand(1, 12, 30, age=0)
        + _expand(1, 12, 30, age=1)
    )
    path = _write_csv(tmp_path / "adj_logit.csv", rows, ["exposed", "event", "age"])
    out = _payload(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--covariate",
        "age",
        "--method",
        "logistic_gcomp",
        "--bootstrap-reps",
        "6",
        "--seed",
        "4",
    )
    assert out["risk0"] == pytest.approx(0.2, rel=1e-10, abs=1e-12)
    assert out["risk1"] == pytest.approx(0.4, rel=1e-10, abs=1e-12)
    assert out["rr"] == pytest.approx(2.0, rel=1e-10, abs=1e-12)
    assert out["n"] == 120
    assert out["n_exposed"] == 60
    assert out["n_unexposed"] == 60
    assert out["events"] == 36
    assert out["converged"] is True
    assert out["score_residual"] < 1e-9


def test_newton_accepts_near_root_full_step_on_compact_resample(tmp_path: Path):
    """Cell counts of specimen bootstrap replicate 32 (0-based).

    That resample stalled when a unit Newton step was rejected because the
    loglik dipped by ~1e-14. Do not bake in an expected RR/CI.
    """
    cells = (
        (0, 0, 0, 163),
        (0, 0, 1, 11),
        (0, 1, 0, 38),
        (1, 0, 0, 56),
        (1, 0, 1, 5),
        (1, 1, 0, 37),
        (1, 1, 1, 10),
    )
    rows: list[dict[str, object]] = []
    for age, exposed, event, count in cells:
        for _ in range(count):
            rows.append({"exposed": exposed, "event": event, "age": age})
    path = _write_csv(tmp_path / "near_root.csv", rows, ["exposed", "event", "age"])
    out = _payload(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--covariate",
        "age",
        "--method",
        "logistic_gcomp",
        "--bootstrap-reps",
        "5",
        "--seed",
        "11",
    )
    assert out["n"] == 320
    assert out["converged"] is True
    assert out["score_residual"] < 1e-9
    assert out["bootstrap_failures"] == 0
    assert out["ci_lower"] is not None and out["ci_upper"] is not None
    assert math.isfinite(out["rr"])
    assert math.isfinite(out["ci_lower"]) and math.isfinite(out["ci_upper"])
    assert math.isfinite(out["risk0"]) and out["risk0"] > 0.0
    assert math.isfinite(out["risk1"])


def test_logistic_gcomp_bootstrap_determinism_small_reps(tmp_path: Path):
    rows = _expand(0, 12, 120) + _expand(1, 24, 80)
    path = _write_csv(tmp_path / "boot.csv", rows, ["exposed", "event"])
    args = (
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--method",
        "logistic_gcomp",
        "--bootstrap-reps",
        "8",
        "--seed",
        "20260911",
    )
    first = _payload(*args)
    second = _payload(*args)
    assert first["bootstrap_failures"] == 0
    assert first["ci_lower"] == second["ci_lower"]
    assert first["ci_upper"] == second["ci_upper"]
    assert first["risk1"] == second["risk1"]
    assert first["risk0"] == second["risk0"]
    assert first["rr"] == second["rr"]
    assert first["rng_kind"] == second["rng_kind"]
    assert first["seed"] == 20260911
    assert first["bootstrap_reps"] == 8
    assert "Mersenne-Twister" in first["rng_kind"]


def test_non_estimable_bootstrap_replicate_is_counted_not_discarded(tmp_path: Path):
    rows = _expand(1, 1, 1) + _expand(0, 2, 4)
    path = _write_csv(tmp_path / "fragile.csv", rows, ["exposed", "event"])
    out = _payload(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--method",
        "logistic_gcomp",
        "--bootstrap-reps",
        "30",
        "--seed",
        "3",
    )
    assert out["bootstrap_reps"] == 30
    assert out["bootstrap_failures"] >= 1
    assert out["n"] == 5
    assert out["ci_lower"] is None
    assert out["ci_upper"] is None


def test_requires_is_synthetic_all_ones(tmp_path: Path):
    rows = _expand(0, 5, 20) + _expand(1, 8, 20)
    rows[0]["is_synthetic"] = 0
    path = _write_csv(tmp_path / "not_synth.csv", rows, ["exposed", "event"])
    proc = _run_oracle(
        "--data",
        str(path),
        "--exposure",
        "exposed",
        "--outcome",
        "event",
        "--method",
        "poisson_hc0",
    )
    assert proc.returncode != 0
    err = json.loads(proc.stdout)
    assert err["error"] == "not_synthetic"
