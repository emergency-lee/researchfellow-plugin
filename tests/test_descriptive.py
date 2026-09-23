from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pandas as pd
import pytest
from statsmodels.stats.proportion import proportion_confint

import analysis_contract as ac
import analysis_runner as ar
import descriptive


def _run(tmp_path: Path, rows, plan, source="rehearsal"):
    data_path = tmp_path / "descriptive.csv"
    pd.DataFrame(rows).to_csv(data_path, index=False)
    plan_path = tmp_path / "analysis-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    return ar._execute_mode(
        source=source,
        project_dir=str(tmp_path),
        data_path=str(data_path),
        sap_version="v0.8",
        plan_path=str(plan_path),
        output_dir=str(tmp_path / "out"),
        watermark="NOT REAL DATA — REHEARSAL ONLY" if source == "rehearsal" else None,
    )


def _prop_rows(n0=10, e0=2, n1=10, e1=6):
    return ([{"event": int(i < e0), "group": 0} for i in range(n0)]
            + [{"event": int(i < e1), "group": 1} for i in range(n1)])


def _prop_plan(**extra):
    return {
        "engine": "python", "primary_method": "proportion_difference",
        "outcome": "event", "group": "group", **extra,
    }


def test_proportion_difference_hand_fixture_and_independent_wilson_newcombe_recomputation(tmp_path):
    result = _run(tmp_path, _prop_rows(), _prop_plan(group_labels={"0": "control", "1": "treated"}))
    cells = result["result_cells"]
    p0, p1 = 2 / 10, 6 / 10
    lo0, hi0 = proportion_confint(2, 10, method="wilson")
    lo1, hi1 = proportion_confint(6, 10, method="wilson")
    rd = p1 - p0
    # Independent re-derivation of Newcombe 1998 method 10 from Wilson bounds.
    rd_low = rd - math.sqrt((p1 - lo1) ** 2 + (hi0 - p0) ** 2)
    rd_high = rd + math.sqrt((hi1 - p1) ** 2 + (p0 - lo0) ** 2)
    assert cells["p_group0"]["value"] == pytest.approx(1 / 5)
    assert cells["p_group1"]["value"] == pytest.approx(3 / 5)
    assert cells["p_group0"]["ci_low"] == pytest.approx(lo0)
    assert cells["p_group0"]["ci_high"] == pytest.approx(hi0)
    assert cells["primary"]["value"] == pytest.approx(2 / 5)
    assert cells["primary"]["ci_low"] == pytest.approx(rd_low)
    assert cells["primary"]["ci_high"] == pytest.approx(rd_high)
    assert cells["rr"]["value"] == pytest.approx(3.0)
    assert "primary" in cells
    assert cells["n_total"]["value"] == 20
    assert result["analysis_spec"]["primary_method"] == "proportion_difference"


def test_proportion_difference_zero_event_cell_omits_rr_with_not_estimable_note(tmp_path):
    result = _run(tmp_path, _prop_rows(e0=0, e1=4), _prop_plan())
    assert "rr" not in result["result_cells"]
    assert result["not_estimable"]["rr"].startswith("not_estimable")


def test_complete_case_reports_original_analyzed_and_excluded_n(tmp_path):
    rows = _prop_rows()
    rows.append({"event": None, "group": 0})
    result = _run(tmp_path, rows, _prop_plan(missing_data="complete_case"))
    cells = result["result_cells"]
    assert cells["n_total"]["value"] == 21
    assert cells["n_analyzed"]["value"] == 20
    assert cells["n_excluded"]["value"] == 1
    assert result["provenance"]["n_analyzed"] == 20


def _standard_rows():
    rows = []
    for group, strata, n, events in (
        (0, "A", 10, 2), (0, "B", 10, 8),
        (1, "A", 10, 5), (1, "B", 10, 9),
    ):
        rows.extend({"event": int(i < events), "group": group, "stratum": strata} for i in range(n))
    return rows


def _standard_plan(standard="pooled"):
    return {
        "engine": "python", "primary_method": "direct_standardization",
        "outcome": "event", "group": "group", "strata": ["stratum"], "standard": standard,
    }


def test_direct_standardization_pooled_exact_rates_and_wald_interval(tmp_path):
    result = _run(tmp_path, _standard_rows(), _standard_plan())
    cells = result["result_cells"]
    assert cells["std_p_0"]["value"] == pytest.approx(1 / 2)
    assert cells["std_p_1"]["value"] == pytest.approx(7 / 10)
    assert cells["primary"]["value"] == pytest.approx(1 / 5)
    expected_se = math.sqrt((8 / 1000) + (85 / 10000))
    assert cells["primary"]["ci_low"] == pytest.approx(0.2 - 1.959963984540054 * expected_se)
    assert cells["primary"]["ci_high"] == pytest.approx(0.2 + 1.959963984540054 * expected_se)


def test_direct_standardization_custom_weights_and_empty_stratum_refusal(tmp_path):
    custom = _run(tmp_path, _standard_rows(), _standard_plan({"weights": {"A": 0.75, "B": 0.25}}))
    assert custom["result_cells"]["std_p_0"]["value"] == pytest.approx(0.35)
    assert custom["result_cells"]["std_p_1"]["value"] == pytest.approx(0.6)
    assert custom["result_cells"]["primary"]["value"] == pytest.approx(0.25)

    one_group_stratum = _standard_rows() + [{"event": 0, "group": 0, "stratum": "C"}]
    with pytest.raises(ac.AnalysisContractError, match="empty_stratum"):
        descriptive.estimate(
            pd.DataFrame(one_group_stratum), method="direct_standardization",
            outcome="event", group="group", strata=["stratum"], standard="pooled",
        )


def test_kitagawa_exact_components_identity_and_no_confidence_interval(tmp_path):
    rows = []
    for group, stratum, n, events in (
        (0, "A", 2, 1), (0, "B", 2, 0),
        (1, "A", 3, 3), (1, "B", 1, 1),
    ):
        rows.extend({"event": int(i < events), "group": group, "stratum": stratum} for i in range(n))
    plan = {
        "engine": "python", "primary_method": "kitagawa_decomposition",
        "outcome": "event", "group": "group", "strata": ["stratum"],
    }
    result = _run(tmp_path, rows, plan)
    cells = result["result_cells"]
    assert cells["primary"]["value"] == pytest.approx(3 / 4)
    assert cells["rate_component"]["value"] == pytest.approx(11 / 16)
    assert cells["composition_component"]["value"] == pytest.approx(1 / 16)
    assert abs(cells["rate_component"]["value"] + cells["composition_component"]["value"] - cells["primary"]["value"]) <= 1e-12
    assert "ci_low" not in cells["primary"]
    assert result["ci_available"] is False
    assert result["ci_reason"] == "descriptive_decomposition"


def test_kitagawa_empty_stratum_is_reported_instead_of_silently_dropped(tmp_path):
    rows = _standard_rows() + [{"event": 1, "group": 1, "stratum": "C"}]
    plan = {
        "engine": "python", "primary_method": "kitagawa_decomposition",
        "outcome": "event", "group": "group", "strata": ["stratum"],
    }
    with pytest.raises(ac.AnalysisContractError, match="empty_stratum"):
        descriptive.estimate(
            pd.DataFrame(rows), method="kitagawa_decomposition",
            outcome="event", group="group", strata=["stratum"],
        )


@pytest.mark.parametrize(
    "extra, message",
    [
        ({"covariates": ["age"], "confounding_strategy": "multivariable"}, "covariates"),
        ({"cluster_var": "site"}, "cluster"),
        ({"weights": {"w": 1}}, "weights"),
        ({"weighting": {"method": "iptw"}}, "weights"),
        ({"imputation": "mice"}, "imputation"),
    ],
)
def test_descriptive_methods_reject_unsupported_adjustment_options(extra, message):
    with pytest.raises(ac.AnalysisContractError, match=message):
        ac.validate_plan(_prop_plan(**extra), purpose="execute")


@pytest.mark.parametrize("source", ["synthetic", "rehearsal"])
def test_descriptive_methods_are_wired_through_runner_modes(tmp_path, source):
    result = _run(tmp_path, _prop_rows(), _prop_plan(), source=source)
    assert result["execution_status"] == "complete"
    assert result["result_cells"]["primary"]["value"] == pytest.approx(0.4)


def test_real_cli_executes_descriptive_plan_and_writes_primary_cell(tmp_path, monkeypatch):
    project = tmp_path / "research"
    (project / ".system").mkdir(parents=True)
    (project / "09_data_qc").mkdir()
    (project / ".system" / "state.json").write_text(
        json.dumps({"schema_version": 3, "data_class": "real"}), encoding="utf-8",
    )
    (project / "09_data_qc" / "qc-report.json").write_text('{"has_critical": false}', encoding="utf-8")
    data_path = tmp_path / "real.csv"
    pd.DataFrame(_prop_rows()).to_csv(data_path, index=False)
    plan_path = tmp_path / "analysis-plan.json"
    plan_path.write_text(json.dumps(_prop_plan()), encoding="utf-8")
    monkeypatch.setattr(ar, "check_real_data_gates", lambda state, project_dir: (True, []))
    monkeypatch.setattr(sys, "argv", [
        "analysis_runner.py", "--mode", "real", "--project-dir", str(project),
        "--data-path", str(data_path), "--plan-path", str(plan_path),
    ])

    ar.main()
    results_path = project / "10_analysis" / "real_results" / "results.json"
    result = json.loads(results_path.read_text(encoding="utf-8"))
    assert result["data_class"] == "real"
    assert result["result_cells"]["primary"]["value"] == pytest.approx(0.4)
