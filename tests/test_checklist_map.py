"""checklist_map.py — design-aware reporting candidate screen (not certification).

Pins guideline selection (incl. the RECORD auto-pull and its false-positive fix)
and conservative section/content evidence. Automated output is
candidate/manual_review, never certification.
"""

from __future__ import annotations

import json

import checklist_map as cm


def _status(report, item_id):
    return {i["id"]: i["status"] for g in report["guidelines"] for i in g["items"]}[item_id]


def test_cohort_selects_strobe():
    assert cm.select_guidelines("cohort", "plain text", False) == ["strobe"]


def test_prediction_selects_tripod_ai_not_legacy_as_primary():
    names = cm.select_guidelines("prediction", "a prediction model", False)
    assert names == ["tripod_ai"]


def test_record_autopull_on_emr_wording():
    names = cm.select_guidelines("cohort", "cohort built from electronic health record data", False)
    assert names == ["strobe", "record"]


def test_record_not_pulled_by_the_word_claims():
    # Regression: "numeric claims" (assertions) must NOT pull in RECORD.
    names = cm.select_guidelines("cohort", "all numeric claims reference the output tables", False)
    assert names == ["strobe"]


def test_forced_routinely_collected_flag():
    assert cm.select_guidelines("cohort", "no data-source wording", True) == ["strobe", "record"]


def test_item_candidate_by_section_content():
    report = cm.screen("## Methods\nAdjusted via multivariable Cox regression with IPTW.", ["strobe"])
    assert _status(report, "STROBE-12a") == "candidate"
    assert report["verdict"] == "candidate_manual_review"
    assert report["not_certification"] is True


def test_global_keyword_does_not_cover_title_item():
    """'cohort' in Methods must not satisfy STROBE-1a (title/abstract)."""
    ms = "## Methods\nThis cohort used routinely collected billing files.\n"
    report = cm.screen(ms, ["strobe"])
    assert _status(report, "STROBE-1a") == "missing"


def test_required_item_missing_is_reported():
    report = cm.screen("# Title only\n", ["strobe"])
    assert "STROBE-12a" in report["summary"]["required_missing"]
    assert report["summary"]["missing"] > 0


def test_section_heading_without_content_is_missing():
    report = cm.screen("## Methods\nWe did some things.", ["strobe"])
    # STROBE-12a: Methods exists but no stats content → missing, not coverage.
    assert _status(report, "STROBE-12a") == "missing"


def test_empty_limitations_heading_is_not_coverage():
    ms = "## Discussion\n\n## Limitations\n"
    report = cm.screen(ms, ["strobe"])
    assert _status(report, "STROBE-19") == "missing"


def test_limitations_body_can_be_candidate():
    ms = (
        "## Discussion\n"
        "The main finding is the primary contrast.\n\n"
        "## Limitations\n"
        "Residual confounding remains possible and the direction is unknown.\n"
    )
    report = cm.screen(ms, ["strobe"])
    assert _status(report, "STROBE-19") == "candidate"


def test_auc_is_discrimination_not_calibration():
    ms = (
        "## Methods\n"
        "Discrimination was assessed with the AUC.\n\n"
        "## Results\n"
        "AUC was 0.81 (95% CI 0.78-0.84).\n"
    )
    report = cm.screen(ms, ["tripod_ai", "tripod"])
    assert _status(report, "TRIPOD+AI-12e") == "partial"
    assert _status(report, "TRIPOD-16") == "partial"
    assert "TRIPOD+AI-12e" in report["summary"]["required_missing"]
    assert "TRIPOD-16" in report["summary"]["required_missing"]


def test_discrimination_and_calibration_together_are_candidate():
    ms = (
        "## Methods\n"
        "We assessed discrimination (AUC) and calibration (calibration slope).\n\n"
        "## Results\n"
        "AUC 0.81 (95% CI 0.78-0.84). Calibration slope was 0.98.\n"
    )
    report = cm.screen(ms, ["tripod_ai", "tripod"])
    assert _status(report, "TRIPOD+AI-12e") == "candidate"
    assert _status(report, "TRIPOD-16") == "candidate"


def test_anchor_comments_do_not_count_as_coverage():
    # A section with only a REPORTING anchor comment (no authored prose) must be
    # missing, not candidate — else an unfilled template scores as reported.
    ms = "## Methods\n<!-- REPORTING: STROBE-12a adjusted multivariable regression propensity -->\n"
    report = cm.screen(ms, ["strobe"])
    assert _status(report, "STROBE-12a") != "candidate"
    assert _status(report, "STROBE-12a") != "covered"


def test_blank_template_is_not_fully_covered(references_dir):
    template = (references_dir.parent / "templates" / "manuscript-template.md").read_text(encoding="utf-8")
    report = cm.screen(template, ["strobe"])
    assert report["summary"]["required_missing"], "blank template should have required gaps"
    assert report["verdict"] == "candidate_manual_review"


def test_citation_only_has_no_full_compliance():
    ms = (
        "# Notes\n"
        "Smith et al. PMID:38812345 doi:10.1001/jama.2024.1234.\n"
        "EQUATOR STROBE RECORD TRIPOD+AI were cited.\n"
    )
    report = cm.screen(ms, ["strobe", "record"])
    assert report["summary"]["required_missing"]
    assert _status(report, "STROBE-12a") == "missing"
    assert _status(report, "STROBE-19") == "missing"
    assert report["verdict"] == "candidate_manual_review"
    assert report["summary"]["adequacy"] == "not_assessed"


def test_realistic_positive_methods_content():
    ms = (
        "# Retrospective cohort study of macrolides\n\n"
        "## Abstract\n"
        "Background. Methods. Results. Conclusion.\n\n"
        "## Methods\n"
        "Study design was a retrospective cohort. Setting was 12 hospitals from 2019-2022.\n"
        "Eligibility used inclusion and exclusion criteria for selection of participants.\n"
        "The outcome, exposure, and confounders were defined. Data sources and measurement "
        "are described. We addressed confounding by indication. Missing data were handled "
        "with multiple imputation. Sensitivity analyses used an alternative definition.\n"
        "Adjusted multivariable Cox regression with IPTW was the primary model.\n\n"
        "## Results\n"
        "Of those eligible, 4000 were included and 200 excluded. Baseline characteristics "
        "are in Table 1. There were 320 events. Crude and adjusted estimates with 95% CI "
        "are reported.\n\n"
        "## Discussion\n"
        "The main finding matches the objective. Residual confounding is a limitation. "
        "Interpretation should be cautious.\n"
    )
    report = cm.screen(ms, ["strobe"])
    assert _status(report, "STROBE-1a") == "candidate"
    assert _status(report, "STROBE-12a") == "candidate"
    assert _status(report, "STROBE-16a") == "candidate"
    assert _status(report, "STROBE-19") == "candidate"
    assert report["not_certification"] is True
    assert report["summary"]["adequacy"] == "not_assessed"


def test_official_strobe_and_record_ids_present():
    strobe = cm._load_checklist("strobe")
    record = cm._load_checklist("record")
    tripod = cm._load_checklist("tripod")
    tripod_ai = cm._load_checklist("tripod_ai")
    strobe_ids = {i["id"] for i in strobe["items"]}
    record_ids = {i["id"] for i in record["items"]}
    for item_id in (
        "STROBE-1a", "STROBE-6b", "STROBE-12a", "STROBE-13c", "STROBE-14c",
        "STROBE-16b", "STROBE-22",
    ):
        assert item_id in strobe_ids
    assert strobe["extraction_status"] == "complete"
    for item_id in (
        "RECORD-1.1", "RECORD-6.1", "RECORD-7.1", "RECORD-12.1", "RECORD-13.1",
        "RECORD-19.1", "RECORD-22.1",
    ):
        assert item_id in record_ids
    assert "RECORD-R1" not in record_ids
    assert record["extraction_status"] == "complete"
    assert tripod.get("legacy") is True
    assert tripod["superseded_by"] == "TRIPOD+AI"
    ai_ids = {i["id"] for i in tripod_ai["items"]}
    assert "TRIPOD+AI-12e" in ai_ids
    assert "TRIPOD+AI-23a" in ai_ids
    assert tripod_ai["extraction_status"] == "complete"


def test_cli_exit2_when_required_missing(run_script, tmp_path):
    ms = tmp_path / "m.md"
    ms.write_text("# Title\nempty manuscript", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = run_script("checklist_map.py", "--design", "cohort", "--manuscript", str(ms), "--output", str(out))
    assert proc.returncode == 2
    assert "REQUIRED" in proc.stdout
    assert "NOT certification" in proc.stdout
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["verdict"] == "candidate_manual_review"
    assert payload["not_certification"] is True


def test_prediction_cli_uses_tripod_ai(run_script, tmp_path):
    ms = tmp_path / "m.md"
    ms.write_text("# Prediction model\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = run_script("checklist_map.py", "--design", "prediction", "--manuscript", str(ms), "--output", str(out))
    assert proc.returncode == 2
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["guidelines_applied"] == ["TRIPOD+AI"]
