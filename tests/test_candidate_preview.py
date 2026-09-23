from __future__ import annotations

import csv
import json
from pathlib import Path

import candidate_preview


def _write_data(path: Path, *, watermark: bool = True) -> Path:
    columns = ["event", "exposed"] + (["is_synthetic"] if watermark else [])
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for exposed, events in ((0, 2), (1, 5)):
            for index in range(8):
                row = {"event": int(index < events), "exposed": exposed}
                if watermark:
                    row["is_synthetic"] = 1
                writer.writerow(row)
    return path


def _write_plan(path: Path, label: str, **extra) -> Path:
    plan = {
        "label": label,
        "engine": "python",
        "primary_method": "proportion_difference",
        "outcome": "event",
        "group": "exposed",
        **extra,
    }
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def test_preview_refuses_data_without_watermark_and_writes_nothing(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    data = _write_data(tmp_path / "unmarked.csv", watermark=False)
    plans = [
        _write_plan(tmp_path / "a.json", "A"),
        _write_plan(tmp_path / "b.json", "B"),
    ]

    status = candidate_preview.main([
        "--project-dir", str(project),
        "--data-path", str(data),
        "--plan", str(plans[0]),
        "--plan", str(plans[1]),
    ])

    assert status == 1
    assert not (project / "08_dry_run" / "candidate_preview.json").exists()


def test_preview_requires_two_to_four_plan_arguments(tmp_path):
    project = tmp_path / "research"
    project.mkdir()
    data = _write_data(tmp_path / "synthetic.csv")

    status = candidate_preview.main([
        "--project-dir", str(project),
        "--data-path", str(data),
    ])

    assert status == 1
    assert not (project / "08_dry_run" / "candidate_preview.json").exists()


def test_preview_keeps_unsupported_plan_row_and_prints_markdown_columns(tmp_path, capsys):
    project = tmp_path / "research"
    project.mkdir()
    data = _write_data(tmp_path / "synthetic.csv")
    supported = _write_plan(tmp_path / "supported.json", "Descriptive plan")
    unsupported = _write_plan(tmp_path / "unsupported.json", "Unsupported plan", custom_code="x")

    status = candidate_preview.main([
        "--project-dir", str(project),
        "--data-path", str(data),
        "--plan", str(supported),
        "--plan", str(unsupported),
    ])

    output = capsys.readouterr().out
    assert status == 0
    assert "NOT REAL DATA — PREVIEW" in output
    assert "| label | estimand/measure | estimate | 95% CI | N analysed | execution support | note |" in output
    assert "Descriptive plan" in output
    assert "Unsupported plan" in output

    payload = json.loads((project / "08_dry_run" / "candidate_preview.json").read_text(encoding="utf-8"))
    assert payload["watermark"] == "NOT REAL DATA — PREVIEW"
    assert len(payload["rows"]) == 2
    assert payload["rows"][0]["execution_support"] == "supported"
    assert payload["rows"][1]["execution_support"].startswith("unsupported:")
    assert payload["rows"][0]["label"] == "Descriptive plan"
