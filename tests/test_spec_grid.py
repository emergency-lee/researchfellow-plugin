from __future__ import annotations

import csv
import json
from pathlib import Path

import spec_grid


def _write_data(path: Path, *, outcomes=None, watermark: bool = True) -> Path:
    outcomes = outcomes or {"event": (2, 5)}
    fields = ["exposed", *outcomes]
    if watermark:
        fields.append("is_synthetic")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for exposed in (0, 1):
            for index in range(20):
                row = {"exposed": exposed}
                for outcome, (events_control, events_treated) in outcomes.items():
                    count = events_treated if exposed else events_control
                    row[outcome] = int(index < count)
                if watermark:
                    row["is_synthetic"] = 1
                writer.writerow(row)
    return path


def _write_base_plan(path: Path, *, outcome: str = "event") -> Path:
    plan = {
        "engine": "python",
        "primary_method": "proportion_difference",
        "outcome": outcome,
        "group": "exposed",
    }
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def _write_grid(tmp_path: Path, *, dimensions=None, primary=None, base_plan=None) -> Path:
    plan_path = base_plan or _write_base_plan(tmp_path / "base-plan.json")
    dimensions = dimensions if dimensions is not None else {"notes": ["candidate"]}
    primary = primary if primary is not None else {key: values[0] for key, values in dimensions.items()}
    grid_path = tmp_path / "grid.json"
    grid_path.write_text(json.dumps({
        "base_plan": str(plan_path),
        "dimensions": dimensions,
        "primary": primary,
    }), encoding="utf-8")
    return grid_path


def _declare(project: Path, grid_path: Path) -> int:
    return spec_grid.main(["declare", "--project-dir", str(project), "--grid", str(grid_path)])


def test_declare_refuses_after_real_results_exist_on_disk(tmp_path):
    project = tmp_path / "research"
    results = project / "10_analysis" / "real_results" / "results.json"
    results.parent.mkdir(parents=True)
    results.write_text("{}", encoding="utf-8")
    grid = _write_grid(tmp_path)

    status = _declare(project, grid)

    assert status == 2
    assert not (project / "10_analysis" / "spec-grid.json").exists()


def test_declare_refuses_when_state_registers_real_results(tmp_path):
    project = tmp_path / "research"
    (project / ".system").mkdir(parents=True)
    (project / ".system" / "state.json").write_text(
        json.dumps({"artifacts": {"real_results": {"validity": "valid"}}}),
        encoding="utf-8",
    )
    grid = _write_grid(tmp_path)

    status = _declare(project, grid)

    assert status == 2
    assert not (project / "10_analysis" / "spec-grid.json").exists()


def test_declare_refuses_legacy_real_results_location_seen_by_state_tool(tmp_path):
    project = tmp_path / "research"
    legacy_results = project / "analysis" / "real" / "results.json"
    legacy_results.parent.mkdir(parents=True)
    legacy_results.write_text("{}", encoding="utf-8")
    grid = _write_grid(tmp_path)

    status = _declare(project, grid)

    assert status == 2
    assert not (project / "10_analysis" / "spec-grid.json").exists()


def test_declare_appends_spec_grid_hash_to_audit(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)

    assert _declare(project, grid) == 0

    declared = json.loads((project / "10_analysis" / "spec-grid.json").read_text(encoding="utf-8"))
    events = [
        json.loads(line)
        for line in (project / ".system" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert events[-1]["event"] == "SPEC_GRID_DECLARED"
    assert events[-1]["details"] == {"grid_sha256": declared["grid_sha256"]}
    assert events[-1]["timestamp"] == declared["declared_at"]


def test_run_refuses_resealed_grid_hash_not_matching_latest_audit(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    declared_path = project / "10_analysis" / "spec-grid.json"
    declared = json.loads(declared_path.read_text(encoding="utf-8"))
    declared["dimensions"]["notes"] = ["resealed"]
    body = {key: value for key, value in declared.items() if key != "grid_sha256"}
    declared["grid_sha256"] = spec_grid._sha256_json(body)
    declared_path.write_text(json.dumps(declared), encoding="utf-8")
    data = _write_data(tmp_path / "synthetic-resealed.csv")

    status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "synthetic",
    ])

    assert status == 2
    assert not (project / "10_analysis" / "spec-grid-results.json").exists()


def test_run_requires_spec_grid_declared_audit_event(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    (project / ".system" / "audit.jsonl").write_text("", encoding="utf-8")

    status = spec_grid.run(str(project), str(tmp_path / "unused.csv"), mode="synthetic")

    error = capsys.readouterr().err
    assert status == 2
    assert "SPEC_GRID_DECLARED" in error
    assert "audit trail is append-only by convention, not tamper-proof" in error


def test_run_without_grid_or_declaration_event_exits_two(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()

    status = spec_grid.run(str(project), str(tmp_path / "unused.csv"), mode="synthetic")

    error = capsys.readouterr().err
    assert status == 2
    assert "SPEC_GRID_DECLARED" in error
    assert "audit trail is append-only by convention, not tamper-proof" in error


def test_run_refuses_declaration_recorded_after_real_result_time(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    (project / ".system").mkdir(exist_ok=True)
    (project / ".system" / "state.json").write_text(json.dumps({
        "artifacts": {
            "real_results": {
                "validity": "valid",
                "verified_at": "2020-01-01T00:00:00Z",
            },
        },
    }), encoding="utf-8")
    results = project / "10_analysis" / "real_results" / "results.json"
    results.parent.mkdir(parents=True)
    results.write_text("{}", encoding="utf-8")
    data = _write_data(tmp_path / "synthetic-after-results.csv")

    status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "synthetic",
    ])

    assert status == 2
    assert not (project / "10_analysis" / "spec-grid-results.json").exists()


def test_run_refuses_registered_real_results_without_determinable_time(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    state_path = project / ".system" / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({
        "schema_version": 3,
        "artifacts": {"real_results": {"validity": "valid"}},
    }), encoding="utf-8")
    data = _write_data(tmp_path / "synthetic-no-time.csv")

    status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "synthetic",
    ])

    error = capsys.readouterr().err
    assert status == 2
    assert "no result time can be determined" in error
    assert "audit trail is append-only by convention, not tamper-proof" in error
    assert not (project / "10_analysis" / "spec-grid-results.json").exists()


def test_declare_enforces_32_spec_cap_without_writing(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()
    choices = [f"note-{index}" for index in range(33)]
    grid = _write_grid(tmp_path, dimensions={"notes": choices}, primary={"notes": choices[0]})

    status = _declare(project, grid)

    assert status == 1
    assert "32-spec cap" in capsys.readouterr().err
    assert not (project / "10_analysis" / "spec-grid.json").exists()


def test_declare_lists_invalid_expanded_specifications(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()
    methods = ["proportion_difference", "not_supported"]
    grid = _write_grid(
        tmp_path,
        dimensions={"primary_method": methods},
        primary={"primary_method": methods[0]},
    )

    status = _declare(project, grid)

    error = capsys.readouterr().err
    assert status == 1
    assert "invalid specification" in error
    assert "not_supported" in error
    assert not (project / "10_analysis" / "spec-grid.json").exists()


def test_run_refuses_changed_grid_hash_without_writing_results(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    declared_path = project / "10_analysis" / "spec-grid.json"
    declared = json.loads(declared_path.read_text(encoding="utf-8"))
    declared["dimensions"]["notes"] = ["edited"]
    declared_path.write_text(json.dumps(declared), encoding="utf-8")
    data = _write_data(tmp_path / "synthetic.csv")

    status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "synthetic",
    ])

    assert status == 1
    assert not (project / "10_analysis" / "spec-grid-results.json").exists()


def test_synthetic_mode_refuses_data_without_watermark(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    data = _write_data(tmp_path / "unmarked.csv", watermark=False)

    status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "synthetic",
    ])

    assert status == 1
    assert not (project / "10_analysis" / "spec-grid-results.json").exists()


def test_real_mode_gate_refusal_writes_no_results_file(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    grid = _write_grid(tmp_path)
    assert _declare(project, grid) == 0
    data = _write_data(tmp_path / "real.csv", watermark=False)

    status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "real",
    ])

    assert status == 1
    assert not (project / "10_analysis" / "spec-grid-results.json").exists()


def test_position_ranks_primary_in_four_spec_synthetic_grid(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()
    outcomes = {
        "y1": (5, 2),
        "y2": (5, 6),
        "y3": (5, 10),
        "y4": (5, 18),
    }
    data = _write_data(tmp_path / "synthetic-grid.csv", outcomes=outcomes)
    names = list(outcomes)
    grid = _write_grid(
        tmp_path,
        dimensions={"outcome": names},
        primary={"outcome": "y3"},
        base_plan=_write_base_plan(tmp_path / "base-outcome.json"),
    )
    assert _declare(project, grid) == 0

    run_status = spec_grid.main([
        "run", "--project-dir", str(project), "--data-path", str(data), "--mode", "synthetic",
    ])
    assert run_status == 0
    position_status = spec_grid.main(["position", "--project-dir", str(project)])

    output = capsys.readouterr().out
    assert position_status == 0
    assert "Primary estimate:" in output
    assert "Rank: 3 of 4 (ascending estimate)" in output
    assert "Min / median / max:" in output
    assert "Confidence intervals excluding the null:" in output
    assert "p-value" not in output.lower()
    results = json.loads((project / "10_analysis" / "spec-grid-results.json").read_text(encoding="utf-8"))
    assert len(results["rows"]) == 4
    assert all(row["watermark"] == "NOT REAL DATA — SYNTHETIC SPEC GRID" for row in results["rows"])
