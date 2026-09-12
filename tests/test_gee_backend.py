"""Python GEE logistic: contract tests and independent sandwich oracles.

Numeric expectations are recomputed from the design matrix, outcome, and the
fitted exchangeable working correlation. statsmodels is the execution engine,
not the oracle for bread/meat/sandwich or the score root.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import pytest

import analysis_contract as ac
import analysis_runner as ar

from conftest import requires_stats_stack

PHI = "SECRET_PHI_CLUSTER_LABEL"


def gee_plan(**overrides):
    plan = {
        "primary_method": "gee_logistic",
        "engine": "python",
        "confounding_strategy": "none",
        "covariates": [],
        "missing_data": "error",
        "cluster_var": "cluster",
        "estimand": {
            "exposure_var": "exposed",
            "outcome_var": "event",
            "measure": "OR",
            "target": "population_averaged",
        },
        "sensitivity": [],
    }
    estimand_extra = overrides.pop("estimand", None)
    plan.update(overrides)
    if estimand_extra:
        merged = dict(plan["estimand"])
        merged.update(estimand_extra)
        plan["estimand"] = merged
    return plan


def clustered_binary_rows(*, n_clusters=40, size=5, seed=20260912, covariates=True):
    import numpy as np

    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_clusters):
        u = rng.normal(0, 1.0)
        z = (i % 7) / 6.0
        label = f"C{i:03d}"
        for j in range(size):
            exposed = int((i + j) % 2)
            eta = -0.4 + 0.8 * exposed + (0.5 * z if covariates else 0.0) + u
            p = 1.0 / (1.0 + math.exp(-eta))
            event = int(rng.random() < p)
            row = {
                "cluster": label,
                "exposed": exposed,
                "event": event,
                "pid": label,
            }
            if covariates:
                row["z"] = z
            rows.append(row)
    return rows


def _cluster_slices(groups):
    order = {}
    for idx, lab in enumerate(groups):
        order.setdefault(lab, []).append(idx)
    return list(order.values())


def _mu(beta, X):
    import numpy as np

    eta = np.clip(X @ beta, -50.0, 50.0)
    return 1.0 / (1.0 + np.exp(-eta))


def _vinv_apply(mu, alpha, rhs):
    import numpy as np

    stdev = np.sqrt(np.clip(mu * (1.0 - mu), 1e-12, None))
    k = len(mu)
    c = alpha / (1.0 - alpha)
    c /= 1.0 + alpha * (k - 1)
    x = np.asarray(rhs, dtype=float)
    if x.ndim == 1:
        x1 = x / stdev
        out = x1 / (1.0 - alpha) - c * np.sum(x1)
        return out / stdev
    x1 = x / stdev[:, None]
    out = x1 / (1.0 - alpha) - c * x1.sum(0)
    return out / stdev[:, None]


def independent_score_sandwich(beta, X, y, groups, alpha):
    """Cluster score, bread, meat, sandwich from X, y, R(α). Not a statsmodels call."""
    import numpy as np

    mu = _mu(beta, X)
    p = X.shape[1]
    score = np.zeros(p)
    bread = np.zeros((p, p))
    meat = np.zeros((p, p))
    for idx in _cluster_slices(groups):
        xi = X[idx]
        yi = y[idx]
        mui = mu[idx]
        dmu = mui * (1.0 - mui)
        dmat = xi * dmu[:, None]
        resid = yi - mui
        vinv_d = _vinv_apply(mui, alpha, dmat)
        vinv_r = _vinv_apply(mui, alpha, resid)
        contrib = dmat.T @ vinv_r
        score += contrib
        bread += dmat.T @ vinv_d
        meat += np.outer(contrib, contrib)
    sandwich = np.linalg.inv(bread) @ meat @ np.linalg.inv(bread)
    return score, bread, meat, sandwich


def independent_root_beta(X, y, groups, alpha, start):
    import numpy as np
    from scipy.optimize import root

    def fun(b):
        score, *_ = independent_score_sandwich(b, X, y, groups, alpha)
        return score

    sol = root(fun, start, method="hybr")
    return sol


def _run(df, tmp_path, plan, data_name="gee.csv"):
    path = tmp_path / data_name
    df.to_csv(path, index=False)
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal",
        sap_version="v0.1",
        spec=spec,
        plan=plan,
        individual_df=df.copy(),
        counts=ar._counts_from_df(df),
        data_path=str(path),
        plan_path=None,
        output_dir=str(tmp_path),
        effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
        watermark="NOT REAL DATA — REHEARSAL ONLY",
    )
    return spec, result


@requires_stats_stack
def test_adjusted_or_matches_independent_sandwich_and_score_root(tmp_path):
    import numpy as np
    import pandas as pd
    import statsmodels.api as sm
    from scipy.stats import norm

    rows = clustered_binary_rows()
    df = pd.DataFrame(rows)
    plan = gee_plan(confounding_strategy="multivariable", covariates=["z"])
    spec, result = _run(df, tmp_path, plan)
    fit = result["model_fits"]["gee_logistic"]
    diag = fit["diagnostics"]
    assert spec["engine"] == "python"
    assert spec["estimand"]["target"] == "population_averaged"
    assert spec["estimand"]["measure"] == "OR"
    assert fit["effect_measure"] == "OR"
    assert diag["working_correlation"] == "exchangeable"
    assert diag["cov_type"] == "robust"
    assert diag["interval_method"] == "asymptotic_cluster_wald"
    assert diag["converged"] is True
    assert diag["n_clusters"] == 40
    assert diag["n_rows"] == 200
    assert diag["cluster_size_min"] == 5
    assert diag["cluster_size_max"] == 5
    assert diag["small_cluster_caution"] is False
    assert diag["few_cluster_inference"] == "not_calibrated"
    assert abs(diag["exchangeable_alpha"]) > 1e-3

    x = sm.add_constant(df[["exposed", "z"]].astype(float), has_constant="add")
    y = df["event"].astype(float).to_numpy()
    xnp = np.asarray(x, dtype=float)
    groups = df["cluster"].astype(str).to_numpy()
    alpha = float(diag["exchangeable_alpha"])
    start = np.zeros(xnp.shape[1])
    sol = independent_root_beta(xnp, y, groups, alpha, start)
    assert sol.success
    beta = np.asarray(sol.x, dtype=float)
    score, _bread, _meat, sandwich = independent_score_sandwich(beta, xnp, y, groups, alpha)
    assert float(np.linalg.norm(score)) < 1e-8
    exp_idx = list(x.columns).index("exposed")
    se = math.sqrt(float(sandwich[exp_idx, exp_idx]))
    z = float(norm.ppf(0.975))
    or_hat = math.exp(beta[exp_idx])
    lo = math.exp(beta[exp_idx] - z * se)
    hi = math.exp(beta[exp_idx] + z * se)
    assert fit["coef"] == pytest.approx(beta[exp_idx], rel=1e-8, abs=1e-10)
    assert fit["odds_ratio"] == pytest.approx(or_hat, rel=1e-8, abs=1e-10)
    assert fit["ci_lower"] == pytest.approx(lo, rel=1e-8, abs=1e-10)
    assert fit["ci_upper"] == pytest.approx(hi, rel=1e-8, abs=1e-10)
    assert fit["or_ci95"][0] == pytest.approx(lo, rel=1e-8, abs=1e-10)
    assert fit["robust_se"] == pytest.approx(se, rel=1e-8, abs=1e-10)
    assert result["result_cells"]["primary_estimate"]["value"] == pytest.approx(or_hat, rel=1e-8, abs=1e-10)
    assert result["result_cells"]["primary_ci_lower"]["value"] == pytest.approx(lo, rel=1e-8, abs=1e-10)
    assert result["result_cells"]["primary_ci_upper"]["value"] == pytest.approx(hi, rel=1e-8, abs=1e-10)
    assert result["provenance"]["independence"] == "clustered_exchangeable_gee"
    assert result["analysis_spec"]["cluster_var"] == "cluster"
    assert "population-averaged" in diag["estimand"]
    assert "ATE" in diag["estimand"]


@requires_stats_stack
def test_unadjusted_or_and_iid_se_differ(tmp_path):
    import numpy as np
    import pandas as pd
    import statsmodels.api as sm

    rows = clustered_binary_rows(covariates=False)
    df = pd.DataFrame(rows)
    plan = gee_plan()
    _spec, result = _run(df, tmp_path, plan, data_name="unadj.csv")
    fit = result["model_fits"]["gee_logistic"]
    x = sm.add_constant(df[["exposed"]].astype(float), has_constant="add")
    y = df["event"].astype(float)
    iid = sm.Logit(y, x).fit(disp=0)
    iid_se = float(iid.bse["exposed"])
    assert fit["diagnostics"]["exchangeable_alpha"] != pytest.approx(0.0, abs=1e-3)
    assert fit["robust_se"] != pytest.approx(iid_se, rel=1e-3)
    naive = fit["diagnostics"]["model_based_se"]
    assert naive is not None
    assert fit["robust_se"] != pytest.approx(naive, rel=1e-4, abs=1e-8)
    xnp = np.asarray(x, dtype=float)
    ynp = y.to_numpy()
    groups = df["cluster"].astype(str).to_numpy()
    alpha = float(fit["diagnostics"]["exchangeable_alpha"])
    sol = independent_root_beta(xnp, ynp, groups, alpha, np.zeros(xnp.shape[1]))
    assert sol.success
    beta = sol.x
    _s, _b, _m, sandwich = independent_score_sandwich(beta, xnp, ynp, groups, alpha)
    se = math.sqrt(float(sandwich[1, 1]))
    assert fit["coef"] == pytest.approx(float(beta[1]), rel=1e-8, abs=1e-10)
    assert fit["robust_se"] == pytest.approx(se, rel=1e-8, abs=1e-10)
    from scipy.stats import norm
    z = float(norm.ppf(0.975))
    assert fit["ci_lower"] == pytest.approx(math.exp(float(beta[1]) - z * se), rel=1e-8, abs=1e-10)


@requires_stats_stack
def test_row_permutation_and_mixed_cluster_labels(tmp_path):
    import numpy as np
    import pandas as pd

    rows = clustered_binary_rows()
    df = pd.DataFrame(rows)
    plan = gee_plan(confounding_strategy="multivariable", covariates=["z"])
    _s1, a = _run(df, tmp_path, plan, data_name="ord.csv")
    perm = np.random.default_rng(7).permutation(len(df))
    dfp = df.iloc[perm].reset_index(drop=True)
    _s2, b = _run(dfp, tmp_path, plan, data_name="perm.csv")
    fa, fb = a["model_fits"]["gee_logistic"], b["model_fits"]["gee_logistic"]
    assert fa["coef"] == pytest.approx(fb["coef"], rel=1e-8, abs=1e-10)
    assert fa["robust_se"] == pytest.approx(fb["robust_se"], rel=1e-8, abs=1e-10)
    assert fa["diagnostics"]["exchangeable_alpha"] == pytest.approx(
        fb["diagnostics"]["exchangeable_alpha"], rel=1e-8, abs=1e-10
    )

    mixed = df.copy()
    mixed.loc[mixed["cluster"] == "C000", "cluster"] = "001"
    mixed.loc[mixed["cluster"] == "C001", "cluster"] = 1
    # "001" (str) and 1 (int) must remain distinct clusters.
    _s3, c = _run(mixed, tmp_path, plan, data_name="mixed.csv")
    assert c["model_fits"]["gee_logistic"]["diagnostics"]["n_clusters"] == 40
    keys = ac.cluster_identities(["001", 1, "001", 1])
    assert keys[0] != keys[1]
    assert keys[0] == keys[2]


@requires_stats_stack
def test_id_var_equal_cluster_var_is_allowed(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    plan = gee_plan(id_var="cluster", confounding_strategy="multivariable", covariates=["z"])
    _spec, result = _run(df, tmp_path, plan, data_name="id.csv")
    assert result["provenance"]["independence"] == "clustered_exchangeable_gee"
    assert result["execution_status"] == "complete"
    assert result["analysis_spec"]["id_var"] == "cluster"
    diag = result["model_fits"]["gee_logistic"]["diagnostics"]
    assert diag["id_var"] == "cluster"
    assert diag["n_ids"] == diag["n_clusters"]


@requires_stats_stack
def test_absent_id_var_column_is_rejected(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    plan = gee_plan(id_var="missing_patient_id")
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="id_var") as err:
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "noid.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )
    assert "missing from the extract" in str(err.value)
    assert PHI not in str(err.value)


@requires_stats_stack
def test_distinct_unique_id_var_is_reported(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows()
    for i, row in enumerate(rows):
        row["pid"] = f"P{i:03d}"
    df = pd.DataFrame(rows)
    plan = gee_plan(id_var="pid", confounding_strategy="multivariable", covariates=["z"])
    _spec, result = _run(df, tmp_path, plan, data_name="pid.csv")
    assert result["analysis_spec"]["id_var"] == "pid"
    assert result["analysis_spec"]["cluster_var"] == "cluster"
    diag = result["model_fits"]["gee_logistic"]["diagnostics"]
    assert diag["n_ids"] == 200
    assert diag["n_rows"] == 200
    assert diag["n_clusters"] == 40
    assert result["provenance"]["independence"] == "clustered_exchangeable_gee"


@requires_stats_stack
def test_missing_or_duplicate_distinct_id_var_is_rejected(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows()
    for i, row in enumerate(rows):
        row["pid"] = f"P{i:03d}"
    rows[4]["pid"] = None
    df = pd.DataFrame(rows)
    plan = gee_plan(id_var="pid")
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="invalid IDs") as err:
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "misspid.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )
    assert PHI not in str(err.value)
    assert "P004" not in str(err.value)

    rows2 = clustered_binary_rows()
    for i, row in enumerate(rows2):
        row["pid"] = f"P{i:03d}"
    rows2[7]["pid"] = rows2[3]["pid"]
    df2 = pd.DataFrame(rows2)
    with pytest.raises(ac.AnalysisContractError, match="dependence"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df2, counts={"total": len(df2)},
            data_path=str(tmp_path / "duppid.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_complete_case_reports_analytic_cluster_and_id_counts(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows()
    for i, row in enumerate(rows):
        row["pid"] = f"P{i:03d}"
    rows[0]["z"] = None
    rows[1]["z"] = None
    df = pd.DataFrame(rows)
    plan = gee_plan(
        id_var="pid",
        confounding_strategy="multivariable",
        covariates=["z"],
        missing_data="complete_case",
    )
    _spec, result = _run(df, tmp_path, plan, data_name="cc-id.csv")
    assert result["provenance"]["n_original"] == 200
    assert result["provenance"]["n_excluded"] == 2
    assert result["provenance"]["n_analyzed"] == 198
    diag = result["model_fits"]["gee_logistic"]["diagnostics"]
    assert diag["n_rows"] == 198
    assert diag["n_ids"] == 198
    assert diag["n_clusters"] == 40
    assert result["analysis_spec"]["id_var"] == "pid"


@requires_stats_stack
def test_gee_id_var_cannot_overlap_analysis_columns(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    plan = gee_plan(id_var="exposed")
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="analysis column"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "role.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_missing_cluster_fails_even_with_complete_case(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows()
    rows[3]["cluster"] = None
    rows[3]["z"] = None
    df = pd.DataFrame(rows)
    plan = gee_plan(
        confounding_strategy="multivariable",
        covariates=["z"],
        missing_data="complete_case",
    )
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="cluster") as err:
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "x.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )
    assert PHI not in str(err.value)


@requires_stats_stack
def test_missing_cluster_does_not_echo_phi(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows()
    rows[4]["cluster"] = PHI
    # PHI is a non-missing label; force a missing token instead and keep PHI nearby.
    rows[5]["cluster"] = None
    df = pd.DataFrame(rows)
    plan = gee_plan()
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="cluster") as err:
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "phi.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )
    text = str(err.value)
    assert PHI not in text
    assert "C000" not in text


@requires_stats_stack
def test_no_cluster_and_one_cluster_fail(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    with pytest.raises(ac.AnalysisContractError, match="cluster_var"):
        ac.validate_plan(gee_plan(cluster_var=None), purpose="execute")
    one = df.copy()
    one["cluster"] = "only"
    plan = gee_plan()
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="cluster"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=one, counts={"total": len(one)},
            data_path=str(tmp_path / "one.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_few_cluster_caution_not_a_guarantee_at_30(tmp_path):
    import pandas as pd

    few = pd.DataFrame(clustered_binary_rows(n_clusters=8, size=6, seed=11))
    plan = gee_plan(confounding_strategy="multivariable", covariates=["z"])
    _s, result = _run(few, tmp_path, plan, data_name="few.csv")
    diag = result["model_fits"]["gee_logistic"]["diagnostics"]
    assert diag["n_clusters"] == 8
    assert diag["small_cluster_caution"] is True
    assert diag["few_cluster_inference"] == "not_calibrated"
    assert diag["interval_method"] == "asymptotic_cluster_wald"
    assert result["execution_status"] == "complete"

    thirty = pd.DataFrame(clustered_binary_rows(n_clusters=30, size=5, seed=13))
    _s2, result30 = _run(thirty, tmp_path, plan, data_name="thirty.csv")
    d30 = result30["model_fits"]["gee_logistic"]["diagnostics"]
    assert d30["n_clusters"] == 30
    assert d30["small_cluster_caution"] is False


@requires_stats_stack
def test_constant_outcome_and_exposure_fail(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    plan = gee_plan()
    spec = ac.validate_plan(plan, purpose="execute")
    ally = df.copy()
    ally["event"] = 1
    with pytest.raises(ac.AnalysisContractError, match="variation|binary|converge|singular|arm"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=ally, counts={"total": len(ally)},
            data_path=str(tmp_path / "y.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )
    allx = df.copy()
    allx["exposed"] = 1
    with pytest.raises(ac.AnalysisContractError, match="arm|variation|singular"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=allx, counts={"total": len(allx)},
            data_path=str(tmp_path / "x.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_singular_design_fails(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    df["z_dup"] = df["z"]
    plan = gee_plan(
        confounding_strategy="multivariable",
        covariates=["z", "z_dup"],
    )
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="singular"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "sing.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


@requires_stats_stack
def test_nonconvergence_and_invalid_sandwich_fail(tmp_path, monkeypatch):
    import pandas as pd
    import statsmodels.api as sm

    df = pd.DataFrame(clustered_binary_rows())
    plan = gee_plan(confounding_strategy="multivariable", covariates=["z"])
    spec = ac.validate_plan(plan, purpose="execute")
    original = sm.GEE.fit

    def not_converged(self, *args, **kwargs):
        res = original(self, *args, **kwargs)
        res.converged = False
        return res

    monkeypatch.setattr(sm.GEE, "fit", not_converged)
    with pytest.raises(ac.AnalysisContractError, match="converge"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "nc.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )

    def nan_sandwich(self, *args, **kwargs):
        import numpy as np

        res = original(self, *args, **kwargs)
        res.cov_robust = np.full_like(res.cov_robust, np.nan)
        return res

    monkeypatch.setattr(sm.GEE, "fit", nan_sandwich)
    with pytest.raises(ac.AnalysisContractError, match="sandwich|nonfinite"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "sand.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


def test_unsupported_controls_are_rejected():
    with pytest.raises(ac.AnalysisContractError, match="clustered"):
        ac.validate_plan(
            {
                "primary_method": "logistic",
                "engine": "python",
                "cluster_var": "site",
                "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
            },
            purpose="execute",
        )
    with pytest.raises(ac.AnalysisContractError, match="unsupported|not executable"):
        ac.validate_plan(gee_plan(weights={"weight_var": "w"}), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="unsupported|not executable"):
        ac.validate_plan(gee_plan(bootstrap=True), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="unsupported|not executable"):
        ac.validate_plan(gee_plan(uncertainty={"method": "bootstrap", "reps": 20}), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="unsupported|formula"):
        ac.validate_plan(gee_plan(formula="event ~ exposed"), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="missing_data"):
        ac.validate_plan(gee_plan(missing_data="mice"), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="population-averaged OR"):
        ac.validate_plan(gee_plan(estimand={"measure": "RR"}), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="population_averaged"):
        ac.validate_plan(gee_plan(estimand={"target": "ATE"}), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="time horizon"):
        ac.validate_plan(gee_plan(estimand={"time_var": "fu"}), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="sensitivity"):
        ac.validate_plan(gee_plan(sensitivity=["evalue"]), purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="unknown|not executable"):
        ac.validate_plan(
            {
                "primary_method": "logistic",
                "engine": "python",
                "estimand": {
                    "exposure_var": "exposed",
                    "outcome_var": "event",
                    "measure": "OR",
                    "target": "population_averaged",
                },
            },
            purpose="execute",
        )


@requires_stats_stack
def test_complete_case_exclusions_and_analytic_counts(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows()
    rows[0]["z"] = None
    rows[1]["z"] = None
    df = pd.DataFrame(rows)
    plan = gee_plan(
        confounding_strategy="multivariable",
        covariates=["z"],
        missing_data="complete_case",
    )
    _spec, result = _run(df, tmp_path, plan, data_name="cc.csv")
    assert result["provenance"]["n_original"] == 200
    assert result["provenance"]["n_excluded"] == 2
    assert result["provenance"]["n_analyzed"] == 198
    assert result["result_cells"]["n_total"]["value"] == 200
    assert result["result_cells"]["n_analyzed"]["value"] == 198
    assert result["result_cells"]["n_excluded"]["value"] == 2
    table = result["table1"]
    assert table["total"] == 198
    assert "events_exposed" in table
    assert result["model_fits"]["gee_logistic"]["diagnostics"]["n_rows"] == 198


@requires_stats_stack
def test_public_envelope_provenance_and_code_hash(tmp_path):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    plan = gee_plan(confounding_strategy="multivariable", covariates=["z"])
    spec, result = _run(df, tmp_path, plan, data_name="env.csv")
    assert result["execution_status"] == "complete"
    assert result["source"] == "rehearsal"
    assert result["watermark"].startswith("NOT REAL DATA")
    cells = result["result_cells"]
    assert set(cells) >= {"primary_estimate", "primary_ci_lower", "primary_ci_upper", "n_total", "n_analyzed"}
    assert result["results_sha256"] == ac.sha256_text(
        ac.canonical_dumps({k: v for k, v in result.items() if k != "results_sha256"})
    )
    here = Path(ac.__file__).resolve().parent
    with_gee = ac.sha256_sources([
        str(here / "analysis_contract.py"),
        str(here / "analysis_runner.py"),
        str(here / "binary_values.py"),
        str(here / "cohort_profile.py"),
        str(here / "gee_backend.py"),
    ])
    without = ac.sha256_sources([
        str(here / "analysis_contract.py"),
        str(here / "analysis_runner.py"),
        str(here / "binary_values.py"),
        str(here / "cohort_profile.py"),
    ])
    assert ac._code_sha256("python") == with_gee
    assert with_gee != without
    assert result["provenance"]["code_sha256"] == with_gee
    pkgs = result["model_fits"]["gee_logistic"]["diagnostics"]["packages"]
    assert "statsmodels" in pkgs and "numpy" in pkgs and "scipy" in pkgs
    assert spec["independence"] == "clustered_exchangeable_gee" or result["provenance"]["independence"] == "clustered_exchangeable_gee"


@requires_stats_stack
def test_real_mode_gates_unchanged(tmp_path, run_script):
    import pandas as pd

    df = pd.DataFrame(clustered_binary_rows())
    csv_path = tmp_path / "data.csv"
    df.to_csv(csv_path, index=False)
    plan_path = tmp_path / "plan.json"
    import json
    plan_path.write_text(json.dumps(gee_plan(confounding_strategy="multivariable", covariates=["z"])), encoding="utf-8")
    proc = run_script(
        "analysis_runner.py", "--mode", "real", "--project-dir", str(tmp_path),
        "--data-path", str(csv_path), "--plan-path", str(plan_path),
    )
    assert proc.returncode == 1
    assert "no gate approval record" in proc.stderr.lower()
    assert not (tmp_path / "analysis" / "real" / "results.json").exists()

    spec = ac.validate_plan(gee_plan(confounding_strategy="multivariable", covariates=["z"]), purpose="execute")
    result = ac.execute_analysis(
        source="real", sap_version="v0.1", spec=spec,
        plan=gee_plan(confounding_strategy="multivariable", covariates=["z"]),
        individual_df=df, counts=ar._counts_from_df(df),
        data_path=str(csv_path), plan_path=str(plan_path),
        output_dir=str(tmp_path), effects_fn=ar.compute_effects,
        aggregate_fn=ar.effect_from_counts,
    )
    assert result["source"] == "real"
    assert result["execution_status"] == "complete"
    assert "watermark" not in result


@requires_stats_stack
def test_singleton_clusters_without_pairs_fail(tmp_path):
    import pandas as pd

    rows = clustered_binary_rows(n_clusters=40, size=1, seed=3)
    df = pd.DataFrame(rows)
    plan = gee_plan()
    spec = ac.validate_plan(plan, purpose="execute")
    with pytest.raises(ac.AnalysisContractError, match="replication|cluster"):
        ac.execute_analysis(
            source="rehearsal", sap_version="v0.1", spec=spec, plan=plan,
            individual_df=df, counts={"total": len(df)},
            data_path=str(tmp_path / "iid.csv"), plan_path=None,
            output_dir=str(tmp_path), effects_fn=ar.compute_effects,
            aggregate_fn=ar.effect_from_counts,
        )


def _four_label_cluster_rows():
    """Nondegenerate 01/1/02/2 clusters. Default pandas inference collapses to 2."""
    import numpy as np

    labels = ["01", "1", "02", "2"]
    rng = np.random.default_rng(20260912)
    rows = []
    for i, label in enumerate(labels):
        u = rng.normal(0.35 * i, 0.9)
        for j in range(12):
            exposed = int((i + j) % 2)
            z = 0.15 * i + 0.04 * j
            eta = -0.55 + 0.85 * exposed + 0.4 * z + u
            event = int(rng.random() < 1.0 / (1.0 + math.exp(-eta)))
            rows.append({"exposed": exposed, "event": event, "site": label, "z": z})
    return rows


def _write_literal_csv(path: Path, rows):
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        writer.writerows(rows)
    return path


@requires_stats_stack
def test_run_rehearsal_csv_preserves_four_cluster_labels(tmp_path):
    import pandas as pd

    rows = _four_label_cluster_rows()
    csv_path = _write_literal_csv(tmp_path / "sites.csv", rows)
    collapsed = pd.read_csv(csv_path)
    assert collapsed["site"].nunique() == 2
    plan = gee_plan(
        cluster_var="site",
        id_var="site",
        confounding_strategy="multivariable",
        covariates=["z"],
    )
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    spec = ac.validate_plan(plan, purpose="execute")
    loaded, _counts = ar._load_data(str(csv_path), dtype=ar._gee_cluster_csv_dtype(spec))
    assert sorted(loaded["site"].astype(str).unique().tolist()) == ["01", "02", "1", "2"]
    ar._load_and_fit(str(csv_path), plan=plan)
    result = ar.run_rehearsal(
        project_dir=str(tmp_path),
        data_path=str(csv_path),
        sap_version="v0.1",
        plan_path=str(plan_path),
        output_dir=str(tmp_path / "rehearsal" / "analysis"),
    )
    diag = result["model_fits"]["gee_logistic"]["diagnostics"]
    assert diag["n_clusters"] == 4
    assert diag["n_ids"] == 4
    assert result["provenance"]["independence"] == "clustered_exchangeable_gee"
    assert result["analysis_spec"]["cluster_var"] == "site"
    assert result["analysis_spec"]["id_var"] == "site"
    assert result["execution_status"] == "complete"
    logistic = ac.validate_plan(
        {
            "primary_method": "logistic",
            "engine": "python",
            "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR"},
        },
        purpose="execute",
    )
    default_df, _ = ar._load_data(str(csv_path), dtype=ar._gee_cluster_csv_dtype(logistic))
    assert default_df["site"].nunique() == 2


@requires_stats_stack
def test_run_rehearsal_missing_cluster_csv_fails(tmp_path):
    rows = _four_label_cluster_rows()
    rows[3]["site"] = ""
    csv_path = _write_literal_csv(tmp_path / "missing-site.csv", rows)
    plan = gee_plan(cluster_var="site")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(SystemExit) as err:
        ar.run_rehearsal(
            project_dir=str(tmp_path),
            data_path=str(csv_path),
            sap_version="v0.1",
            plan_path=str(plan_path),
            output_dir=str(tmp_path / "rehearsal" / "analysis"),
        )
    assert err.value.code == 1
    assert not (tmp_path / "rehearsal" / "analysis" / "results.json").exists()


@requires_stats_stack
def test_run_rehearsal_csv_preserves_leading_zero_subject_ids(tmp_path):
    import pandas as pd

    rows = _four_label_cluster_rows()
    for i, row in enumerate(rows):
        if i == 0:
            row["pid"] = "01"
        elif i == 1:
            row["pid"] = "1"
        else:
            row["pid"] = f"{i + 10:02d}"
    csv_path = _write_literal_csv(tmp_path / "pids.csv", rows)
    collapsed = pd.read_csv(csv_path)
    assert collapsed["pid"].nunique() < len(rows)
    plan = gee_plan(
        cluster_var="site",
        id_var="pid",
        confounding_strategy="multivariable",
        covariates=["z"],
    )
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    spec = ac.validate_plan(plan, purpose="execute")
    loaded, _counts = ar._load_data(str(csv_path), dtype=ar._gee_cluster_csv_dtype(spec))
    pids = loaded["pid"].astype(str).tolist()
    assert "01" in pids and "1" in pids
    assert pids.count("01") == 1 and pids.count("1") == 1
    result = ar.run_rehearsal(
        project_dir=str(tmp_path),
        data_path=str(csv_path),
        sap_version="v0.1",
        plan_path=str(plan_path),
        output_dir=str(tmp_path / "rehearsal" / "analysis"),
    )
    diag = result["model_fits"]["gee_logistic"]["diagnostics"]
    assert diag["n_ids"] == len(rows)
    assert diag["n_clusters"] == 4
    assert result["analysis_spec"]["id_var"] == "pid"
    assert result["execution_status"] == "complete"
