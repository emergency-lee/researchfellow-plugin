"""rehearsal_report.py — result-bound rehearsal presentation."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import os
import re
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr
from pathlib import Path

import pytest

import analysis_contract as ac
import rehearsal_report as rr

from conftest import requires_stats_stack

SCRIPT = "rehearsal_report.py"
SVG_NS = {"svg": "http://www.w3.org/2000/svg"}
WATERMARK = "NOT REAL DATA — REHEARSAL ONLY"
PLANTED_P = "0.001234"


def _hash(payload: dict) -> str:
    return ac.sha256_text(
        ac.canonical_dumps({key: value for key, value in payload.items() if key != "results_sha256"})
    )


def _seeded_results(**overrides) -> dict:
    """Envelope keys match analysis_contract.build_envelope / runner output."""
    payload = {
        "source": "rehearsal",
        "sap_version": "v0.1",
        "analyzed_at": "2026-01-01T00:00:00+00:00",
        "watermark": WATERMARK,
        "execution_status": "complete",
        "table1": {
            "total": 200,
            "exposed": 100,
            "unexposed": 100,
            "events_exposed": 18,
            "events_unexposed": 82,
        },
        "model_summary": {
            "risk_exposed": 0.18,
            "risk_unexposed": 0.82,
            "risk_ratio": 0.18 / 0.82,
            "odds_ratio": (18 / 82) / (82 / 18),
        },
        "model_fits": {
            "glm_binomial": {
                "status": "ok",
                "method": "Logistic (individual-level)",
                "n": 200,
                "adjusted_for": ["age"],
                "coef": 0.0,
                "odds_ratio": 1.0,
                "or_ci95": [0.5, 2.0],
                "p_value": 0.001234,
                "effect_measure": "OR",
                "estimate": 1.0,
                "ci_lower": 0.5,
                "ci_upper": 2.0,
            }
        },
        "analysis_spec": {
            "primary_method": "logistic",
            "confounding_strategy": "multivariable",
            "covariates": ["age"],
            "missing_data": "error",
            "estimand": {
                "exposure_var": "exposed",
                "outcome_var": "event",
                "time_var": None,
                "measure": "OR",
                "target": None,
            },
            "engine": "python",
            "route": "logistic",
        },
        "provenance": {
            "run_id": "run-rehearsal-fixture-001",
            "data_sha256": "aa" * 32,
            "plan_sha256": "bb" * 32,
            "code_sha256": "cc" * 32,
            "software": {"engine": "python", "python": "3.12.9"},
            "data_source_mode": "rehearsal",
            "scientific_validation": "not_claimed",
            "irb_approval": "not_claimed",
            "adjustment": "multivariable",
            "route": "logistic",
            "independence": "independence_assumed/not_verified",
            "n_original": 200,
            "n_analyzed": 200,
            "n_excluded": 0,
        },
        "result_cells": {
            "primary_estimate": {"value": 1.0, "unit": "OR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.5, "unit": "OR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 2.0, "unit": "OR", "label": "primary_ci_upper"},
            "n_total": {"value": 200, "unit": "rows", "label": "original input rows"},
            "n_analyzed": {"value": 200, "unit": "rows", "label": "analyzed rows"},
            "n_excluded": {"value": 0, "unit": "rows", "label": "excluded rows"},
        },
    }
    for key, value in overrides.items():
        if key == "result_cells" and isinstance(value, dict):
            payload["result_cells"] = {**payload["result_cells"], **value}
        elif key == "provenance" and isinstance(value, dict):
            payload["provenance"] = {**payload["provenance"], **value}
        elif key == "analysis_spec" and isinstance(value, dict):
            payload["analysis_spec"] = copy.deepcopy(payload["analysis_spec"])
            payload["analysis_spec"].update(value)
        elif key == "model_fits" and isinstance(value, dict):
            payload["model_fits"] = value
        elif key == "table1" and isinstance(value, dict):
            payload["table1"] = {**payload["table1"], **value}
        else:
            payload[key] = value
    if "results_sha256" not in overrides:
        payload["results_sha256"] = _hash(payload)
    return payload


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "research"
    (project / "rehearsal" / "analysis").mkdir(parents=True)
    return project


def _write_results(project: Path, payload: dict, name: str = "results.json") -> Path:
    path = project / "rehearsal" / "analysis" / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _run_cli(run_script, project: Path, results: Path):
    return run_script(
        SCRIPT,
        "--project-dir",
        str(project),
        "--results-path",
        str(results),
    )


def _presentation(project: Path) -> Path:
    return project / "rehearsal" / "presentation"


def _read(project: Path, name: str) -> str:
    return (_presentation(project) / name).read_text(encoding="utf-8")


def _svg_root(svg_text: str) -> ET.Element:
    return ET.fromstring(svg_text)


def _svg_find(root: ET.Element, path: str) -> ET.Element:
    node = root.find(path, SVG_NS)
    assert node is not None, path
    return node


def _no_inferential(blob: str) -> None:
    assert PLANTED_P not in blob
    assert "***" not in blob
    assert "p_value" not in blob
    assert not re.search(r"\|\s*p\s*-?\s*value\s*\|", blob, re.IGNORECASE)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_known_fixture_writes_presentation(tmp_path, run_script):
    project = _project(tmp_path)
    results = _write_results(project, _seeded_results())
    before = results.read_bytes()
    decoy_state = project / "state.json"
    decoy_gates = project / "gates.json"
    real_dir = project / "analysis" / "real"
    real_dir.mkdir(parents=True)
    real_results = real_dir / "results.json"
    real_results.write_text('{"source":"real"}\n', encoding="utf-8")
    decoy_state.write_text('{"ok":true}\n', encoding="utf-8")
    decoy_gates.write_text('{"9":{"status":"approved"}}\n', encoding="utf-8")
    state_before = decoy_state.read_bytes()
    gates_before = decoy_gates.read_bytes()
    real_before = real_results.read_bytes()

    proc = _run_cli(run_script, project, results)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["ok"] is True
    pres = _presentation(project)
    for name in rr.OUTPUT_NAMES:
        assert (pres / name).is_file()

    table1 = _read(project, "table1.md")
    assert table1.startswith("# Available analysis profile (not a complete baseline table)")
    assert "not a complete baseline" in table1.lower()
    assert "study-specific baseline covariates" in table1
    assert "| exposed |" in table1
    assert "| unexposed |" in table1
    assert "18/100" in table1
    assert "not fabricated" in table1
    assert "age" in table1
    assert "mean" not in table1.lower() or "not fabricated" in table1
    assert WATERMARK in table1

    table2 = _read(project, "table2.md")
    assert "| Primary measure | OR |" in table2
    assert "| Estimate | 1 |" in table2
    assert "0.5 to 2" in table2
    assert "age" in table2
    assert "Logistic (individual-level)" in table2
    assert "Original N" in table2
    assert "Analyzed N" in table2
    assert "Excluded N" in table2
    assert _hash(_seeded_results()) in table2 or rr.canonical_results_sha256(_seeded_results()) in table2
    _no_inferential(table1 + table2)

    svg = _read(project, "figure1.svg")
    root = _svg_root(svg)
    assert root.tag.endswith("svg")
    title = _svg_find(root, "svg:title")
    desc = _svg_find(root, "svg:desc")
    assert title.text
    assert desc.text and WATERMARK in desc.text
    watermark = _svg_find(root, "svg:text[@id='watermark']")
    assert watermark.text == WATERMARK
    assert "font-family=\"serif\"" in svg
    assert "@font-face" not in svg
    assert "google" not in svg.lower()
    assert "<rect" not in svg
    point = _svg_find(root, ".//svg:circle[@id='primary-point']")
    ci = _svg_find(root, ".//svg:line[@id='primary-ci']")
    null = _svg_find(root, ".//svg:line[@id='null-reference']")
    point_x = float(point.attrib["cx"])
    ci0 = float(ci.attrib["x1"])
    ci1 = float(ci.attrib["x2"])
    null_x = float(null.attrib["x1"])
    assert ci0 < point_x < ci1
    assert ci0 < null_x < ci1
    vb = [float(v) for v in root.attrib["viewBox"].split()]
    assert 0 <= ci0 < ci1 <= vb[2]
    assert 0 <= float(watermark.attrib["x"])
    assert float(watermark.attrib["y"]) < vb[3]

    caption = _read(project, "figure1-caption.md")
    assert caption.startswith("Figure 1.")
    assert WATERMARK in caption
    assert "95% CI" in caption
    _no_inferential(caption + svg)

    manifest = json.loads(_read(project, "manifest.json"))
    assert manifest["sources"]["source"] == "rehearsal"
    assert manifest["hash"] == manifest["sources"]["results_sha256"]
    assert manifest["units"]["primary_estimate"] == "OR"
    assert manifest["cells"]["primary_estimate"]["value"] == 1.0
    assert manifest["coordinates"]["scale"] == "log"
    assert manifest["coordinates"]["null"] == 1.0
    assert manifest["coordinates"]["point_x"] == pytest.approx(point_x)
    assert manifest["outputs"]["table1.md"]["sha256"] == _file_sha256(pres / "table1.md")
    assert manifest["outputs"]["figure1.svg"]["sha256"] == _file_sha256(pres / "figure1.svg")

    assert results.read_bytes() == before
    assert decoy_state.read_bytes() == state_before
    assert decoy_gates.read_bytes() == gates_before
    assert real_results.read_bytes() == real_before
    assert not (project / "10_analysis" / "real_results").exists()


def test_poisson_hc0_variance_from_model_fits(tmp_path):
    payload = _seeded_results(
        model_fits={
            "poisson_robust": {
                "status": "ok",
                "method": "Poisson GLM (robust HC0)",
                "n": 200,
                "adjusted_for": ["age"],
                "risk_ratio": 1.25,
                "rr_ci95": [0.9, 1.8],
                "p_value": 0.04,
                "effect_measure": "RR",
                "estimate": 1.25,
                "ci_lower": 0.9,
                "ci_upper": 1.8,
            }
        },
        analysis_spec={
            "primary_method": "poisson_robust",
            "confounding_strategy": "multivariable",
            "covariates": ["age"],
            "missing_data": "error",
            "estimand": {
                "exposure_var": "exposed",
                "outcome_var": "event",
                "measure": "RR",
                "target": None,
            },
            "engine": "python",
            "route": "poisson_robust",
        },
        result_cells={
            "primary_estimate": {"value": 1.25, "unit": "RR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.9, "unit": "RR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 1.8, "unit": "RR", "label": "primary_ci_upper"},
        },
    )
    project = _project(tmp_path)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    table2 = _read(project, "table2.md")
    assert "Poisson GLM (robust HC0)" in table2
    assert "HC0" in table2
    assert "assumed sandwich" not in table2.lower()
    blob = table2 + _read(project, "figure1-caption.md")
    assert "0.04" not in blob
    _no_inferential(blob)


def test_changed_cell_geometry_moves_point(tmp_path):
    project = _project(tmp_path)
    low = _seeded_results(
        result_cells={
            "primary_estimate": {"value": 0.6, "unit": "OR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.4, "unit": "OR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 0.85, "unit": "OR", "label": "primary_ci_upper"},
        }
    )
    high = _seeded_results(
        result_cells={
            "primary_estimate": {"value": 2.5, "unit": "OR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 1.5, "unit": "OR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 4.0, "unit": "OR", "label": "primary_ci_upper"},
        }
    )

    low_path = _write_results(project, low, "low.json")
    assert rr.main(["--project-dir", str(project), "--results-path", str(low_path)]) == 0
    low_svg = _read(project, "figure1.svg")
    low_root = _svg_root(low_svg)
    low_point = float(_svg_find(low_root, ".//svg:circle[@id='primary-point']").attrib["cx"])
    low_null = float(_svg_find(low_root, ".//svg:line[@id='null-reference']").attrib["x1"])
    low_ci1 = float(_svg_find(low_root, ".//svg:line[@id='primary-ci']").attrib["x2"])
    assert low_ci1 < low_null

    high_path = _write_results(project, high, "high.json")
    assert rr.main(["--project-dir", str(project), "--results-path", str(high_path)]) == 0
    high_svg = _read(project, "figure1.svg")
    high_root = _svg_root(high_svg)
    high_point = float(_svg_find(high_root, ".//svg:circle[@id='primary-point']").attrib["cx"])
    high_null = float(_svg_find(high_root, ".//svg:line[@id='null-reference']").attrib["x1"])
    high_ci0 = float(_svg_find(high_root, ".//svg:line[@id='primary-ci']").attrib["x1"])
    assert high_null < high_ci0
    assert high_point != pytest.approx(low_point)
    manifest = json.loads(_read(project, "manifest.json"))
    assert manifest["coordinates"]["point_x"] == pytest.approx(high_point)
    assert manifest["coordinates"]["estimate"] == pytest.approx(2.5)


def test_point_geometry_readback_matches_log_map(tmp_path):
    payload = _seeded_results()
    project = _project(tmp_path)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    svg = _read(project, "figure1.svg")
    root = _svg_root(svg)
    point = _svg_find(root, ".//svg:circle[@id='primary-point']")
    geom = rr.forest_geometry(1.0, 0.5, 2.0, label="exposed vs unexposed")
    assert float(point.attrib["cx"]) == pytest.approx(geom["point_x"], abs=0.02)
    assert float(point.attrib["data-point-x"]) == pytest.approx(geom["point_x"], abs=0.02)
    # log(1)=0 is midpoint of log(0.5) and log(2) before padding, still inside CI
    ci = _svg_find(root, ".//svg:line[@id='primary-ci']")
    assert float(ci.attrib["x1"]) == pytest.approx(geom["ci_x0"], abs=0.02)
    assert float(ci.attrib["x2"]) == pytest.approx(geom["ci_x1"], abs=0.02)


def _run_main(project: Path, results: Path) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stderr(buf):
        code = rr.main(["--project-dir", str(project), "--results-path", str(results)])
    return code, buf.getvalue()


def _assert_fail_no_output(project: Path, code: int, stderr: str, needle: str) -> None:
    assert code == 1, stderr
    assert needle in stderr.lower(), stderr
    assert not _presentation(project).exists()


def test_nonfinite_cells_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results()
    payload["result_cells"]["primary_estimate"]["value"] = float("nan")
    payload["results_sha256"] = "deadbeef" * 8
    path = project / "rehearsal" / "analysis" / "results.json"
    path.write_text(json.dumps(payload, allow_nan=True), encoding="utf-8")
    code, stderr = _run_main(project, path)
    _assert_fail_no_output(project, code, stderr, "non-finite")


def test_reversed_ci_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(
        result_cells={
            "primary_estimate": {"value": 1.2, "unit": "OR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 2.0, "unit": "OR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 0.5, "unit": "OR", "label": "primary_ci_upper"},
        }
    )
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "reversed")


def test_units_mismatch_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(
        result_cells={
            "primary_estimate": {"value": 1.0, "unit": "OR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.5, "unit": "RR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 2.0, "unit": "OR", "label": "primary_ci_upper"},
        }
    )
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "units mismatch")


def test_incomplete_status_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(execution_status="partial")
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "execution_status")


def test_wrong_source_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(source="real")
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "source")


def test_hash_mismatch_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results()
    payload["result_cells"]["primary_estimate"]["value"] = 1.7
    # leave original hash
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "results_sha256")


def test_unsupported_rd_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(
        analysis_spec={
            "primary_method": "logistic",
            "confounding_strategy": "none",
            "covariates": [],
            "estimand": {
                "exposure_var": "exposed",
                "outcome_var": "event",
                "measure": "RD",
            },
        },
        result_cells={
            "primary_estimate": {"value": 0.1, "unit": "RD", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.02, "unit": "RD", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 0.2, "unit": "RD", "label": "primary_ci_upper"},
        },
    )
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "unsupported")


def test_xml_escaping(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(
        analysis_spec={
            "primary_method": "logistic",
            "confounding_strategy": "multivariable",
            "covariates": ["age & <sex>"],
            "estimand": {
                "exposure_var": 'exposed<"arm">',
                "outcome_var": "event",
                "measure": "OR",
                "comparator": "unexposed & control",
            },
        }
    )
    payload["model_fits"]["glm_binomial"]["adjusted_for"] = ["age & <sex>"]
    payload["results_sha256"] = _hash(payload)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    svg = _read(project, "figure1.svg")
    assert "<sex>" not in svg
    assert 'exposed<"arm">' not in svg
    assert "&lt;" in svg
    assert "&amp;" in svg
    assert "&quot;" in svg or "&lt;" in svg
    ET.fromstring(svg)


def test_long_label_does_not_clip(tmp_path):
    long_name = "very_long_exposure_arm_name_" + ("x" * 48)
    project = _project(tmp_path)
    payload = _seeded_results(
        analysis_spec={
            "primary_method": "logistic",
            "confounding_strategy": "none",
            "covariates": [],
            "estimand": {
                "exposure_var": long_name,
                "outcome_var": "event",
                "measure": "OR",
                "comparator": "reference_unexposed_arm",
            },
        }
    )
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    svg = _read(project, "figure1.svg")
    root = _svg_root(svg)
    vb = [float(v) for v in root.attrib["viewBox"].split()]
    width = vb[2]
    assert width > 150 + len(long_name) * 7
    assert long_name in svg
    point_x = float(_svg_find(root, ".//svg:circle[@id='primary-point']").attrib["cx"])
    assert 0 < point_x < width


def test_symlink_output_dir_rejected(tmp_path):
    project = _project(tmp_path)
    results = _write_results(project, _seeded_results())
    outside = tmp_path / "escaped"
    outside.mkdir()
    presentation = _presentation(project)
    presentation.symlink_to(outside)
    code, stderr = _run_main(project, results)
    assert code == 1
    assert "symlink" in stderr.lower()
    assert not (outside / "table1.md").exists()
    assert not (outside / "manifest.json").exists()


def test_results_path_escape_rejected(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results()
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(payload), encoding="utf-8")
    code = rr.main(["--project-dir", str(project), "--results-path", str(outside)])
    assert code == 1
    assert not _presentation(project).exists()

    real_dir = project / "analysis" / "real"
    real_dir.mkdir(parents=True)
    real_results = real_dir / "results.json"
    real_results.write_text(json.dumps(payload), encoding="utf-8")
    escaped = project / "rehearsal" / "analysis" / ".." / ".." / "analysis" / "real" / "results.json"
    code = rr.main(["--project-dir", str(project), "--results-path", str(escaped)])
    assert code == 1
    assert not _presentation(project).exists()


def test_results_symlink_outside_rejected(tmp_path):
    project = _project(tmp_path)
    outside = tmp_path / "secret.json"
    outside.write_text(json.dumps(_seeded_results()), encoding="utf-8")
    link = project / "rehearsal" / "analysis" / "results.json"
    link.symlink_to(outside)
    code = rr.main(["--project-dir", str(project), "--results-path", str(link)])
    assert code == 1
    assert not _presentation(project).exists()


def test_does_not_write_real_outputs(tmp_path, run_script):
    project = _project(tmp_path)
    results = _write_results(project, _seeded_results())
    (project / "analysis" / "real").mkdir(parents=True)
    (project / "10_analysis" / "real_results").mkdir(parents=True)
    sentinel = project / "analysis" / "real" / "keep.txt"
    sentinel.write_text("untouched\n", encoding="utf-8")
    proc = _run_cli(run_script, project, results)
    assert proc.returncode == 0, proc.stderr
    assert sentinel.read_text(encoding="utf-8") == "untouched\n"
    assert list((project / "10_analysis" / "real_results").iterdir()) == []
    assert results.name == "results.json"
    written = {p.name for p in _presentation(project).iterdir()}
    assert written == set(rr.OUTPUT_NAMES)


def test_canonical_helper_matches_analysis_contract():
    payload = _seeded_results()
    assert rr.canonical_results_sha256(payload) == _hash(payload)
    assert payload["results_sha256"] == _hash(payload)


def test_table1_reports_missing_outcome_when_present(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(
        table1={
            "total": 200,
            "exposed": 100,
            "unexposed": 100,
            "events_exposed": 18,
            "events_unexposed": 82,
            "exposure": {
                "field": "exposed",
                "status": "present",
                "n_exposed": 100,
                "n_unexposed": 100,
                "by_group": [
                    {"group": "exposed", "n": 100, "n_event": 18, "n_non_event": 80, "n_missing_outcome": 2},
                    {"group": "unexposed", "n": 100, "n_event": 82, "n_non_event": 18, "n_missing_outcome": 0},
                ],
            },
        }
    )
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    table1 = _read(project, "table1.md")
    assert "| 2 |" in table1 or re.search(r"\|\s*2\s*\|", table1)
    assert "80" in table1
    assert "not a complete baseline" in table1.lower()


def test_incomplete_provenance_fail(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results()
    del payload["provenance"]["run_id"]
    payload["results_sha256"] = _hash(payload)
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "provenance")


@requires_stats_stack
def test_actual_runner_integration(tmp_path, run_script):
    import analysis_runner as ar

    rows = []
    specs = [
        (1, 0, 90, 9),
        (1, 1, 10, 9),
        (0, 0, 10, 1),
        (0, 1, 90, 81),
    ]
    for exposed, age, n, events in specs:
        for i in range(n):
            rows.append({"exposed": exposed, "event": 1 if i < events else 0, "age": age})
    csv_path = tmp_path / "cohort.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["exposed", "event", "age"])
        writer.writeheader()
        writer.writerows(rows)
    project = tmp_path / "research"
    project.mkdir()
    plan = project / "plan.json"
    plan.write_text(
        json.dumps({
            "primary_method": "logistic",
            "confounding_strategy": "multivariable",
            "covariates": ["age"],
            "missing_data": "error",
            "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
        }),
        encoding="utf-8",
    )
    proc = run_script(
        "analysis_runner.py",
        "--mode", "rehearsal",
        "--project-dir", str(project),
        "--data-path", str(csv_path),
        "--plan-path", str(plan),
    )
    assert proc.returncode == 0, proc.stderr
    results = project / "rehearsal" / "analysis" / "results.json"
    assert results.is_file()
    payload = json.loads(results.read_text(encoding="utf-8"))
    assert payload["source"] == "rehearsal"
    assert payload["execution_status"] == "complete"
    before = results.read_bytes()
    report = _run_cli(run_script, project, results)
    assert report.returncode == 0, report.stderr
    assert results.read_bytes() == before
    table2 = _read(project, "table2.md")
    estimate = payload["result_cells"]["primary_estimate"]["value"]
    assert payload["result_cells"]["primary_estimate"]["unit"] == "OR"
    assert format(estimate, ".8g") in table2 or rr.format_number(estimate) in table2
    assert payload["results_sha256"] in table2
    svg = _read(project, "figure1.svg")
    assert WATERMARK in svg
    assert payload["model_fits"]["glm_binomial"]["method"] in table2
    assert not (project / "analysis" / "real").exists()


def test_rehearsal_symlink_to_manuscript_rejected(tmp_path):
    project = tmp_path / "research"
    manuscript = project / "11_manuscript"
    (manuscript / "analysis").mkdir(parents=True)
    payload = _seeded_results()
    real_results = manuscript / "analysis" / "results.json"
    real_results.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    rehearsal = project / "rehearsal"
    rehearsal.symlink_to("11_manuscript")
    assert rehearsal.is_symlink()
    before = sorted(p.relative_to(manuscript).as_posix() for p in manuscript.rglob("*"))
    code, stderr = _run_main(project, rehearsal / "analysis" / "results.json")
    assert code == 1
    assert "symlink" in stderr.lower()
    assert not (manuscript / "presentation").exists()
    after = sorted(p.relative_to(manuscript).as_posix() for p in manuscript.rglob("*"))
    assert after == before


def test_percentile_ci_excluding_estimate_stays_in_frame(tmp_path):
    estimate, lo, hi = 1.6, 0.5, 0.9
    assert not (lo <= estimate <= hi)
    payload = _seeded_results(
        result_cells={
            "primary_estimate": {"value": estimate, "unit": "OR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": lo, "unit": "OR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": hi, "unit": "OR", "label": "primary_ci_upper"},
        }
    )
    project = _project(tmp_path)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    svg = _read(project, "figure1.svg")
    root = _svg_root(svg)
    point = _svg_find(root, ".//svg:circle[@id='primary-point']")
    ci = _svg_find(root, ".//svg:line[@id='primary-ci']")
    null = _svg_find(root, ".//svg:line[@id='null-reference']")
    point_x = float(point.attrib["cx"])
    ci0 = float(ci.attrib["x1"])
    ci1 = float(ci.attrib["x2"])
    null_x = float(null.attrib["x1"])
    vb = [float(v) for v in root.attrib["viewBox"].split()]
    assert ci0 < ci1 < null_x < point_x
    for x in (point_x, ci0, ci1, null_x):
        assert 0 < x < vb[2]
    manifest = json.loads(_read(project, "manifest.json"))
    coords = manifest["coordinates"]
    left = coords["viewBox"][0]
    width = coords["viewBox"][2]
    for x in (coords["point_x"], coords["ci_x0"], coords["ci_x1"], coords["null_x"]):
        assert left < x < width
    assert coords["estimate"] == pytest.approx(estimate)
    assert coords["ci_lower"] == pytest.approx(lo)
    assert coords["ci_upper"] == pytest.approx(hi)
    assert coords["null"] == 1.0


def test_data_sha256_none_rejected(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(provenance={"data_sha256": None})
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "provenance")


def test_r_logistic_gcomp_reports_bootstrap_variance(tmp_path):
    payload = _seeded_results(
        model_fits={
            "glm_binomial": {
                "status": "ok",
                "method": "R:logistic",
                "n": 200,
                "adjusted_for": ["age"],
                "estimate": 1.22,
                "ci_lower": 0.6,
                "ci_upper": 0.95,
                "effect_measure": "RR",
                "risk_ratio": 1.22,
                "rr_ci95": [0.6, 0.95],
                "diagnostics": {
                    "strategy": "gcomp",
                    "estimator": "g_computation",
                    "variance_method": "bootstrap_iid_refit_nuisance",
                    "refit_nuisance": True,
                },
            }
        },
        analysis_spec={
            "primary_method": "logistic",
            "confounding_strategy": "gcomp",
            "covariates": ["age"],
            "missing_data": "error",
            "engine": "r",
            "route": "gcomp",
            "estimand": {
                "exposure_var": "exposed",
                "outcome_var": "event",
                "measure": "RR",
                "target": "ATE",
            },
        },
        result_cells={
            "primary_estimate": {"value": 1.22, "unit": "RR", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.6, "unit": "RR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 0.95, "unit": "RR", "label": "primary_ci_upper"},
        },
    )
    project = _project(tmp_path)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    table2 = _read(project, "table2.md")
    caption = _read(project, "figure1-caption.md")
    blob = table2 + caption
    assert "bootstrap_iid_refit_nuisance" in blob
    assert "HC0" not in blob
    assert "model-based" not in blob.lower()
    assert "not reported" not in blob.lower()
    manifest = json.loads(_read(project, "manifest.json"))
    assert manifest["sources"]["variance"] == "bootstrap_iid_refit_nuisance"


def test_actual_r_wrapper_risk_ratio_alias_and_bootstrap_metadata(tmp_path):
    payload = _seeded_results(
        table1={
            "total": 320,
            "exposed": 0,
            "unexposed": 0,
            "events_exposed": 0,
            "events_unexposed": 0,
        },
        model_fits={
            "glm_binomial": {
                "status": "ok",
                "method": "R:logistic",
                "n": 320,
                "adjusted_for": ["age65"],
                "estimate": 1.688363934463,
                "ci_lower": 0.8080822313977,
                "ci_upper": 3.536290525469,
                "effect_measure": "RR",
                "events": 33,
                "risk_ratio": 1.688363934463,
                "rr_ci95": [0.8080822313977, 3.536290525469],
                "diagnostics": {
                    "n_original": 320,
                    "n_analyzed": 320,
                    "n_excluded_missing": 0,
                    "n_exposed": 98,
                    "n_unexposed": 222,
                    "events_exposed": 16,
                    "events_unexposed": 17,
                    "covariates": ["age65"],
                    "missing_data": "error",
                    "target": "ATE",
                    "estimator": "g_computation",
                    "doubly_robust": False,
                    "predicted_both_exposures": True,
                    "risk_exposed": 0.1402352174566,
                    "risk_unexposed": 0.0830598276794,
                    "bootstrap": {
                        "method": "iid_percentile",
                        "refit_nuisance": True,
                        "reps_requested": 2000,
                        "reps_valid": 2000,
                        "attempted": 2000,
                        "success": 2000,
                        "failure": 0,
                        "seed": 20260912,
                        "test_mode": False,
                        "width": 2.728208294072,
                    },
                },
            }
        },
        analysis_spec={
            "primary_method": "logistic",
            "confounding_strategy": "gcomp",
            "covariates": ["age65"],
            "missing_data": "error",
            "engine": "r",
            "route": None,
            "estimand": {
                "exposure_var": "treatment_started",
                "outcome_var": "death30",
                "time_var": "time",
                "measure": "RR",
                "target": "ATE",
            },
        },
        result_cells={
            "primary_estimate": {
                "value": 1.688363934463,
                "unit": "risk_ratio",
                "label": "standardized risk ratio",
            },
            "primary_ci_lower": {
                "value": 0.8080822313977,
                "unit": "risk_ratio",
                "label": "95% percentile bootstrap CI lower",
            },
            "primary_ci_upper": {
                "value": 3.536290525469,
                "unit": "risk_ratio",
                "label": "95% percentile bootstrap CI upper",
            },
            "n_total": {"value": 320.0, "unit": "rows", "label": "original input rows"},
            "n_analyzed": {"value": 320.0, "unit": "rows", "label": "analyzed rows"},
            "n_excluded": {"value": 0.0, "unit": "rows", "label": "excluded rows"},
        },
    )
    assert "variance_method" not in payload["model_fits"]["glm_binomial"]
    assert "variance_method" not in payload["model_fits"]["glm_binomial"]["diagnostics"]
    model = rr.validate_results(payload)
    assert model["measure"] == "RR"
    assert model["cells"]["primary_estimate"]["unit"] == "risk_ratio"
    variance = model["variance"]
    assert variance != "R:logistic"
    assert "R:logistic" not in variance
    assert "iid percentile" in variance
    assert "nuisance refit" in variance
    assert "B=2000" in variance
    assert "seed=20260912" in variance
    assert "success=2000" in variance
    assert "failure=0" in variance

    project = _project(tmp_path)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    table2 = _read(project, "table2.md")
    caption = _read(project, "figure1-caption.md")
    svg = _read(project, "figure1.svg")
    blob = table2 + caption + svg
    assert "iid percentile" in blob
    assert "nuisance refit" in blob
    assert "B=2000" in table2 or "B=2000" in caption
    assert "| Primary measure | RR |" in table2
    manifest = json.loads(_read(project, "manifest.json"))
    assert manifest["units"]["primary_estimate"] == "risk_ratio"
    assert manifest["units"]["primary_ci_lower"] == "risk_ratio"
    assert manifest["units"]["primary_ci_upper"] == "risk_ratio"
    assert manifest["sources"]["variance"] == variance
    assert "Risk ratio (log scale)" in svg


def test_risk_ratio_and_rr_spellings_are_aliases(tmp_path):
    payload = _seeded_results(
        analysis_spec={
            "estimand": {
                "exposure_var": "exposed",
                "outcome_var": "event",
                "time_var": None,
                "measure": "RR",
                "target": None,
            }
        },
        result_cells={
            "primary_estimate": {"value": 1.2, "unit": "risk_ratio", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.8, "unit": "RR", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 1.7, "unit": "risk_ratio", "label": "primary_ci_upper"},
        },
    )
    model = rr.validate_results(payload)
    assert model["measure"] == "RR"
    project = _project(tmp_path)
    results = _write_results(project, payload)
    assert rr.main(["--project-dir", str(project), "--results-path", str(results)]) == 0
    manifest = json.loads(_read(project, "manifest.json"))
    assert manifest["units"]["primary_estimate"] == "risk_ratio"
    assert manifest["units"]["primary_ci_lower"] == "RR"
    assert manifest["units"]["primary_ci_upper"] == "risk_ratio"


def test_risk_ratio_versus_odds_ratio_is_mismatch(tmp_path):
    project = _project(tmp_path)
    payload = _seeded_results(
        result_cells={
            "primary_estimate": {"value": 1.0, "unit": "risk_ratio", "label": "primary_estimate"},
            "primary_ci_lower": {"value": 0.5, "unit": "odds_ratio", "label": "primary_ci_lower"},
            "primary_ci_upper": {"value": 2.0, "unit": "risk_ratio", "label": "primary_ci_upper"},
        }
    )
    results = _write_results(project, payload)
    code, stderr = _run_main(project, results)
    _assert_fail_no_output(project, code, stderr, "units mismatch")
