"""Plan-driven analysis contract: adjustment, provenance, integrity, dispatch."""

from __future__ import annotations

import csv
import json
import os
import sys
import types
from pathlib import Path

import pytest

import analysis_contract as ac
import analysis_runner as ar

from conftest import requires_stats_stack

RUNNER = "analysis_runner.py"
CRUDE_OR = (18 / 82) / (82 / 18)  # 0.0481856038...
PHI = "SECRET_PHI_VALUE_SHOULD_NOT_ECHO"


def _simpson_rows(*, unused: bool = False):
    rows = []
    specs = [
        (1, 0, 90, 9),   # exposed young
        (1, 1, 10, 9),   # exposed old
        (0, 0, 10, 1),   # unexposed young
        (0, 1, 90, 81),  # unexposed old
    ]
    noise = 0
    for exposed, age, n, events in specs:
        for i in range(n):
            row = {"exposed": exposed, "event": 1 if i < events else 0, "age": age}
            if unused:
                row["noise"] = noise
                noise += 1
            rows.append(row)
    return rows


def _write_csv(path: Path, rows):
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _plan(method="logistic", covariates=None, strategy=None, **extra):
    spec = {
        "primary_method": method,
        "confounding_strategy": strategy if strategy is not None else ("multivariable" if covariates else "none"),
        "covariates": list(covariates or []),
        "missing_data": extra.pop("missing_data", "error"),
        "estimand": extra.pop("estimand", {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"}),
    }
    spec.update(extra)
    return spec


def _oracle_logistic(rows, covariates):
    import pandas as pd
    import statsmodels.api as sm
    df = pd.DataFrame(rows)
    cols = ["exposed", *covariates]
    x = sm.add_constant(df[cols].astype(float), has_constant="add")
    fit = sm.Logit(df["event"].astype(float), x).fit(disp=0)
    beta = float(fit.params["exposed"])
    lo, hi = [float(v) for v in fit.conf_int().loc["exposed"].tolist()]
    return {
        "or": float(__import__("math").exp(beta)),
        "ci": [float(__import__("math").exp(lo)), float(__import__("math").exp(hi))],
        "coef": beta,
    }


@requires_stats_stack
def test_age_adjusted_or_is_one_against_statsmodels_oracle(tmp_path):
    rows = _simpson_rows(unused=True)
    csv_path = _write_csv(tmp_path / "cohort.csv", rows)
    plan = _plan(covariates=["age"])
    spec = ac.validate_plan(plan, purpose="execute")
    import pandas as pd
    df = pd.read_csv(csv_path)
    counts = ar._counts_from_df(df)
    result = ac.execute_analysis(
        source="rehearsal",
        sap_version="v0.1",
        spec=spec,
        plan=plan,
        individual_df=df,
        counts=counts,
        data_path=str(csv_path),
        plan_path=None,
        output_dir=str(tmp_path),
        effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
        watermark="NOT REAL DATA — REHEARSAL ONLY",
    )
    glm = result["model_fits"]["glm_binomial"]
    oracle = _oracle_logistic(rows, ["age"])
    crude = ar.compute_effects({
        "exposed": 100, "unexposed": 100,
        "events_exposed": 18, "events_unexposed": 82,
    })
    assert crude["odds_ratio"] == pytest.approx(CRUDE_OR, rel=1e-6)
    assert glm["odds_ratio"] == pytest.approx(1.0, abs=1e-8)
    assert glm["odds_ratio"] == pytest.approx(oracle["or"], rel=1e-8, abs=1e-10)
    assert glm["or_ci95"][0] == pytest.approx(oracle["ci"][0], rel=1e-8, abs=1e-10)
    assert glm["or_ci95"][1] == pytest.approx(oracle["ci"][1], rel=1e-8, abs=1e-10)
    assert glm["or_ci95"][0] != pytest.approx(result["model_summary"]["odds_ratio"], rel=1e-3)
    cells = result["result_cells"]
    assert cells["primary_estimate"]["value"] == pytest.approx(1.0, abs=1e-8)
    assert cells["primary_ci_lower"]["value"] == pytest.approx(oracle["ci"][0], rel=1e-8, abs=1e-10)
    assert cells["n_total"]["value"] == 200
    assert cells["n_total"]["label"] == "original input rows"
    assert cells["n_analyzed"]["value"] == 200
    assert result["provenance"]["independence"] == "independence_assumed/not_verified"
    assert os.path.isabs(result["provenance"]["data_path"])
    assert os.path.isfile(result["provenance"]["data_path"])
    assert result["analysis_spec"]["covariates"] == ["age"]
    assert "cox" not in result["model_fits"]
    assert result["execution_status"] == "complete"
    assert result["results_sha256"] == ac.sha256_text(
        ac.canonical_dumps({k: v for k, v in result.items() if k != "results_sha256"})
    )


@requires_stats_stack
def test_unused_numeric_column_does_not_change_adjusted_or(tmp_path):
    rows_unused = _simpson_rows(unused=True)
    rows_clean = _simpson_rows(unused=False)
    import pandas as pd
    plan = _plan(covariates=["age"])
    spec = ac.validate_plan(plan, purpose="execute")

    def run(rows, name):
        path = _write_csv(tmp_path / name, rows)
        df = pd.read_csv(path)
        return ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=dict(spec), plan=plan,
            individual_df=df, counts=ar._counts_from_df(df), data_path=str(path),
            plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )

    a = run(rows_unused, "with_noise.csv")
    b = run(rows_clean, "no_noise.csv")
    assert a["model_fits"]["glm_binomial"]["odds_ratio"] == pytest.approx(
        b["model_fits"]["glm_binomial"]["odds_ratio"], rel=1e-12, abs=1e-12
    )
    assert a["model_fits"]["glm_binomial"]["or_ci95"] == pytest.approx(
        b["model_fits"]["glm_binomial"]["or_ci95"], rel=1e-12, abs=1e-12
    )
    oracle = _oracle_logistic(rows_clean, ["age"])
    assert a["model_fits"]["glm_binomial"]["odds_ratio"] == pytest.approx(oracle["or"], rel=1e-8, abs=1e-10)


@requires_stats_stack
def test_cox_uses_explicit_columns_only(tmp_path):
    rows = []
    for i in range(80):
        rows.append({
            "exposed": int(i < 40),
            "event": int(i % 3 == 0),
            "time": 10 + (i % 7),
            "age": i % 5,
            "noise": i * 3.1,
        })
    import pandas as pd
    path = _write_csv(tmp_path / "surv.csv", rows)
    plan = _plan(
        method="cox_ph",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "time_var": "time", "measure": "HR"},
    )
    spec = ac.validate_plan(plan, purpose="execute")
    df = pd.read_csv(path)
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=df, counts=ar._counts_from_df(df), data_path=str(path),
        plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
    )
    from lifelines import CoxPHFitter
    oracle_df = df[["time", "event", "exposed", "age"]].copy()
    cph = CoxPHFitter()
    cph.fit(oracle_df, duration_col="time", event_col="event")
    row = cph.summary.loc["exposed"]
    fit = result["model_fits"]["cox"]
    assert "glm_binomial" not in result["model_fits"]
    assert fit["hazard_ratio"] == pytest.approx(float(row["exp(coef)"]), rel=1e-8, abs=1e-10)
    assert fit["adjusted_for"] == ["age"]
    noisy = CoxPHFitter()
    noisy.fit(df[["time", "event", "exposed", "age", "noise"]], duration_col="time", event_col="event")
    assert "noise" in noisy.summary.index
    assert "noise" not in fit["adjusted_for"]


def test_r_api_dispatch_contract_via_stub(tmp_path, monkeypatch):
    fake = types.ModuleType("r_backend")
    calls = {}

    def run_r_analysis(plan, data_path, output_dir):
        calls["plan"] = plan
        calls["data_path"] = data_path
        calls["output_dir"] = output_dir
        return {
            "status": "ok",
            "estimate": 1.25,
            "ci_lower": 1.05,
            "ci_upper": 1.49,
            "effect_measure": "OR",
            "n": 200,
            "events": 40,
            "diagnostics": {
                "positivity": "ok",
                "n_original": 210,
                "n_analyzed": 200,
                "n_excluded_missing": 10,
            },
        }

    fake.run_r_analysis = run_r_analysis
    fake.validate_plan = lambda plan: plan
    fake.emit_r_script = lambda plan: "# stub R from B\n"
    monkeypatch.setitem(sys.modules, "r_backend", fake)

    plan = _plan(engine="r", covariates=["age"])
    spec = ac.validate_plan(plan, purpose="execute")
    rows = _simpson_rows()
    path = _write_csv(tmp_path / "data.csv", rows)
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=None, counts={"exposed": 100, "unexposed": 100, "events_exposed": 18, "events_unexposed": 82},
        data_path=str(path), plan_path=None, output_dir=str(tmp_path / "out"),
        effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
    )
    assert calls["data_path"] == str(path)
    assert result["model_fits"]["glm_binomial"]["estimate"] == pytest.approx(1.25)
    assert result["result_cells"]["primary_estimate"]["value"] == pytest.approx(1.25)
    assert result["analysis_spec"]["engine"] == "r"
    assert result["execution_status"] == "complete"
    assert result["provenance"]["n_original"] == 210
    assert result["provenance"]["n_analyzed"] == 200
    assert result["provenance"]["n_excluded"] == 10
    assert result["provenance"]["n_original"] != result["provenance"]["n_analyzed"]
    assert result["result_cells"]["n_total"]["value"] == 210
    assert result["result_cells"]["n_analyzed"]["value"] == 200
    assert result["result_cells"]["n_excluded"]["value"] == 10
    assert os.path.isabs(result["provenance"]["data_path"])
    assert ac.emit_script_via_backend_or_none(plan) == "# stub R from B\n"


@requires_stats_stack
def test_unknown_combo_fails_without_overwriting_prior_results(tmp_path, run_script):
    csv_path = _write_csv(tmp_path / "cohort.csv", _simpson_rows())
    good_plan = tmp_path / "good.json"
    good_plan.write_text(json.dumps(_plan(covariates=["age"])), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(csv_path), "--plan-path", str(good_plan),
    )
    assert proc.returncode == 0, proc.stderr
    out = tmp_path / "rehearsal" / "analysis" / "results.json"
    prior = out.read_text(encoding="utf-8")
    prior_obj = json.loads(prior)
    assert prior_obj["model_fits"]["glm_binomial"]["odds_ratio"] == pytest.approx(1.0, abs=1e-6)

    bad_plan = tmp_path / "bad.json"
    bad_plan.write_text(json.dumps(_plan(
        method="fine_gray",
        strategy="iptw",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "time_var": "time", "measure": "HR"},
    )), encoding="utf-8")
    proc2 = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(csv_path), "--plan-path", str(bad_plan),
    )
    assert proc2.returncode == 1
    assert "unsupported" in proc2.stderr.lower()
    assert out.read_text(encoding="utf-8") == prior


def test_invalid_value_does_not_echo_phi(tmp_path, run_script):
    path = tmp_path / "dirty.csv"
    path.write_text(f"exposed,event\n1,0\n{PHI},1\n0,0\n", encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan()), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(path), "--plan-path", str(plan),
    )
    assert proc.returncode == 1
    assert PHI not in proc.stderr
    assert PHI not in proc.stdout
    assert not (tmp_path / "rehearsal" / "analysis" / "results.json").exists()


def test_plan_driven_real_still_requires_gates(tmp_path, run_script, fixtures_dir):
    rows = _simpson_rows()
    csv_path = _write_csv(tmp_path / "data.csv", rows)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan(covariates=["age"])), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "real", "--project-dir", str(tmp_path),
        "--data-path", str(csv_path), "--plan-path", str(plan),
    )
    assert proc.returncode == 1
    assert "no gate approval record" in proc.stderr.lower()
    assert not (tmp_path / "analysis" / "real" / "results.json").exists()


@requires_stats_stack
def test_plan_driven_rehearsal_skips_gates_and_stays_in_tree(tmp_path, run_script):
    csv_path = _write_csv(tmp_path / "data.csv", _simpson_rows())
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan(covariates=["age"])), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path / ".research"),
        "--data-path", str(csv_path), "--plan-path", str(plan),
    )
    assert proc.returncode == 0, proc.stderr
    out = tmp_path / ".research" / "rehearsal" / "analysis" / "results.json"
    assert out.exists()
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["source"] == "rehearsal"
    assert payload["watermark"].startswith("NOT REAL DATA")
    assert payload["model_fits"]["glm_binomial"]["odds_ratio"] == pytest.approx(1.0, abs=1e-6)
    assert not (tmp_path / ".research" / "analysis" / "real").exists()


def test_count_only_rejects_covariates_and_labels_unadjusted(tmp_path, run_script):
    data = tmp_path / "counts.json"
    data.write_text(json.dumps({
        "exposed": 100, "unexposed": 100,
        "events_exposed": 18, "events_unexposed": 82,
    }), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_plan(method="logistic", covariates=["age"])), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(data), "--plan-path", str(bad),
    )
    assert proc.returncode == 1
    assert "count-only" in proc.stderr.lower() or "covariat" in proc.stderr.lower()

    good = tmp_path / "good.json"
    good.write_text(json.dumps(_plan(method="aggregate")), encoding="utf-8")
    proc2 = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(data), "--plan-path", str(good),
    )
    assert proc2.returncode == 0, proc2.stderr
    payload = json.loads((tmp_path / "rehearsal" / "analysis" / "results.json").read_text())
    glm = payload["model_fits"]["glm_binomial"]
    assert glm["status"] == "aggregate_only"
    assert glm["odds_ratio"] == pytest.approx(CRUDE_OR, rel=1e-6)
    assert payload["provenance"]["adjustment"] == "none"
    assert "count_only" in (payload["provenance"].get("route") or "")
    assert glm.get("p_value_available") is False


def test_aggregate_invalid_counts_fail(tmp_path, run_script):
    data = tmp_path / "bad_counts.json"
    data.write_text(json.dumps({
        "exposed": 10, "unexposed": 10,
        "events_exposed": 12, "events_unexposed": 3,
    }), encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan(method="aggregate")), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(data), "--plan-path", str(plan),
    )
    assert proc.returncode == 1
    assert "invalid" in proc.stderr.lower()
    assert not (tmp_path / "rehearsal" / "analysis" / "results.json").exists()


def test_unknown_execution_option_fails(tmp_path, run_script):
    csv_path = _write_csv(tmp_path / "data.csv", _simpson_rows())
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({**_plan(), "formula": "event ~ exposed + age"}), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(csv_path), "--plan-path", str(plan),
    )
    assert proc.returncode == 1
    assert "formula" in proc.stderr.lower() or "unsupported" in proc.stderr.lower() or "unknown" in proc.stderr.lower()


def test_string_no_is_not_silently_an_event(tmp_path, run_script):
    path = tmp_path / "tokens.csv"
    lines = ["exposed,event"]
    lines += ["yes,no"] * 40 + ["yes,yes"] * 20 + ["no,yes"] * 10 + ["no,no"] * 50
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan()), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "rehearsal", "--project-dir", str(tmp_path),
        "--data-path", str(path), "--plan-path", str(plan),
    )
    out = tmp_path / "rehearsal" / "analysis" / "results.json"
    try:
        from binary_values import parse_binary
    except ImportError:
        assert proc.returncode == 1
        assert not out.exists()
        assert "yes" not in proc.stderr
        assert "no" not in proc.stderr.split("binary")[0] if "binary" in proc.stderr else "yes" not in proc.stderr
        return
    assert parse_binary("no") == 0
    assert parse_binary("yes") == 1
    assert parse_binary(float("nan")) is None
    if proc.returncode != 0:
        pytest.fail(f"C parser is present but analysis failed: {proc.stderr}")
    payload = json.loads(out.read_text(encoding="utf-8"))
    table = payload["table1"]
    assert table["events_exposed"] == 20
    assert table["events_unexposed"] == 10
    assert table["total"] == 120


@requires_stats_stack
def test_complete_case_reports_original_analyzed_excluded(tmp_path):
    import pandas as pd
    rows = _simpson_rows()
    rows[0]["age"] = None
    rows[1]["age"] = None
    df = pd.DataFrame(rows)
    path = tmp_path / "miss.csv"
    df.to_csv(path, index=False)
    plan = _plan(covariates=["age"], missing_data="complete_case")
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=pd.read_csv(path), counts={"total": 200},
        data_path=str(path), plan_path=None, output_dir=str(tmp_path),
        effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
    )
    prov = result["provenance"]
    assert prov["n_original"] == 200
    assert prov["n_excluded"] == 2
    assert prov["n_analyzed"] == 198
    assert result["result_cells"]["n_total"]["value"] == 200
    assert result["result_cells"]["n_total"]["unit"] == "rows"
    assert result["result_cells"]["n_analyzed"]["value"] == 198
    assert result["result_cells"]["n_excluded"]["value"] == 2


@requires_stats_stack
def test_missing_without_policy_is_error(tmp_path):
    import pandas as pd
    rows = _simpson_rows()
    rows[0]["age"] = None
    df = pd.DataFrame(rows)
    path = tmp_path / "miss.csv"
    df.to_csv(path, index=False)
    plan = _plan(covariates=["age"], missing_data="error")
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="missing"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=pd.read_csv(path), counts={"total": 200},
            data_path=str(path), plan_path=None, output_dir=str(tmp_path),
            effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_duplicate_id_var_fails_as_unsupported_dependence(tmp_path):
    import pandas as pd
    rows = _simpson_rows()
    for i, row in enumerate(rows):
        row["pid"] = i
    rows[7]["pid"] = rows[3]["pid"]
    path = _write_csv(tmp_path / "dup.csv", rows)
    plan = _plan(covariates=["age"], id_var="pid")
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="dependence"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=pd.read_csv(path), counts={"total": 200},
            data_path=str(path), plan_path=None, output_dir=str(tmp_path),
            effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_missing_id_var_fails_as_invalid_ids(tmp_path):
    import pandas as pd
    rows = _simpson_rows()
    for i, row in enumerate(rows):
        row["pid"] = i
    rows[2]["pid"] = None
    df = pd.DataFrame(rows)
    path = tmp_path / "missid.csv"
    df.to_csv(path, index=False)
    plan = _plan(covariates=["age"], id_var="pid")
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="invalid IDs"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=pd.read_csv(path), counts={"total": 200},
            data_path=str(path), plan_path=None, output_dir=str(tmp_path),
            effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_unique_id_var_records_verified_independence(tmp_path):
    import pandas as pd
    rows = _simpson_rows()
    for i, row in enumerate(rows):
        row["pid"] = i
    path = _write_csv(tmp_path / "ids.csv", rows)
    plan_path = tmp_path / "plan.json"
    plan = _plan(covariates=["age"], id_var="pid")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=pd.read_csv(path), counts={"total": 200},
        data_path=str(path), plan_path=str(plan_path), output_dir=str(tmp_path),
        effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
    )
    assert result["provenance"]["independence"] == "unique_id_var"
    assert result["analysis_spec"]["id_var"] == "pid"
    assert result["provenance"]["plan_sha256"] == ac.sha256_file(str(plan_path))
    assert os.path.isabs(result["provenance"]["plan_path"])


def test_real_rejects_test_mode_before_any_fit(tmp_path, monkeypatch):
    called = []
    fake = types.ModuleType("r_backend")
    fake.validate_plan = lambda plan: called.append("validate") or plan
    fake.run_r_analysis = lambda *a, **k: called.append("fit") or {
        "status": "ok", "estimate": 1.0, "ci_lower": 0.5, "ci_upper": 2.0,
        "effect_measure": "OR", "n": 10, "events": 1,
        "diagnostics": {"n_original": 10, "n_analyzed": 10, "n_excluded_missing": 0},
    }
    monkeypatch.setitem(sys.modules, "r_backend", fake)
    path = _write_csv(tmp_path / "d.csv", _simpson_rows())
    for payload in (
        _plan(engine="r", covariates=["age"], test_mode=True),
        _plan(
            engine="r",
            covariates=["age"],
            uncertainty={"method": "glm_wald", "test_mode": True, "seed": 1, "reps": 200},
        ),
    ):
        called.clear()
        spec = ac.validate_plan(payload, purpose="execute")
        with pytest.raises(ac.AnalysisContractError, match="test_mode"):
            ac.execute_analysis(
                source="real", sap_version="v0.1", spec=spec, plan=payload,
                individual_df=None, counts={"total": 200}, data_path=str(path),
                plan_path=None, output_dir=str(tmp_path),
                effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
            )
        assert "fit" not in called


def test_real_cli_test_mode_writes_no_results(tmp_path, run_script, fixtures_dir):
    import shutil
    src = fixtures_dir / "state" / "v2_gates_approved" / "state.json"
    shutil.copy(src, tmp_path / "state.json")
    (tmp_path / "qc-report.json").write_text(json.dumps({"has_critical": False}))
    csv_path = _write_csv(tmp_path / "data.csv", _simpson_rows())
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan(engine="r", covariates=["age"], test_mode=True)), encoding="utf-8")
    proc = run_script(
        RUNNER, "--mode", "real", "--project-dir", str(tmp_path),
        "--data-path", str(csv_path), "--plan-path", str(plan),
    )
    assert proc.returncode == 1
    assert "test_mode" in proc.stderr.lower()
    assert not (tmp_path / "analysis" / "real" / "results.json").exists()


def test_legacy_plan_emitter_routes_to_b_when_installed(monkeypatch):
    fake = types.ModuleType("r_backend")
    fake.emit_r_script = lambda plan: "# B-SAFE-EMITTER\n"
    monkeypatch.setitem(sys.modules, "r_backend", fake)
    text = ar.emit_analysis_script(_plan(method="cox_ph"))
    assert text == "# B-SAFE-EMITTER\n"


@requires_stats_stack
def test_poisson_robust_matches_statsmodels_oracle(tmp_path):
    rows = _simpson_rows()
    import pandas as pd
    import statsmodels.api as sm
    path = _write_csv(tmp_path / "p.csv", rows)
    df = pd.read_csv(path)
    plan = _plan(method="poisson_robust", covariates=["age"], estimand={
        "exposure_var": "exposed", "outcome_var": "event", "measure": "RR",
    })
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=df, counts=ar._counts_from_df(df), data_path=str(path),
        plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
    )
    x = sm.add_constant(df[["exposed", "age"]].astype(float), has_constant="add")
    fitted = sm.GLM(df["event"].astype(float), x, family=sm.families.Poisson()).fit(
        disp=0, cov_type="HC0"
    )
    beta = float(fitted.params["exposed"])
    lo, hi = [float(v) for v in fitted.conf_int().loc["exposed"].tolist()]
    import math
    fit = result["model_fits"]["poisson_robust"]
    assert fit["risk_ratio"] == pytest.approx(math.exp(beta), rel=1e-8, abs=1e-10)
    assert fit["rr_ci95"][0] == pytest.approx(math.exp(lo), rel=1e-8, abs=1e-10)
    assert fit["rr_ci95"][1] == pytest.approx(math.exp(hi), rel=1e-8, abs=1e-10)


@requires_stats_stack
def test_linear_matches_statsmodels_oracle(tmp_path):
    import pandas as pd
    import statsmodels.api as sm
    rows = [{"exposed": int(i < 50), "y": 3.0 + 1.5 * int(i < 50) + 0.1 * (i % 5), "z": float(i % 5)} for i in range(100)]
    path = _write_csv(tmp_path / "lin.csv", rows)
    df = pd.read_csv(path)
    plan = _plan(method="linear", covariates=["z"], estimand={
        "exposure_var": "exposed", "outcome_var": "y", "measure": "MD",
    })
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=df, counts={"total": 100}, data_path=str(path),
        plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
    )
    x = sm.add_constant(df[["exposed", "z"]].astype(float), has_constant="add")
    fitted = sm.OLS(df["y"].astype(float), x).fit()
    fit = result["model_fits"]["linear"]
    lo, hi = [float(v) for v in fitted.conf_int().loc["exposed"].tolist()]
    assert fit["mean_difference"] == pytest.approx(float(fitted.params["exposed"]), rel=1e-10, abs=1e-12)
    assert fit["md_ci95"][0] == pytest.approx(lo, rel=1e-10, abs=1e-12)
    assert fit["md_ci95"][1] == pytest.approx(hi, rel=1e-10, abs=1e-12)


def test_aggregate_rd_and_hr_are_rejected(tmp_path):
    counts = {"exposed": 100, "unexposed": 100, "events_exposed": 18, "events_unexposed": 82}
    for measure in ("RD", "HR"):
        plan = _plan(method="aggregate", estimand={
            "exposure_var": "exposed", "outcome_var": "event", "measure": measure,
        })
        spec = ac.validate_plan(plan, purpose="execute")
        with pytest.raises(ac.AnalysisContractError, match="OR/RR"):
            ac.execute_python(
                spec=spec, individual_df=None, counts=counts,
                effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
            )


def test_python_engine_rejects_seed_and_bootstrap_options():
    with pytest.raises(ac.AnalysisContractError, match="unsupported|not executable"):
        ac.validate_plan(_plan(seed=1), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="unsupported|not executable"):
        ac.validate_plan(_plan(uncertainty={"seed": 1, "reps": 200}), purpose="execute")


def test_python_non_gee_methods_still_reject_cluster_var():
    with pytest.raises(ac.AnalysisContractError, match="clustered"):
        ac.validate_plan(_plan(method="logistic", cluster_var="site"), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="clustered"):
        ac.validate_plan(_plan(method="cox_ph", cluster_var="site", estimand={
            "exposure_var": "exposed", "outcome_var": "event", "time_var": "time", "measure": "HR",
        }), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="clustered"):
        ac.validate_plan(_plan(method="poisson_robust", cluster_var="site", estimand={
            "exposure_var": "exposed", "outcome_var": "event", "measure": "RR",
        }), purpose="execute")
    spec = ac.validate_plan(_plan(
        method="gee_logistic",
        cluster_var="site",
        engine="python",
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
    ), purpose="execute")
    assert spec["primary_method"] == "gee_logistic"
    assert spec["cluster_var"] == "site"


def test_r_omitted_target_is_normalized_from_backend_return():
    logit = ac.validate_plan(_plan(
        engine="r",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
    ), purpose="execute")
    assert logit["estimand"]["target"] == "conditional"
    assert logit["estimand"]["measure"] == "OR"

    firth = ac.validate_plan({
        "primary_method": "firth_logistic",
        "engine": "r",
        "confounding_strategy": "none",
        "covariates": [],
        "missing_data": "error",
        "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
        "sensitivity": [],
    }, purpose="execute")
    assert firth["primary_method"] == "firth_logistic"
    assert firth["estimand"]["target"] == "conditional"
    assert firth["estimand"]["measure"] == "OR"

    gcomp = ac.validate_plan(_plan(
        engine="r",
        strategy="gcomp",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "RD"},
        uncertainty={"method": "bootstrap_iid_refit_nuisance", "reps": 2000, "seed": 1},
    ), purpose="execute")
    assert gcomp["estimand"]["target"] == "ATE"
    assert gcomp["estimand"]["measure"] == "RD"

    overlap = ac.validate_plan(_plan(
        engine="r",
        strategy="overlap",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "RR"},
        uncertainty={"method": "bootstrap_iid_refit_nuisance", "reps": 2000, "seed": 1},
    ), purpose="execute")
    assert overlap["estimand"]["target"] == "overlap"
    assert overlap["estimand"]["measure"] == "RR"


def test_raw_plan_hash_stays_original_when_spec_normalizes_target(tmp_path, monkeypatch):
    plan = _plan(
        engine="r",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
    )
    assert "target" not in plan["estimand"]
    spec = ac.validate_plan(plan, purpose="execute")
    assert spec["estimand"]["target"] == "conditional"
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    raw_hash = ac.sha256_file(str(plan_path))
    fake = types.ModuleType("r_backend")
    fake.validate_plan = lambda payload: {
        "target": "conditional",
        "measure": "OR",
        "primary_method": "logistic",
        "exposure_var": "exposed",
        "outcome_var": "event",
    }
    fake.run_r_analysis = lambda payload, data_path, output_dir: {
        "status": "ok", "estimate": 0.9, "ci_lower": 0.5, "ci_upper": 1.6,
        "effect_measure": "OR", "n": 200, "events": 40,
        "diagnostics": {"n_original": 200, "n_analyzed": 200, "n_excluded_missing": 0},
    }
    monkeypatch.setitem(sys.modules, "r_backend", fake)
    path = _write_csv(tmp_path / "d.csv", _simpson_rows())
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=None, counts={"total": 200}, data_path=str(path),
        plan_path=str(plan_path), output_dir=str(tmp_path),
        effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
    )
    assert result["provenance"]["plan_sha256"] == raw_hash
    assert result["analysis_spec"]["estimand"]["target"] == "conditional"
    assert result["analysis_spec"]["estimand"]["measure"] == "OR"
    stored = json.loads(plan_path.read_text(encoding="utf-8"))
    assert "target" not in stored["estimand"]


def test_r_engine_accepts_b_uncertainty_keys():
    plan = _plan(
        engine="r",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
        uncertainty={"method": "glm_wald", "seed": 20260911, "reps": 200, "test_mode": False},
    )
    spec = ac.validate_plan(plan, purpose="execute")
    assert spec["engine"] == "r"
    assert spec["uncertainty"]["seed"] == 20260911


def test_counts_from_df_uses_c_parser_for_no_and_nan():
    import pandas as pd
    df = pd.DataFrame({
        "exposed": ["yes", "no", "yes", float("nan")],
        "event": ["no", "yes", "yes", "no"],
    })
    counts = ar._counts_from_df(df)
    assert counts["exposed"] == 2
    assert counts["unexposed"] == 1
    assert counts["events_exposed"] == 1
    assert counts["events_unexposed"] == 1
    assert counts["total"] == 4


def test_code_sha256_includes_c_and_r_sources_for_r_path(tmp_path, monkeypatch):
    py_hash = ac._code_sha256("python")
    fake = types.ModuleType("r_backend")
    fake_path = tmp_path / "r_backend.py"
    fake_path.write_text("# B engine identity\n", encoding="utf-8")
    r_dir = tmp_path / "r"
    r_dir.mkdir()
    (r_dir / "rf_binary_analysis.R").write_text("# R resource\n", encoding="utf-8")
    fake.__file__ = str(fake_path)
    monkeypatch.setitem(sys.modules, "r_backend", fake)
    r_hash = ac._code_sha256("r")
    assert py_hash != r_hash
    c_path = Path(ac.__file__).resolve().parent / "binary_values.py"
    if c_path.is_file():
        assert py_hash != ac.sha256_sources([
            str(Path(ac.__file__)),
            str(Path(ac.__file__).with_name("analysis_runner.py")),
        ])


@requires_stats_stack
def test_cox_convergence_warning_is_not_treated_as_success(tmp_path, monkeypatch):
    import pandas as pd
    from lifelines import CoxPHFitter
    rows = [{"exposed": 1, "event": 1, "time": 1.0, "age": 0} for _ in range(8)]
    rows += [{"exposed": 0, "event": 0, "time": 10.0, "age": 1} for _ in range(8)]
    df = pd.DataFrame(rows)
    path = _write_csv(tmp_path / "cox.csv", rows)
    plan = _plan(
        method="cox_ph",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "time_var": "time", "measure": "HR"},
    )
    spec = ac.validate_plan(plan, purpose="execute")
    original = CoxPHFitter.fit

    def noisy_fit(self, *args, **kwargs):
        warnings_mod = __import__("warnings")
        warnings_mod.warn("Newton-Raphson failed to converge after 50 iterations", UserWarning)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(CoxPHFitter, "fit", noisy_fit)
    with pytest.raises(ac.AnalysisContractError, match="converge"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts=ar._counts_from_df(df), data_path=str(path),
            plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


def test_adjustment_uses_confounding_strategy_not_covariate_presence(tmp_path, monkeypatch):
    fake = types.ModuleType("r_backend")
    fake.validate_plan = lambda plan: plan
    fake.run_r_analysis = lambda plan, data_path, output_dir: {
        "status": "ok", "estimate": 0.9, "ci_lower": 0.5, "ci_upper": 1.6,
        "effect_measure": "RR", "n": 200, "events": 40,
        "diagnostics": {"n_original": 200, "n_analyzed": 200, "n_excluded_missing": 0},
    }
    monkeypatch.setitem(sys.modules, "r_backend", fake)
    plan = _plan(
        engine="r",
        strategy="iptw",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "RR", "target": "ATE"},
        uncertainty={"method": "bootstrap", "reps": 20, "seed": 1, "test_mode": True},
    )
    spec = ac.validate_plan(plan, purpose="execute")
    path = _write_csv(tmp_path / "d.csv", _simpson_rows())
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=None, counts={"total": 200}, data_path=str(path),
        plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
    )
    assert result["provenance"]["adjustment"] == "iptw"
    assert result["execution_status"] == "complete"


@requires_stats_stack
def test_linear_omits_binary_event_profile_flags(tmp_path):
    import pandas as pd
    rows = [{"exposed": int(i < 50), "y": 3.0 + 1.5 * int(i < 50) + 0.1 * (i % 5), "z": float(i % 5)} for i in range(100)]
    path = _write_csv(tmp_path / "lin2.csv", rows)
    df = pd.read_csv(path)
    plan = _plan(method="linear", covariates=["z"], estimand={
        "exposure_var": "exposed", "outcome_var": "y", "measure": "MD",
    })
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=df, counts={"total": 100}, data_path=str(path),
        plan_path=None, output_dir=str(tmp_path), effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
    )
    table = result["table1"]
    assert table.get("outcome_type") == "continuous"
    assert table.get("binary_outcome_summaries") == "omitted"
    assert "events_exposed" not in table
    flags = table.get("flags") or []
    assert not any(f.get("code") == "invalid_binary" for f in flags if isinstance(f, dict))
    assert result["model_summary"].get("binary_event_effects") == "omitted"
    assert result["execution_status"] == "complete"


def _b_scripts() -> Path:
    return Path(__file__).resolve().parents[1] / "skills" / "researchfellow" / "scripts"


def _rscript_available() -> bool:
    import shutil
    return bool(shutil.which("Rscript") or Path("/opt/homebrew/bin/Rscript").is_file())


@pytest.mark.skipif(not (_b_scripts() / "r_backend.py").is_file(), reason="B r_backend not available read-only")
@pytest.mark.skipif(not _rscript_available(), reason="Rscript not available")
@requires_stats_stack
def test_actual_run_r_analysis_through_a(tmp_path, monkeypatch):
    sys.modules.pop("r_backend", None)
    monkeypatch.syspath_prepend(str(_b_scripts()))
    import r_backend  # noqa: F401
    rows = _simpson_rows()
    path = _write_csv(tmp_path / "r.csv", rows)
    plan = _plan(
        engine="r",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
    )
    spec = ac.validate_plan(plan, purpose="execute")
    import pandas as pd
    result = ac.execute_analysis(
        source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
        individual_df=pd.read_csv(path), counts=ar._counts_from_df(pd.read_csv(path)),
        data_path=str(path), plan_path=None, output_dir=str(tmp_path / "rout"),
        effects_fn=ar.compute_effects, aggregate_fn=ar.effect_from_counts,
    )
    assert result["execution_status"] == "complete"
    fit = result["model_fits"]["glm_binomial"]
    assert fit["odds_ratio"] == pytest.approx(1.0, abs=1e-5)
    assert result["provenance"]["adjustment"] == "multivariable"
    assert result["provenance"]["n_analyzed"] == 200
    assert result["provenance"]["n_original"] == 200


def test_legacy_emitter_still_used_when_b_absent():
    text = ar._legacy_emit_analysis_script({
        "primary_method": "cox_ph",
        "confounding_strategy": "iptw",
        "covariates": ["age"],
        "estimand": {"exposure_var": "drug", "outcome_var": "died", "time_var": "fu_days"},
    })
    assert "coxph(Surv(fu_days, died)" in text
    assert "AUTHORITATIVE" not in text


def test_external_engine_is_accepted_only_for_registration():
    plan = {"engine": "external", "external": {}, "primary_cell": "primary"}
    assert ac.validate_plan(plan, purpose="register")["engine"] == "external"
    with pytest.raises(ac.AnalysisContractError, match="external_analysis.py register"):
        ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="external_analysis.py register"):
        ac.validate_plan(plan, purpose="emit")


def _runner_state_project(tmp_path, data_class=None):
    project = tmp_path / "research"
    (project / ".system").mkdir(parents=True)
    (project / "09_data_qc").mkdir()
    (project / ".system" / "state.json").write_text(json.dumps({
        "schema_version": 3,
        **({"data_class": data_class} if data_class is not None else {}),
        **({"data_provenance": {"source_description": "public test cohort"}}
           if data_class == "supplied_synthetic" else {}),
    }), encoding="utf-8")
    (project / "09_data_qc" / "qc-report.json").write_text('{"has_critical": false}', encoding="utf-8")
    data_path = tmp_path / "data.csv"
    data_path.write_text("exposed,event\n0,0\n1,1\n", encoding="utf-8")
    return project, data_path


def test_real_mode_writes_supplied_synthetic_class_and_stdout_watermark(tmp_path, monkeypatch, capsys):
    project, data_path = _runner_state_project(tmp_path, "supplied_synthetic")
    monkeypatch.setattr(ar, "check_real_data_gates", lambda state, project_dir: (True, []))
    monkeypatch.setattr(ar, "_execute_mode", lambda **kwargs: {
        "source": "real", "execution_status": "complete", "result_cells": {},
    })
    monkeypatch.setattr(sys, "argv", [
        "analysis_runner.py", "--mode", "real", "--project-dir", str(project), "--data-path", str(data_path),
    ])
    ar.main()
    results = json.loads((project / "10_analysis" / "real_results" / "results.json").read_text(encoding="utf-8"))
    watermark = "SYNTHETIC/PUBLIC DATA — provenance: public test cohort"
    assert results["data_class"] == "supplied_synthetic"
    assert results["watermark"] == watermark
    assert watermark in capsys.readouterr().out
    assert results["results_sha256"] == ac.sha256_text(ac.canonical_dumps({
        key: value for key, value in results.items() if key != "results_sha256"
    }))


def test_real_mode_legacy_null_class_defaults_to_real_and_generated_fake_refuses(tmp_path, monkeypatch, capsys):
    project, data_path = _runner_state_project(tmp_path)
    monkeypatch.setattr(ar, "check_real_data_gates", lambda state, project_dir: (True, []))
    monkeypatch.setattr(ar, "_execute_mode", lambda **kwargs: {
        "source": "real", "execution_status": "complete", "result_cells": {},
    })
    monkeypatch.setattr(sys, "argv", [
        "analysis_runner.py", "--mode", "real", "--project-dir", str(project), "--data-path", str(data_path),
    ])
    ar.main()
    results = json.loads((project / "10_analysis" / "real_results" / "results.json").read_text(encoding="utf-8"))
    assert results["data_class"] == "real"

    fake_project, fake_data = _runner_state_project(tmp_path / "fake", "generated_fake")
    monkeypatch.setattr(ar, "_execute_mode", lambda **kwargs: pytest.fail("generated_fake must be refused"))
    monkeypatch.setattr(sys, "argv", [
        "analysis_runner.py", "--mode", "real", "--project-dir", str(fake_project), "--data-path", str(fake_data),
    ])
    with pytest.raises(SystemExit) as exc:
        ar.main()
    assert exc.value.code == 1
    assert "generated_fake" in capsys.readouterr().err


@pytest.mark.parametrize("contents", [
    "\nexposed,event,is_synthetic\n1,0,1\n",
    '\ufeffexposed,event,"IS_SYNTHETIC"\n0,0,0\n',
])
def test_synthetic_watermark_csv_uses_loader_header_parser(tmp_path, contents):
    data_path = tmp_path / "watermarked.csv"
    data_path.write_text(contents, encoding="utf-8")

    assert ar._carries_synthetic_watermark(str(data_path)) is True


@pytest.mark.parametrize("contents", [
    '{"records":[{"a":1},{"a":0,"is_synthetic":1}]}',
    '[{"a":1},{"a":0,"is_synthetic":1}]',
])
def test_synthetic_watermark_json_checks_every_record(tmp_path, contents):
    data_path = tmp_path / "watermarked.json"
    data_path.write_text(contents, encoding="utf-8")

    assert ar._carries_synthetic_watermark(str(data_path)) is True
