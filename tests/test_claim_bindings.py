"""claim_map.py — numerical bindings to named result_cells.

Exact binding example for analysis results (worker A / parent):

  manuscript:
    The IPTW-adjusted hazard ratio was 0.72 (95% CI 0.61-0.85).
    <!-- claim: table:2 #primary-hr -->

  bindings.json:
    claim_id=primary-hr, kind=numerical_render,
    run_id=run-test-001,
    plan_sha256=<sha256-file of the plan path>,
    cells=[
      {name: primary_estimate, rendered: "0.72", unit: "HR"},
      {name: primary_ci_lower, rendered: "0.61", unit: "HR"},
      {name: primary_ci_upper, rendered: "0.85", unit: "HR"},
    ]

  results.json result_cells: {value, unit, label} plus provenance.source=real,
  execution_status=complete, canonical results_sha256.

Table 2 appearing in the manuscript is not enough. Fake HR 99.9 / CI 0.1-0.2
must not become numerically_consistent. Causal sentences stay unverified.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

import claim_map as cm

A_CONTRACT = Path(__file__).resolve().parents[1] / "skills/researchfellow/scripts/analysis_contract.py"

SCRIPT = "claim_map.py"
EVIDENCE = "claimmap_unmapped_evidence.json"


def _run(run_script, manuscript, evidence, results=None, bindings=None, plan=None):
    args = ["--manuscript", str(manuscript), "--evidence", str(evidence)]
    if results is not None:
        args.extend(["--results", str(results)])
    if bindings is not None:
        args.extend(["--bindings", str(bindings)])
    if plan is not None:
        args.extend(["--plan", str(plan)])
    return run_script(SCRIPT, *args)


def test_missing_plan_cli_does_not_echo_path(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
        plan="/tmp/secret-plan-SHOULD-NOT-ECHO.json",
    )
    assert proc.returncode == 1
    assert "SHOULD-NOT-ECHO" not in proc.stderr
    assert "/tmp/" not in proc.stderr
    assert "plan not found" in proc.stderr


def test_bindings_require_results(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        bindings=fixtures_dir / "claim_bind_bindings.json",
    )
    assert proc.returncode == 1
    assert "--bindings requires --results" in proc.stderr


def test_numerical_render_matches_bound_cells(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
        plan=fixtures_dir / "claim_bind_plan.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["results_integrity"] == "integrity_consistent"
    assert got["plan_integrity"] == "integrity_consistent"
    assert got["bindings_applied"] is True
    assert got["hash_algorithms"]["plan_sha256"] == "sha256-file"
    assert got["hash_algorithms"]["results_sha256"] == "sha256-canonical-json"
    assert got["hash_algorithms"]["plan_check"] == "sha256-file"
    claim = got["claims"][0]
    assert claim["claim_id"] == "primary-hr"
    assert claim["status"] == "numerically_consistent"
    assert claim["numerical"]["status"] == "consistent"
    assert claim["scientific_support"] == "not_assessed"
    assert claim["anchor"] == {"kind": "table", "id": "2"}


def test_fake_hr_not_verified_even_if_table_2_appears(run_script, fixtures_dir):
    """HR 99.9 / CI 0.1-0.2 + Table 2 + bound primary-hr → not consistent."""
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_fake_hr_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
        plan=fixtures_dir / "claim_bind_plan.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    claim = got["claims"][0]
    assert "Table 2" in (fixtures_dir / "claim_bind_fake_hr_manuscript.md").read_text()
    assert claim["status"] != "numerically_consistent"
    assert claim["status"] == "unverified"
    assert claim["numerical"]["status"] == "mismatch"
    assert "99.9" in claim["text"]


def test_causal_assertion_not_verified_by_matching_numbers(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_causal_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    claim = got["claims"][0]
    assert "0.72" in claim["text"]
    assert claim["status"] == "unverified"
    assert claim["numerical"]["status"] == "ineligible"
    assert "causal" in claim["numerical"]["reason"]


def test_table_mention_without_binding_is_unverified(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_unbound_table_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    claim = got["claims"][0]
    assert claim["claim_id"] is None
    assert claim["status"] == "unverified"
    assert claim["numerical"]["status"] == "unbound"
    assert got["results_integrity"] == "integrity_consistent"


def test_tampered_results_hash_is_not_integrity_consistent(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_tampered_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["results_integrity"] == "mismatch"
    assert got["claims"][0]["status"] == "unverified"
    assert got["claims"][0]["numerical"]["status"] == "ineligible"


def test_plan_hash_mismatch_via_cli(run_script, tmp_path, fixtures_dir):
    other = tmp_path / "other_plan.json"
    other.write_text('{"primary_method": "logistic"}', encoding="utf-8")
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
        plan=other,
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["plan_integrity"] == "mismatch"
    assert got["claims"][0]["status"] == "unverified"


def test_synthetic_source_is_ineligible(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_synth_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"][0]["numerical"]["status"] == "ineligible"
    assert got["claims"][0]["numerical"]["reason"] == "source is not real"
    assert "synthetic" not in got["claims"][0]["numerical"]["reason"]
    assert got["claims"][0]["status"] == "unverified"


def test_incomplete_execution_status_is_ineligible(tmp_path, fixtures_dir):
    raw = json.loads((fixtures_dir / "claim_bind_results.json").read_text(encoding="utf-8"))
    raw["execution_status"] = "partial"
    raw["results_sha256"] = cm.compute_results_sha256(raw)
    path = tmp_path / "partial.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    evidence = json.loads((fixtures_dir / EVIDENCE).read_text(encoding="utf-8"))
    bindings = json.loads((fixtures_dir / "claim_bind_bindings.json").read_text(encoding="utf-8"))
    ms = (fixtures_dir / "claim_bind_manuscript.md").read_text(encoding="utf-8")
    report = cm.map_claims(ms, evidence, raw, bindings)
    assert report["claims"][0]["numerical"]["status"] == "ineligible"
    assert report["claims"][0]["status"] == "unverified"


def _a_contract():
    spec = importlib.util.spec_from_file_location("a_analysis_contract", A_CONTRACT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_plan_file_hash_matches_a_and_utf8_multiline(fixtures_dir):
    """A sha256_file (raw bytes) must match CLI --plan; canonical JSON must not."""
    plan_path = fixtures_dir / "claim_bind_plan_utf8.json"
    raw = plan_path.read_bytes()
    assert b"\n" in raw
    assert "코호트".encode("utf-8") in raw
    ours = cm.sha256_file(str(plan_path))
    a_mod = _a_contract()
    theirs = a_mod.sha256_file(str(plan_path))
    assert ours == theirs
    parsed = json.loads(plan_path.read_text(encoding="utf-8"))
    canonical = cm.compute_plan_canonical_sha256(parsed)
    assert canonical != ours

    results = json.loads((fixtures_dir / "claim_bind_results.json").read_text(encoding="utf-8"))
    results["provenance"]["plan_sha256"] = ours
    results["results_sha256"] = cm.compute_results_sha256(results)
    bindings = json.loads((fixtures_dir / "claim_bind_bindings.json").read_text(encoding="utf-8"))
    bindings["bindings"][0]["plan_sha256"] = ours
    evidence = json.loads((fixtures_dir / EVIDENCE).read_text(encoding="utf-8"))
    ms = (fixtures_dir / "claim_bind_manuscript.md").read_text(encoding="utf-8")
    report = cm.map_claims(
        ms, evidence, results, bindings,
        plan_file_sha256=ours,
        plan_hash_alg=cm.PLAN_HASH_ALG_FILE,
    )
    assert report["plan_integrity"] == "integrity_consistent"
    assert report["hash_algorithms"]["plan_check"] == "sha256-file"
    assert report["claims"][0]["status"] == "numerically_consistent"


def test_plan_whitespace_tamper_mismatches_file_hash(run_script, tmp_path, fixtures_dir):
    src = (fixtures_dir / "claim_bind_plan.json").read_bytes()
    tampered = tmp_path / "plan.json"
    tampered.write_bytes(src + b"\n")
    assert cm.sha256_file(str(tampered)) != cm.sha256_file(
        str(fixtures_dir / "claim_bind_plan.json")
    )
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
        plan=tampered,
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["plan_integrity"] == "mismatch"
    assert got["claims"][0]["status"] == "unverified"
    assert got["hash_algorithms"]["plan_check"] == "sha256-file"


def test_in_memory_plan_requires_explicit_canonical_alg(fixtures_dir):
    evidence = json.loads((fixtures_dir / EVIDENCE).read_text(encoding="utf-8"))
    ms = (fixtures_dir / "claim_bind_manuscript.md").read_text(encoding="utf-8")
    plan = json.loads((fixtures_dir / "claim_bind_plan.json").read_text(encoding="utf-8"))
    with pytest.raises(cm.ClaimMapError, match="plan_hash_alg"):
        cm.map_claims(ms, evidence, plan=plan)
    with pytest.raises(cm.ClaimMapError, match="alg="):
        cm.compute_plan_sha256(plan)


def test_explicit_canonical_mode_is_labeled_not_file_alg(fixtures_dir):
    evidence = json.loads((fixtures_dir / EVIDENCE).read_text(encoding="utf-8"))
    ms = (fixtures_dir / "claim_bind_manuscript.md").read_text(encoding="utf-8")
    results = json.loads((fixtures_dir / "claim_bind_results.json").read_text(encoding="utf-8"))
    plan = json.loads((fixtures_dir / "claim_bind_plan.json").read_text(encoding="utf-8"))
    canonical = cm.compute_plan_canonical_sha256(plan)
    results["provenance"]["plan_sha256"] = canonical
    results["results_sha256"] = cm.compute_results_sha256(results)
    bindings = json.loads((fixtures_dir / "claim_bind_bindings.json").read_text(encoding="utf-8"))
    bindings["bindings"][0]["plan_sha256"] = canonical
    report = cm.map_claims(
        ms, evidence, results, bindings,
        plan=plan,
        plan_hash_alg=cm.PLAN_HASH_ALG_CANONICAL_JSON,
    )
    assert report["hash_algorithms"]["plan_check"] == "sha256-canonical-json"
    assert report["hash_algorithms"]["plan_sha256"] == "sha256-file"
    assert report["plan_integrity"] == "integrity_consistent"


def test_missing_code_data_run_hash_fields_are_ineligible(fixtures_dir):
    evidence = json.loads((fixtures_dir / EVIDENCE).read_text(encoding="utf-8"))
    ms = (fixtures_dir / "claim_bind_manuscript.md").read_text(encoding="utf-8")
    bindings = json.loads((fixtures_dir / "claim_bind_bindings.json").read_text(encoding="utf-8"))
    base = json.loads((fixtures_dir / "claim_bind_results.json").read_text(encoding="utf-8"))
    for key in ("code_sha256", "data_sha256", "run_id", "plan_sha256"):
        raw = json.loads(json.dumps(base))
        raw["provenance"].pop(key)
        raw["results_sha256"] = cm.compute_results_sha256(raw)
        report = cm.map_claims(ms, evidence, raw, bindings)
        assert report["claims"][0]["status"] == "unverified", key
        assert report["claims"][0]["numerical"]["status"] == "ineligible", key
        assert key in report["claims"][0]["numerical"]["reason"], key


def test_invalid_source_token_is_not_echoed(fixtures_dir):
    evidence = json.loads((fixtures_dir / EVIDENCE).read_text(encoding="utf-8"))
    ms = (fixtures_dir / "claim_bind_manuscript.md").read_text(encoding="utf-8")
    bindings = json.loads((fixtures_dir / "claim_bind_bindings.json").read_text(encoding="utf-8"))
    raw = json.loads((fixtures_dir / "claim_bind_results.json").read_text(encoding="utf-8"))
    token = "/tmp/secret-path-SHOULD-NOT-ECHO"
    raw["provenance"]["source"] = token
    raw["source"] = token
    raw["results_sha256"] = cm.compute_results_sha256(raw)
    report = cm.map_claims(ms, evidence, raw, bindings)
    blob = json.dumps(report)
    assert token not in blob
    assert "SHOULD-NOT-ECHO" not in blob
    assert report["claims"][0]["numerical"]["status"] == "ineligible"
    assert report["claims"][0]["numerical"]["reason"] == "source is not real"


def test_rendered_must_match_cell_value_not_user_literal():
    assert cm.rendered_matches_value("0.72", 0.72)
    assert cm.rendered_matches_value("0.720", 0.72)
    assert not cm.rendered_matches_value("99.9", 0.72)
    assert not cm.rendered_matches_value("0.1", 0.61)


def test_canonical_results_sha256_excludes_own_field():
    results = json.loads(
        # reuse fixture via compute on a copy
        json.dumps({
            "execution_status": "complete",
            "result_cells": {"n_total": {"value": 1, "unit": "n", "label": "n"}},
            "provenance": {"run_id": "x", "plan_sha256": "y", "source": "real"},
        })
    )
    digest = cm.compute_results_sha256(results)
    results["results_sha256"] = digest
    assert cm.compute_results_sha256(results) == digest
    results["result_cells"]["n_total"]["value"] = 2
    assert cm.compute_results_sha256(results) != digest


def test_integrity_consistent_is_not_authenticity_label(run_script, fixtures_dir):
    proc = _run(
        run_script,
        fixtures_dir / "claim_bind_manuscript.md",
        fixtures_dir / EVIDENCE,
        results=fixtures_dir / "claim_bind_results.json",
        bindings=fixtures_dir / "claim_bind_bindings.json",
        plan=fixtures_dir / "claim_bind_plan.json",
    )
    got = json.loads(proc.stdout)
    assert got["results_integrity"] == "integrity_consistent"
    blob = json.dumps(got)
    assert "authenticity" not in blob.lower() or "not an authenticity" in got["diagnostics"]["integrity_consistent_means"]
    assert "authenticity signature" in got["diagnostics"]["integrity_consistent_means"]
