"""A real-mode CLI → state judge → D binding, plus R when the engine is present."""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import claim_map as cm
import state_tool

from conftest import requires_stats_stack

RUNNER, STATE, CLAIM = "analysis_runner.py", "state_tool.py", "claim_map.py"
CRUDE_OR = (18 / 82) ** 2
ADJ_OR, ADJ_CI = 1.0, (0.21440401180868607, 4.664091830950932)
EVIDENCE = "claimmap_unmapped_evidence.json"


def _await(name: str, seconds: float = 60.0):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return importlib.import_module(name)
        except ImportError:
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.5)


def _need(name: str):
    mod = _await(name)
    if mod is None:
        pytest.fail(f"pending import: {name}")
    return mod


def _r_ready() -> bool:
    rscript = shutil.which("Rscript")
    if not rscript:
        return False
    env = os.environ.copy()
    env.setdefault("R_LIBS_USER", str(Path.home() / ".researchfellow" / "r-library"))
    proc = subprocess.run(
        [rscript, "--vanilla", "-e", "suppressPackageStartupMessages(library(jsonlite))"],
        capture_output=True, text=True, env=env, timeout=30,
    )
    return proc.returncode == 0


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_cohort(path: Path) -> Path:
    specs = [(1, 0, 90, 9), (1, 1, 10, 9), (0, 0, 10, 1), (0, 1, 90, 81)]
    lines = ["exposed,event,age"]
    for exposed, age, n, events in specs:
        lines.extend(f"{exposed},{int(i < events)},{age}" for i in range(n))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _plan(**extra) -> dict:
    spec = {
        "primary_method": "logistic",
        "confounding_strategy": extra.pop("confounding_strategy", "multivariable"),
        "covariates": extra.pop("covariates", ["age"]),
        "missing_data": "error",
        "estimand": extra.pop(
            "estimand",
            {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
        ),
    }
    spec.update(extra)
    return spec


def _gcomp(measure: str) -> dict:
    return _plan(
        engine="r", confounding_strategy="gcomp", test_mode=True,
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": measure, "target": "ATE"},
        uncertainty={"method": "bootstrap", "reps": 40, "seed": 20260911, "test_mode": True},
    )


def _approved(tmp_path, fixtures_dir, *, gate_qc="approved"):
    src = json.loads((fixtures_dir / "state" / "v2_gates_approved" / "state.json").read_text())
    src["gates"]["gate.qc"]["status"] = gate_qc
    src["artifacts"]["analysis_plan"] = {"validity": "valid", "path": "analysis-plan.json"}
    src["artifacts"]["real_results"] = {
        "validity": "valid", "path": "analysis/real/results.json",
    }
    (tmp_path / "state.json").write_text(json.dumps(src), encoding="utf-8")
    (tmp_path / "qc-report.json").write_text(json.dumps({"has_critical": False}))
    csv_path = _write_cohort(tmp_path / "data.csv")
    plan_path = tmp_path / "analysis-plan.json"
    plan_path.write_text(json.dumps(_plan(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return csv_path, plan_path


def _results_file(proj: Path) -> Path:
    v3 = proj / "10_analysis" / "real_results" / "results.json"
    return v3 if v3.exists() else proj / "analysis" / "real" / "results.json"


def _run_real(run_script, proj: Path, csv_path: Path, plan_path: Path, mode="real"):
    return run_script(
        RUNNER, "--mode", mode, "--project-dir", str(proj),
        "--data-path", str(csv_path), "--plan-path", str(plan_path),
    )


def _fmt(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def _d_files(tmp_path, fixtures_dir, payload, plan_sha, run_id, rendered, *, tag="ok", causal=False, bound=True):
    est, lo, hi = rendered
    clause = " and therefore treatment reduces mortality" if causal else ""
    anchor = "table:2 #primary-or" if bound else "table:2"
    ms = tmp_path / f"{tag}.md"
    ms.write_text(
        f"The age-adjusted odds ratio was {est} (95% CI {lo}-{hi}){clause}.\n"
        f"<!-- claim: {anchor} -->\n\n**Table 2.** Primary contrast.\n",
        encoding="utf-8",
    )
    bindings = {
        "schema_version": "1",
        "bindings": [{
            "claim_id": "primary-or",
            "kind": "numerical_render",
            "run_id": run_id,
            "plan_sha256": plan_sha,
            "cells": [
                {"name": "primary_estimate", "rendered": est, "unit": "OR"},
                {"name": "primary_ci_lower", "rendered": lo, "unit": "OR"},
                {"name": "primary_ci_upper", "rendered": hi, "unit": "OR"},
            ],
        }],
    }
    bpath = tmp_path / f"{tag}-bindings.json"
    bpath.write_text(json.dumps(bindings), encoding="utf-8")
    rpath = tmp_path / f"{tag}-results.json"
    rpath.write_text(json.dumps(payload), encoding="utf-8")
    return ms, bpath, rpath, fixtures_dir / EVIDENCE


@requires_stats_stack
def test_real_cli_complete_contract_then_d_binding(run_script, tmp_path, fixtures_dir):
    _need("analysis_contract")
    csv_path, plan_path = _approved(tmp_path, fixtures_dir)
    assert "is_synthetic" not in csv_path.read_text()
    proc = _run_real(run_script, tmp_path, csv_path, plan_path)
    assert proc.returncode == 0, proc.stderr
    out = _results_file(tmp_path)
    payload = json.loads(out.read_text(encoding="utf-8"))
    cells = payload["result_cells"]
    file_hash = _sha256(plan_path)
    canonical = cm.compute_plan_canonical_sha256(json.loads(plan_path.read_text(encoding="utf-8")))
    assert payload["source"] == "real"
    assert payload["execution_status"] == "complete"
    assert payload["provenance"]["plan_sha256"] == file_hash == cm.sha256_file(str(plan_path))
    assert file_hash != canonical
    assert cells["n_total"]["value"] == 200
    assert cells["primary_estimate"]["value"] == pytest.approx(ADJ_OR, abs=1e-10)
    assert cells["primary_ci_lower"]["value"] == pytest.approx(ADJ_CI[0], rel=1e-9, abs=1e-12)
    assert cells["primary_ci_upper"]["value"] == pytest.approx(ADJ_CI[1], rel=1e-9, abs=1e-12)
    assert payload["model_summary"]["odds_ratio"] == pytest.approx(CRUDE_OR, rel=1e-12)
    assert math.sqrt(1 / 1.62) == pytest.approx(0.7856742013183862, rel=1e-12)
    report = state_tool.judge_real_results_report(str(tmp_path))
    assert report["status"] == state_tool.BINDING_PLAN_BOUND, report
    assert report["plan_check"] == "checked"
    assert report["hash_algorithms"]["plan"] == "sha256_file"

    rendered = (
        _fmt(cells["primary_estimate"]["value"]),
        _fmt(cells["primary_ci_lower"]["value"]),
        _fmt(cells["primary_ci_upper"]["value"]),
    )
    run_id = payload["provenance"]["run_id"]
    ms, bindings, results, evidence = _d_files(
        tmp_path, fixtures_dir, payload, file_hash, run_id, rendered, tag="ok",
    )
    ok = run_script(CLAIM, "--manuscript", str(ms), "--evidence", str(evidence),
                    "--results", str(results), "--bindings", str(bindings), "--plan", str(plan_path))
    assert ok.returncode == 0, ok.stderr
    got = json.loads(ok.stdout)
    claim = got["claims"][0]
    assert got["plan_integrity"] == "integrity_consistent"
    assert claim["status"] == "numerically_consistent"
    assert claim["scientific_support"] == "not_assessed"

    tampered = json.loads(json.dumps(payload))
    tampered["result_cells"]["primary_estimate"]["value"] = 99.0
    ms_t, b_t, r_t, evidence = _d_files(
        tmp_path, fixtures_dir, tampered, file_hash, run_id, rendered, tag="cell",
    )
    bad_cell = run_script(CLAIM, "--manuscript", str(ms_t), "--evidence", str(evidence),
                          "--results", str(r_t), "--bindings", str(b_t), "--plan", str(plan_path))
    assert json.loads(bad_cell.stdout)["claims"][0]["status"] == "unverified"
    assert json.loads(bad_cell.stdout)["results_integrity"] == "mismatch"

    original_plan = plan_path.read_bytes()
    plan_path.write_bytes(original_plan + b"\n")
    bad_plan = run_script(CLAIM, "--manuscript", str(ms), "--evidence", str(evidence),
                          "--results", str(results), "--bindings", str(bindings), "--plan", str(plan_path))
    assert json.loads(bad_plan.stdout)["plan_integrity"] == "mismatch"
    assert json.loads(bad_plan.stdout)["claims"][0]["status"] == "unverified"
    plan_path.write_bytes(original_plan)

    ms_u, b_u, r_u, evidence = _d_files(
        tmp_path, fixtures_dir, payload, file_hash, run_id, rendered, tag="unbound", bound=False,
    )
    unbound = run_script(CLAIM, "--manuscript", str(ms_u), "--evidence", str(evidence),
                         "--results", str(r_u))
    uclaim = json.loads(unbound.stdout)["claims"][0]
    assert uclaim["claim_id"] is None
    assert uclaim["numerical"]["status"] == "unbound"

    ms_c, b_c, r_c, evidence = _d_files(
        tmp_path, fixtures_dir, payload, file_hash, run_id, rendered, tag="causal", causal=True,
    )
    causal = run_script(CLAIM, "--manuscript", str(ms_c), "--evidence", str(evidence),
                        "--results", str(r_c), "--bindings", str(b_c), "--plan", str(plan_path))
    cclaim = json.loads(causal.stdout)["claims"][0]
    assert cclaim["numerical"]["status"] == "ineligible"
    assert "causal" in cclaim["numerical"]["reason"]
    assert cclaim["scientific_support"] == "not_assessed"
    assert cclaim["status"] != "numerically_consistent"


@requires_stats_stack
def test_plan_data_mutation_blocks_downstream_not_rerun(run_script, tmp_path, fixtures_dir):
    _need("analysis_contract")
    csv_path, plan_path = _approved(tmp_path, fixtures_dir)
    assert _run_real(run_script, tmp_path, csv_path, plan_path).returncode == 0
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    judge = run_script(STATE, "validate", "--project-dir", str(tmp_path))
    assert judge.returncode == 0
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before

    plan_path.write_text(json.dumps(_plan(covariates=["age", "age"])), encoding="utf-8")
    binding, reason = state_tool.judge_real_results_binding(str(tmp_path))
    assert binding == state_tool.BINDING_FAILED and reason == "stale_plan_hash"
    manuscript = run_script(STATE, "can-enter", "--project-dir", str(tmp_path), "--step", "11")
    assert manuscript.returncode == 2
    rerun = run_script(STATE, "can-enter", "--project-dir", str(tmp_path), "--step", "10")
    assert rerun.returncode == 0 and json.loads(rerun.stdout)["allowed"] is True
    gates = run_script(STATE, "gate-check", "--project-dir", str(tmp_path), "--for", "real-analysis")
    assert gates.returncode == 0 and json.loads(gates.stdout)["ok"] is True

    plan_path.write_bytes(before[plan_path])
    csv_path.write_text(csv_path.read_text(encoding="utf-8").replace("1,1,1", "1,0,1", 1), encoding="utf-8")
    binding, reason = state_tool.judge_real_results_binding(str(tmp_path))
    assert binding == state_tool.BINDING_FAILED and reason == "stale_data_hash"
    cascade = run_script(STATE, "cascade", "--project-dir", str(tmp_path), "--changed", "analysis_plan")
    assert json.loads(cascade.stdout)["writes"] is False
    assert "real_results" in json.loads(cascade.stdout)["invalidate_artifacts"]


def test_missing_hard_gate_and_real_test_mode_write_no_result(run_script, tmp_path, fixtures_dir):
    _need("analysis_contract")
    csv_path, plan_path = _approved(tmp_path, fixtures_dir, gate_qc="pending")
    proc = _run_real(run_script, tmp_path, csv_path, plan_path)
    assert proc.returncode == 1
    assert "gate" in proc.stderr.lower()
    assert not _results_file(tmp_path).exists()

    csv_path, plan_path = _approved(tmp_path, fixtures_dir)
    plan_path.write_text(json.dumps(_plan(engine="r", test_mode=True), indent=2) + "\n", encoding="utf-8")
    blocked = _run_real(run_script, tmp_path, csv_path, plan_path)
    assert blocked.returncode == 1
    assert "test_mode" in blocked.stderr.lower()
    assert not _results_file(tmp_path).exists()


@requires_stats_stack
def test_r_engine_adjusted_or_and_gcomp_rehearsal(run_script, tmp_path, fixtures_dir):
    if not _r_ready():
        pytest.skip("Rscript or jsonlite unavailable")
    _need("r_backend")
    os.environ.setdefault("R_LIBS_USER", str(Path.home() / ".researchfellow" / "r-library"))
    csv_path, plan_path = _approved(tmp_path, fixtures_dir)
    plan_path.write_text(json.dumps(_plan(engine="r"), indent=2) + "\n", encoding="utf-8")
    proc = _run_real(run_script, tmp_path, csv_path, plan_path)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(_results_file(tmp_path).read_text(encoding="utf-8"))
    cells = payload["result_cells"]
    assert payload["analysis_spec"]["engine"] == "r"
    assert payload["execution_status"] == "complete"
    assert cells["n_total"]["value"] == 200
    assert cells["primary_estimate"]["value"] == pytest.approx(ADJ_OR, abs=1e-6)
    assert cells["primary_ci_lower"]["value"] == pytest.approx(ADJ_CI[0], rel=1e-3, abs=5e-4)
    assert cells["primary_ci_upper"]["value"] == pytest.approx(ADJ_CI[1], rel=1e-3, abs=5e-4)

    for measure, expected in (("RD", 0.0), ("RR", 1.0)):
        gplan = tmp_path / f"gcomp-{measure}.json"
        gplan.write_text(json.dumps(_gcomp(measure)), encoding="utf-8")
        rehearsal = _run_real(run_script, tmp_path, csv_path, gplan, mode="rehearsal")
        assert rehearsal.returncode == 0, rehearsal.stderr
        gpayload = json.loads((tmp_path / "rehearsal" / "analysis" / "results.json").read_text())
        assert gpayload["source"] == "rehearsal"
        assert gpayload["result_cells"]["primary_estimate"]["value"] == pytest.approx(expected, abs=1e-6)
