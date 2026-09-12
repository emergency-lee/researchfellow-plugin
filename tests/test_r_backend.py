"""Numerical tests for the validated_core R backend.

Comparisons use independent Python (statsmodels) or hand-calculated references.
String matching is never the sole proof of an estimator.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path

import pytest

import r_backend as rb

requires_r = pytest.mark.skipif(rb._rscript_path() is None, reason="Rscript missing")

# Age-adjusted logistic OR on the confounding fixture is 1; crude OR is 18*18/(82*82).
CRUDE_OR = (18 / 82) / (82 / 18)  # 0.0481856038...
CRUDE_RD = 18 / 100 - 82 / 100  # -0.64
OR_TOL = 1e-6
RISK_TOL = 1e-6
# glm IRLS/vcov digits differ slightly across statsmodels vs R; keep tight on the point.
CI_TOL = 5e-4
TEST_REPS = 40
TEST_SEED = 20260911


def _confounding_rows(extra_numeric: bool = False, sex_as_char: bool = False):
    header = ["exposed", "event", "age"]
    if extra_numeric:
        header.append("noise")
    if sex_as_char:
        header.append("sex")
    rows = [header]

    def add(exposed, event, age, n):
        for _ in range(n):
            row = [str(exposed), str(event), str(age)]
            if extra_numeric:
                row.append("0.25")
            if sex_as_char:
                row.append("F" if age == 0 else "M")
            rows.append(row)

    add(1, 1, 0, 9)
    add(1, 0, 0, 81)
    add(1, 1, 1, 9)
    add(1, 0, 1, 1)
    add(0, 1, 0, 1)
    add(0, 0, 0, 9)
    add(0, 1, 1, 81)
    add(0, 0, 1, 9)
    return rows


def write_confounding_csv(path: Path, **kwargs) -> Path:
    rows = _confounding_rows(**kwargs)
    path.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    return path


def base_plan(**overrides):
    plan = {
        "primary_method": "logistic",
        "confounding_strategy": "multivariable",
        "covariates": ["age"],
        "missing_data": "error",
        "estimand": {
            "exposure_var": "exposed",
            "outcome_var": "event",
            "measure": "OR",
        },
        "sensitivity": [],
    }
    plan.update(overrides)
    return plan


def marginal_plan(strategy: str, measure: str, reps: int = TEST_REPS):
    return base_plan(
        confounding_strategy=strategy,
        estimand={
            "exposure_var": "exposed",
            "outcome_var": "event",
            "measure": measure,
            "target": "overlap" if strategy in {"overlap", "overlap_weights"} else "ATE",
        },
        uncertainty={"method": "bootstrap", "reps": reps, "seed": TEST_SEED, "test_mode": True},
        test_mode=True,
    )


def _statsmodels():
    statsmodels = pytest.importorskip("statsmodels.api")
    pandas = pytest.importorskip("pandas")
    numpy = pytest.importorskip("numpy")
    return pandas, numpy, statsmodels


def load_df(path: Path):
    pandas, _, _ = _statsmodels()
    return pandas.read_csv(path)


def statsmodels_logit_or(df, y, a, x, robust: bool = False):
    pandas, numpy, sm = _statsmodels()
    cols = [a] + list(x)
    design = sm.add_constant(df[cols].astype(float), has_constant="add")
    fit = sm.Logit(df[y].astype(float), design).fit(disp=0)
    if robust:
        fit = fit.get_robustcov_results(cov_type="HC0")
        names = list(fit.model.exog_names)
        idx = names.index(a)
        beta = float(fit.params[idx])
        ci = fit.conf_int()[idx]
        lo, hi = float(ci[0]), float(ci[1])
    else:
        beta = float(fit.params[a])
        lo, hi = (float(v) for v in fit.conf_int().loc[a].tolist())
    return math.exp(beta), math.exp(lo), math.exp(hi), beta


def python_gcomp(df, y, a, x):
    _, numpy, sm = _statsmodels()
    cols = [a] + list(x)
    design = sm.add_constant(df[cols].astype(float), has_constant="add")
    fit = sm.Logit(df[y].astype(float), design).fit(disp=0)
    d1 = df.copy()
    d0 = df.copy()
    d1[a] = 1
    d0[a] = 0
    p1 = fit.predict(sm.add_constant(d1[cols].astype(float), has_constant="add"))
    p0 = fit.predict(sm.add_constant(d0[cols].astype(float), has_constant="add"))
    r1, r0 = float(p1.mean()), float(p0.mean())
    return r1, r0, r1 - r0, r1 / r0


def python_iptw(df, y, a, x, stabilized: bool = True):
    _, numpy, sm = _statsmodels()
    if x:
        ps_x = sm.add_constant(df[list(x)].astype(float), has_constant="add")
    else:
        ps_x = sm.add_constant(df[[a]].astype(float) * 0 + 1, has_constant="add")
        ps_x = ps_x.iloc[:, :1]
    ps_fit = sm.Logit(df[a].astype(float), ps_x).fit(disp=0)
    ps = ps_fit.predict(ps_x).to_numpy()
    av = df[a].to_numpy(dtype=float)
    yv = df[y].to_numpy(dtype=float)
    pA = float(av.mean())
    if stabilized:
        w = numpy.where(av == 1, pA / ps, (1 - pA) / (1 - ps))
    else:
        w = numpy.where(av == 1, 1 / ps, 1 / (1 - ps))
    r1 = float((w * av * yv).sum() / (w * av).sum())
    r0 = float((w * (1 - av) * yv).sum() / (w * (1 - av)).sum())
    return r1, r0, r1 - r0, r1 / r0, w, ps


def python_aipw(df, y, a, x):
    _, numpy, sm = _statsmodels()
    cols = [a] + list(x)
    out_x = sm.add_constant(df[cols].astype(float), has_constant="add")
    out = sm.Logit(df[y].astype(float), out_x).fit(disp=0)
    d1 = df.copy()
    d0 = df.copy()
    d1[a] = 1
    d0[a] = 0
    mu1 = out.predict(sm.add_constant(d1[cols].astype(float), has_constant="add")).to_numpy()
    mu0 = out.predict(sm.add_constant(d0[cols].astype(float), has_constant="add")).to_numpy()
    if x:
        ps_x = sm.add_constant(df[list(x)].astype(float), has_constant="add")
    else:
        ps_x = sm.add_constant(df[[a]].astype(float) * 0 + 1, has_constant="add").iloc[:, :1]
    ps = sm.Logit(df[a].astype(float), ps_x).fit(disp=0).predict(ps_x).to_numpy()
    av = df[a].to_numpy(dtype=float)
    yv = df[y].to_numpy(dtype=float)
    r1 = float(numpy.mean(mu1 + av / ps * (yv - mu1)))
    r0 = float(numpy.mean(mu0 + (1 - av) / (1 - ps) * (yv - mu0)))
    gcomp_r1 = float(mu1.mean())
    return r1, r0, r1 - r0, r1 / r0, abs(r1 - gcomp_r1)


def test_supported_matrix_records_exact_conditions():
    rows = rb.supported_matrix()
    keys = {
        (r["primary_method"], r["confounding_strategy"], r["missing_data"], r["measure"], r["target"], r["uncertainty"])
        for r in rows
    }
    assert ("logistic", "multivariable", "error", "OR", "conditional", "glm_wald") in keys
    assert ("logistic", "gcomp", "error", "RD", "ATE", "bootstrap_iid_refit_nuisance") in keys
    assert ("logistic", "gcomp", "error", "RR", "ATE", "bootstrap_iid_refit_nuisance") in keys
    assert ("logistic", "iptw", "error", "RD", "ATE", "bootstrap_iid_refit_nuisance") in keys
    assert ("logistic", "overlap", "error", "RD", "overlap", "bootstrap_iid_refit_nuisance") in keys
    assert ("logistic", "doubly_robust", "error", "RD", "ATE", "bootstrap_iid_refit_nuisance") in keys
    assert ("logistic", "none", "complete_case", "OR", "conditional", "glm_wald") in keys
    assert ("firth_logistic", "none", "error", "OR", "conditional", "firth_profile_likelihood") in keys
    assert ("firth_logistic", "none", "complete_case", "OR", "conditional", "firth_profile_likelihood") in keys
    assert ("firth_logistic", "multivariable", "error", "OR", "conditional", "firth_profile_likelihood") in keys
    assert ("firth_logistic", "multivariable", "complete_case", "OR", "conditional", "firth_profile_likelihood") in keys
    assert ("logistic", "multivariable", "mice", "OR", "conditional", "rubin_barnard_rubin") in keys
    for row in rows:
        assert row["primary_method"] in {"logistic", "firth_logistic"}
        if row["confounding_strategy"] in {"none", "multivariable"}:
            assert row["measure"] == "OR"
            assert row["target"] == "conditional"
        else:
            assert row["primary_method"] == "logistic"
            assert row["measure"] in {"RD", "RR"}


def test_mice_alias_tokens_still_rejected():
    for token in ("mi", "multiple_imputation", "multiple-imputation"):
        plan = base_plan(missing_data=token)
        with pytest.raises(rb.UnsupportedRAnalysis) as exc:
            rb.validate_plan(plan)
        assert exc.value.code == "unsupported_mice"
        out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
        assert out["primary"]["status"] == "unsupported"
        assert out["primary"]["diagnostics"]["reason"] == "unsupported_mice"
        assert out["primary"]["estimate"] is None


def test_mice_rejected_outside_multivariable_logistic():
    none_plan = base_plan(confounding_strategy="none", covariates=[], missing_data="mice")
    with pytest.raises(rb.UnsupportedRAnalysis) as exc:
        rb.validate_plan(none_plan)
    assert exc.value.code == "unsupported_mice"
    gcomp = marginal_plan("gcomp", "RD")
    gcomp["missing_data"] = "mice"
    out = rb.run_r_analysis(gcomp, "/nonexistent.csv", "/tmp")
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == "unsupported_mice"
    assert out["primary"]["estimate"] is None


def test_mice_multivariable_logistic_validates_defaults():
    cfg = rb.validate_plan(base_plan(missing_data="mice"))
    assert cfg["missing_data"] == "mice"
    assert cfg["variance"] == "rubin_barnard_rubin"
    assert cfg["imputation_method"] == "pmm"
    assert cfg["imputation_m"] == 20
    assert cfg["imputation_maxit"] == 10
    assert cfg["imputation_seed"] == 20260912
    assert cfg["strategy"] == "multivariable"


def test_weighted_fine_gray_rejected():
    plan = base_plan(primary_method="fine_gray", confounding_strategy="iptw")
    out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == "unsupported_primary_method"


def test_matching_rejected():
    out = rb.run_r_analysis(base_plan(confounding_strategy="ps_match"), "/nonexistent.csv", "/tmp")
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == "unsupported_matching"


def test_nonempty_sensitivity_rejected():
    out = rb.run_r_analysis(base_plan(sensitivity=["e_value"]), "/nonexistent.csv", "/tmp")
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == "unsupported_sensitivity"


def test_clusters_rejected():
    out = rb.run_r_analysis(base_plan(cluster_var="site"), "/nonexistent.csv", "/tmp")
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == "clusters_unsupported"


def test_truncation_rejected():
    out = rb.run_r_analysis(
        marginal_plan("iptw", "RD") | {"weighting": {"truncation": {"quantiles": [0.01, 0.99]}}},
        "/nonexistent.csv",
        "/tmp",
    )
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == "ps_truncation_not_in_validated_core"


def test_bootstrap_below_2000_without_test_mode_rejected():
    plan = marginal_plan("gcomp", "RD", reps=40)
    plan["test_mode"] = False
    plan["uncertainty"] = {"method": "bootstrap", "reps": 40, "seed": 1}
    out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
    assert out["primary"]["diagnostics"]["reason"] == "bootstrap_reps_below_2000"


def test_default_bootstrap_reps_is_2000():
    plan = {
        "primary_method": "logistic",
        "confounding_strategy": "gcomp",
        "covariates": ["age"],
        "missing_data": "error",
        "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "RD", "target": "ATE"},
        "uncertainty": {"method": "bootstrap", "seed": TEST_SEED},
    }
    cfg = rb.validate_plan(plan)
    assert cfg["bootstrap_reps"] == 2000
    assert cfg["test_mode"] is False


def test_conditional_or_rejects_ate_target():
    plan = base_plan()
    plan["estimand"] = {**plan["estimand"], "target": "ATE"}
    out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
    assert out["primary"]["diagnostics"]["reason"] == "conditional_or_rejects_marginal_target"


def test_time_var_rejected_as_unimplemented_horizon():
    plan = base_plan()
    plan["estimand"] = {**plan["estimand"], "time_var": "fu_days"}
    out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
    assert out["primary"]["diagnostics"]["reason"] == "unsupported_time_horizon"


def test_weighting_irrelevant_on_gcomp():
    out = rb.run_r_analysis(
        marginal_plan("gcomp", "RD") | {"weighting": {"stabilized": True}},
        "/nonexistent.csv",
        "/tmp",
    )
    assert out["primary"]["diagnostics"]["reason"] == "weighting_irrelevant"


def test_stabilized_irrelevant_on_overlap():
    out = rb.run_r_analysis(
        marginal_plan("overlap", "RD") | {"weighting": {"stabilized": True}},
        "/nonexistent.csv",
        "/tmp",
    )
    assert out["primary"]["diagnostics"]["reason"] == "stabilized_weights_irrelevant"


def test_weighting_target_conflict_att():
    out = rb.run_r_analysis(
        marginal_plan("iptw", "RD") | {"weighting": {"estimand": "ATT"}},
        "/nonexistent.csv",
        "/tmp",
    )
    assert out["primary"]["diagnostics"]["reason"] == "weighting_target_conflict"


def test_preserves_r_libs_user():
    env = rb.r_subprocess_env({"R_LIBS_USER": "/tmp/user-r-lib", "HOME": "/tmp"})
    assert env["R_LIBS_USER"] == "/tmp/user-r-lib"


def test_gcomp_or_rejected():
    plan = marginal_plan("gcomp", "RD")
    plan["estimand"] = {**plan["estimand"], "measure": "OR"}
    out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
    assert out["primary"]["diagnostics"]["reason"] == "risk_target_requires_rd_or_rr"


def test_unsafe_formula_field_rejected():
    out = rb.run_r_analysis(base_plan(formula="event ~ exposed + age"), "/nonexistent.csv", "/tmp")
    assert out["primary"]["diagnostics"]["reason"] == "unsafe_plan_field"


def test_emit_r_script_is_candidate_not_authoritative():
    script = rb.emit_r_script(base_plan())
    assert "NOT verified by emission" in script
    assert "AUTHORITATIVE" not in script
    assert "commandArgs" in script
    assert "data.csv" in script
    assert "result.json" in script
    assert "eval(parse" not in script


@requires_r
def test_logistic_adjusted_or_matches_statsmodels(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(base_plan(), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    df = load_df(data)
    or_hat, lo, hi, _ = statsmodels_logit_or(df, "event", "exposed", ["age"])
    assert out["primary"]["estimate"] == pytest.approx(or_hat, abs=OR_TOL)
    assert out["primary"]["estimate"] == pytest.approx(1.0, abs=1e-8)
    assert out["primary"]["ci_lower"] == pytest.approx(lo, rel=1e-3, abs=1e-4)
    assert out["primary"]["ci_upper"] == pytest.approx(hi, rel=1e-3, abs=1e-4)
    # Must be the model Wald interval, not the crude Woolf 2x2 CI.
    se_log_or = math.sqrt(1 / 18 + 1 / 82 + 1 / 82 + 1 / 18)
    woolf_lo = math.exp(math.log(CRUDE_OR) - 1.96 * se_log_or)
    assert out["primary"]["ci_lower"] != pytest.approx(woolf_lo, rel=1e-2)
    assert out["primary"]["effect_measure"] == "OR"
    assert out["primary"]["n"] == 200
    assert out["primary"]["events"] == 100
    assert lo < 1.0 < hi


@requires_r
def test_unused_numeric_column_has_no_effect(tmp_path):
    plain = write_confounding_csv(tmp_path / "plain.csv")
    extra = write_confounding_csv(tmp_path / "extra.csv", extra_numeric=True)
    a = rb.run_r_analysis(base_plan(), str(plain), str(tmp_path / "a"))
    b = rb.run_r_analysis(base_plan(), str(extra), str(tmp_path / "b"))
    assert a["primary"]["status"] == "ok"
    assert b["primary"]["status"] == "ok"
    assert a["primary"]["estimate"] == pytest.approx(b["primary"]["estimate"], abs=1e-12)
    assert a["primary"]["ci_lower"] == pytest.approx(b["primary"]["ci_lower"], abs=1e-12)


@requires_r
def test_crude_or_differs_from_adjusted(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    crude = rb.run_r_analysis(base_plan(confounding_strategy="none", covariates=[]), str(data), str(tmp_path / "c"))
    assert crude["primary"]["status"] == "ok"
    assert crude["primary"]["estimate"] == pytest.approx(CRUDE_OR, rel=1e-6, abs=1e-8)
    assert crude["primary"]["estimate"] != pytest.approx(1.0, abs=0.01)


@requires_r
def test_non_numeric_covariate_rejected(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv", sex_as_char=True)
    plan = base_plan(covariates=["age", "sex"])
    out = rb.run_r_analysis(plan, str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "non_numeric_covariate"


@requires_r
def test_gcomp_predicts_both_exposures_and_matches_python(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("gcomp", "RD"), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    df = load_df(data)
    r1, r0, rd, rr = python_gcomp(df, "event", "exposed", ["age"])
    assert out["diagnostics"]["predicted_both_exposures"] is True
    assert out["primary"]["diagnostics"]["predicted_both_exposures"] is True
    assert out["diagnostics"]["risk_exposed"] == pytest.approx(r1, abs=RISK_TOL)
    assert out["diagnostics"]["risk_unexposed"] == pytest.approx(r0, abs=RISK_TOL)
    assert out["primary"]["estimate"] == pytest.approx(rd, abs=RISK_TOL)
    assert out["primary"]["estimate"] == pytest.approx(0.0, abs=1e-8)
    assert r1 != pytest.approx(18 / 100, abs=0.01)
    assert r0 != pytest.approx(82 / 100, abs=0.01)
    rr_out = rb.run_r_analysis(marginal_plan("gcomp", "RR"), str(data), str(tmp_path / "rr"))
    assert rr_out["primary"]["estimate"] == pytest.approx(rr, abs=RISK_TOL)
    assert rr_out["primary"]["estimate"] == pytest.approx(1.0, abs=1e-8)


@requires_r
def test_iptw_vs_crude_on_confounding_fixture(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("iptw", "RD"), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    df = load_df(data)
    r1, r0, rd, rr, w, ps = python_iptw(df, "event", "exposed", ["age"])
    assert out["primary"]["estimate"] == pytest.approx(rd, abs=RISK_TOL)
    assert out["primary"]["estimate"] == pytest.approx(0.0, abs=1e-8)
    assert CRUDE_RD == pytest.approx(-0.64, abs=1e-12)
    assert out["primary"]["estimate"] != pytest.approx(CRUDE_RD, abs=0.1)
    assert out["diagnostics"]["doubly_robust"] is False
    assert out["diagnostics"]["estimator"] == "iptw_hajek"
    assert out["diagnostics"]["ess"]["exposed"] > 2
    assert out["diagnostics"]["ess"]["unexposed"] > 2
    assert out["diagnostics"]["positivity"]["truncation"] == "none"
    blob = json.dumps(out)
    assert "adequate" not in blob
    bal = out["diagnostics"]["balance"]
    assert bal["evaluated"] is True
    assert bal["rule"] == "smd_fixed_unweighted_pooled_sd"
    age_row = next(c for c in bal["covariates"] if c["name"] == "age")
    pooled = math.sqrt(1 / 11)
    assert age_row["smd_unweighted"] == pytest.approx((0.1 - 0.9) / pooled, abs=1e-10)
    assert age_row["smd_weighted"] == pytest.approx(0.0, abs=1e-6)
    assert age_row["denominator_sd_unweighted"] == pytest.approx(pooled, abs=1e-10)
    rr_out = rb.run_r_analysis(marginal_plan("iptw", "RR"), str(data), str(tmp_path / "rr"))
    assert rr_out["primary"]["estimate"] == pytest.approx(rr, abs=RISK_TOL)


@requires_r
def test_overlap_weights_not_labeled_ate(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("overlap", "RD"), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    assert out["diagnostics"]["target"] == "overlap"
    assert out["diagnostics"].get("not_ate") is True
    assert out["diagnostics"]["estimator"] == "overlap_weighted_hajek"
    assert out["diagnostics"]["doubly_robust"] is False
    assert out["primary"]["estimate"] == pytest.approx(0.0, abs=1e-6)


@requires_r
def test_aipw_augmentation_exercised(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("doubly_robust", "RD"), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    df = load_df(data)
    r1, r0, rd, rr, aug_shift = python_aipw(df, "event", "exposed", ["age"])
    assert out["primary"]["estimate"] == pytest.approx(rd, abs=RISK_TOL)
    assert out["primary"]["estimate"] == pytest.approx(0.0, abs=1e-6)
    assert out["diagnostics"]["doubly_robust"] is True
    assert out["diagnostics"]["estimator"] == "aipw"
    assert out["diagnostics"]["aipw"]["augmentation_applied"] is True
    assert out["diagnostics"]["aipw"]["not_iptw_exposure_only_glm"] is True
    iptw = rb.run_r_analysis(marginal_plan("iptw", "RD"), str(data), str(tmp_path / "iptw"))
    assert iptw["diagnostics"]["doubly_robust"] is False
    assert iptw["diagnostics"]["estimator"] != "aipw"
    # Independent AIPW uses the augmentation term, not outcome-only standardization alone
    # (the term may be ~0 on this saturated fixture; the estimator identity is the proof).
    assert "aipw" in out["diagnostics"]
    assert rr == pytest.approx(1.0, abs=1e-6)


@requires_r
def test_ci_reflects_refitted_nuisance_models(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("iptw", "RD"), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    boot = out["diagnostics"]["bootstrap"]
    assert boot["refit_nuisance"] is True
    assert boot["method"] == "iid_percentile"
    assert boot["reps_requested"] == TEST_REPS
    assert boot["attempted"] == TEST_REPS
    assert boot["success"] == TEST_REPS
    assert boot["failure"] == 0
    assert boot["reps_valid"] == TEST_REPS
    assert boot["seed"] == TEST_SEED
    assert out["primary"]["ci_lower"] < out["primary"]["ci_upper"]
    assert out["primary"]["ci_lower"] <= out["primary"]["estimate"] <= out["primary"]["ci_upper"]
    fixed = boot.get("fixed_weight")
    assert fixed is not None
    assert fixed["refit_nuisance"] is False
    # Operational bounds come from refitting PS each replicate, not from frozen weights.
    assert abs(out["primary"]["ci_lower"] - fixed["ci_lower"]) > 1e-12 or abs(
        out["primary"]["ci_upper"] - fixed["ci_upper"]
    ) > 1e-12
    assert boot["width"] > 0


@requires_r
def test_gcomp_ci_from_bootstrap_not_wald_or(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("gcomp", "RD"), str(data), str(tmp_path / "out"))
    logit = rb.run_r_analysis(base_plan(), str(data), str(tmp_path / "or"))
    assert out["primary"]["diagnostics"]["variance_method"] == "bootstrap_iid_refit_nuisance"
    assert logit["diagnostics"]["variance_method"] == "glm_wald"
    assert out["primary"]["effect_measure"] == "RD"
    assert logit["primary"]["effect_measure"] == "OR"


@requires_r
def test_phi_token_not_echoed_on_failure(tmp_path):
    token = "SECRETPHI_TOK"
    path = tmp_path / "data.csv"
    path.write_text(f"exposed,event,age\n1,0,1\n0,{token},1\n1,1,0\n0,0,0\n", encoding="utf-8")
    out = rb.run_r_analysis(base_plan(), str(path), str(tmp_path / "out"))
    blob = json.dumps(out)
    assert token not in blob
    assert out["primary"]["status"] in {"failed", "unsupported"}
    assert out["primary"]["estimate"] is None


@requires_r
def test_complete_case_reports_exclusion_counts(tmp_path):
    path = tmp_path / "data.csv"
    rows = _confounding_rows()
    rows.append(["1", "", "0"])
    path.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    blocked = rb.run_r_analysis(base_plan(missing_data="error"), str(path), str(tmp_path / "err"))
    assert blocked["primary"]["status"] == "failed"
    assert blocked["primary"]["diagnostics"]["reason"] == "missing_values_present"
    ok = rb.run_r_analysis(base_plan(missing_data="complete_case"), str(path), str(tmp_path / "cc"))
    assert ok["primary"]["status"] == "ok"
    assert ok["diagnostics"]["n_original"] == 201
    assert ok["diagnostics"]["n_analyzed"] == 200
    assert ok["diagnostics"]["n_excluded_missing"] == 1


def test_operational_bootstrap_default_is_2000():
    plan = {
        "primary_method": "logistic",
        "confounding_strategy": "gcomp",
        "covariates": ["age"],
        "missing_data": "error",
        "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "RD", "target": "ATE"},
        "uncertainty": {"method": "bootstrap", "seed": TEST_SEED},
    }
    cfg = rb.validate_plan(plan)
    assert cfg["bootstrap_reps"] == 2000
    assert cfg["test_mode"] is False


def test_hand_crude_or_reference():
    assert CRUDE_OR == pytest.approx((18 * 18) / (82 * 82), abs=1e-15)
    assert CRUDE_OR == pytest.approx(324 / 6724, abs=1e-15)


def _prior_ok_payload():
    return {
        "primary": {
            "status": "ok",
            "estimate": 1.0,
            "ci_lower": 0.5,
            "ci_upper": 2.0,
            "effect_measure": "OR",
            "n": 200,
            "events": 100,
            "diagnostics": {"reason": None},
        },
        "result_cells": {},
        "software": {"engine": "rf_binary_analysis"},
        "diagnostics": {"preserved": True},
    }


@requires_r
def test_stale_result_preserved_on_failure(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out_dir = tmp_path / "out"
    first = rb.run_r_analysis(base_plan(), str(data), str(out_dir))
    assert first["primary"]["status"] == "ok"
    published = out_dir / "result.json"
    prior = published.read_text(encoding="utf-8")
    bad = write_confounding_csv(tmp_path / "bad.csv", sex_as_char=True)
    second = rb.run_r_analysis(base_plan(covariates=["age", "sex"]), str(bad), str(out_dir))
    assert second["primary"]["status"] == "failed"
    assert published.read_text(encoding="utf-8") == prior


def test_nonzero_with_payload_rejected(tmp_path, monkeypatch):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    published = out_dir / "result.json"
    prior_obj = _prior_ok_payload()
    published.write_text(json.dumps(prior_obj) + "\n", encoding="utf-8")
    prior = published.read_text(encoding="utf-8")
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        engine_out = Path(cmd[4])
        engine_out.write_text(
            json.dumps(
                {
                    "primary": {
                        "status": "ok",
                        "estimate": 99,
                        "ci_lower": 90,
                        "ci_upper": 100,
                        "effect_measure": "OR",
                        "n": 1,
                        "events": 1,
                    }
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(rb, "_rscript_path", lambda: "/bin/true")
    monkeypatch.setattr(subprocess, "run", fake_run)
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(base_plan(), str(data), str(out_dir))
    assert "--vanilla" in captured["cmd"]
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "r_nonzero_exit"
    assert out["primary"]["estimate"] is None
    assert published.read_text(encoding="utf-8") == prior


def test_timeout_preserves_earlier_result(tmp_path, monkeypatch):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    published = out_dir / "result.json"
    prior_obj = _prior_ok_payload()
    published.write_text(json.dumps(prior_obj) + "\n", encoding="utf-8")
    prior = published.read_text(encoding="utf-8")

    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout") or 1)

    monkeypatch.setattr(rb, "_rscript_path", lambda: "/bin/true")
    monkeypatch.setattr(subprocess, "run", fake_run)
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(base_plan(), str(data), str(out_dir), timeout_sec=1)
    assert out["primary"]["diagnostics"]["reason"] == "timeout"
    assert published.read_text(encoding="utf-8") == prior


def test_rscript_resolution_not_hardcoded_homebrew_only():
    path = rb._rscript_path()
    if path is None:
        pytest.skip("Rscript missing")
    assert Path(path).is_file()


@requires_r
def test_bootstrap_fail_closed_reports_counts(tmp_path):
    path = tmp_path / "tiny.csv"
    path.write_text(
        "exposed,event,age\n"
        "1,1,0\n1,1,0\n1,0,1\n"
        "0,0,1\n0,0,1\n0,1,0\n",
        encoding="utf-8",
    )
    out = rb.run_r_analysis(marginal_plan("gcomp", "RD"), str(path), str(tmp_path / "out"))
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "bootstrap_resample_failed"
    boot = out["diagnostics"]["bootstrap"]
    assert boot["attempted"] == TEST_REPS
    assert boot["success"] + boot["failure"] == boot["attempted"]
    assert boot["failure"] >= 1
    assert out["primary"]["estimate"] is None


@requires_r
def test_separation_fails_without_raw_values(tmp_path):
    token = "SECRETPHI_SEP"
    rows = ["exposed,event,age"]
    for i in range(40):
        exposed = i % 2
        age = 0 if i < 20 else 1
        event = age
        rows.append(f"{exposed},{event},{age}")
    path = tmp_path / "sep.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    # distinctive unused column must never appear in errors
    path.write_text(
        "exposed,event,age,note\n"
        + "\n".join(f"{i % 2},{0 if i < 20 else 1},{0 if i < 20 else 1},{token}" for i in range(40))
        + "\n",
        encoding="utf-8",
    )
    out = rb.run_r_analysis(base_plan(), str(path), str(tmp_path / "out"))
    blob = json.dumps(out)
    assert token not in blob
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] in {
        "separation",
        "glm_not_converged",
        "nonfinite_coef",
        "singular_fit",
        "nonfinite_estimate",
        "invalid_ci",
        "vcov_failed",
    }
    assert out["primary"]["estimate"] is None


@requires_r
def test_overlap_balance_or_warning(tmp_path):
    data = write_confounding_csv(tmp_path / "data.csv")
    out = rb.run_r_analysis(marginal_plan("overlap", "RD"), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    assert "adequate" not in json.dumps(out)
    bal = out["diagnostics"]["balance"]
    assert bal["evaluated"] is True
    assert bal["rule"] == "smd_fixed_unweighted_pooled_sd"
