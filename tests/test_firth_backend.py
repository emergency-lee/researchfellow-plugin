"""Firth logistic conditional OR: contract tests and independent numeric oracles.

Numeric expectations come from Haldane 2x2 algebra or a SciPy maximizer of
l(beta)+0.5 logdet(X'WX). logistf output is never copied as the expected value.
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

import pytest

import analysis_contract as ac
import r_backend as rb

from test_r_backend import base_plan, requires_r, write_confounding_csv

R_FIRTH_LIB = os.environ.get("RF_TEST_R_LIBRARY", "")
USER_R_LIB = str(Path.home() / ".researchfellow" / "r-library")
PHI = "SECRETPHI_FIRTH_TOKEN"
OR_TOL = 1e-6
LOG_TOL = 1e-6
PROFILE_TOL = 5e-4



@pytest.fixture(autouse=True)
def _firth_r_libs(monkeypatch):
    existing = os.environ.get("R_LIBS_USER", "")
    parts = [p for p in existing.split(os.pathsep) if p]
    for path in (R_FIRTH_LIB, USER_R_LIB):
        if path and path not in parts:
            parts.append(path)
    monkeypatch.setenv("R_LIBS_USER", os.pathsep.join(parts))


def firth_plan(**overrides):
    plan = {
        "primary_method": "firth_logistic",
        "engine": "r",
        "confounding_strategy": "none",
        "covariates": [],
        "missing_data": "error",
        "estimand": {
            "exposure_var": "exposed",
            "outcome_var": "event",
            "measure": "OR",
            "target": "conditional",
        },
        "sensitivity": [],
    }
    plan.update(overrides)
    return plan


def write_counts_csv(path: Path, a: int, b: int, c: int, d: int, note: str | None = None) -> Path:
    rows = ["exposed,event" + (",note" if note is not None else "")]
    suffix = f",{note}" if note is not None else ""
    for _ in range(a):
        rows.append("1,1" + suffix)
    for _ in range(b):
        rows.append("1,0" + suffix)
    for _ in range(c):
        rows.append("0,1" + suffix)
    for _ in range(d):
        rows.append("0,0" + suffix)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def haldane_or(a: int, b: int, c: int, d: int) -> float:
    return ((a + 0.5) * (d + 0.5)) / ((b + 0.5) * (c + 0.5))


def _design(y, a, covariates=None):
    import numpy as np

    y = np.asarray(y, dtype=float)
    a = np.asarray(a, dtype=float)
    cols = [np.ones(len(y)), a]
    if covariates:
        for col in covariates:
            cols.append(np.asarray(col, dtype=float))
    return np.column_stack(cols), y


def firth_loglik(beta, X, y):
    import numpy as np

    eta = np.clip(X @ beta, -50.0, 50.0)
    p = 1.0 / (1.0 + np.exp(-eta))
    p = np.clip(p, 1e-15, 1.0 - 1e-15)
    ll = float(np.sum(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))
    w = p * (1.0 - p)
    xtwx = X.T @ (w[:, None] * X)
    sign, logdet = np.linalg.slogdet(xtwx)
    if sign <= 0:
        return -math.inf
    return ll + 0.5 * float(logdet)


def firth_mle(X, y):
    import numpy as np
    from scipy.optimize import minimize

    k = X.shape[1]

    def nll(beta):
        value = firth_loglik(beta, X, y)
        if not math.isfinite(value):
            return 1e12
        return -value

    start = np.zeros(k)
    result = minimize(nll, start, method="BFGS", options={"gtol": 1e-14, "maxiter": 800})
    beta0 = result.x if np.all(np.isfinite(result.x)) else start
    polished = minimize(nll, beta0, method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-14, "fatol": 1e-14})
    beta = np.asarray(polished.x if polished.fun <= nll(beta0) else beta0, dtype=float)
    return beta, firth_loglik(beta, X, y)


def profile_ll(gamma, j, X, y, beta_start):
    import numpy as np
    from scipy.optimize import minimize

    k = X.shape[1]
    if k == 1:
        return firth_loglik(np.array([gamma], dtype=float), X, y)
    mask = np.ones(k, dtype=bool)
    mask[j] = False

    def nll(other):
        beta = np.empty(k)
        beta[j] = gamma
        beta[mask] = other
        value = firth_loglik(beta, X, y)
        if not math.isfinite(value):
            return 1e12
        return -value

    result = minimize(nll, beta_start[mask], method="BFGS", options={"gtol": 1e-14, "maxiter": 400})
    other0 = result.x if np.all(np.isfinite(result.x)) else beta_start[mask]
    polished = minimize(nll, other0, method="Nelder-Mead", options={"maxiter": 2000, "xatol": 1e-14, "fatol": 1e-14})
    other = polished.x if polished.fun <= nll(other0) else other0
    beta = np.empty(k)
    beta[j] = gamma
    beta[mask] = other
    return firth_loglik(beta, X, y)


def profile_ci(X, y, j, beta_hat, ll_hat, alpha=0.05):
    from scipy.optimize import brentq
    from scipy.stats import chi2

    target = ll_hat - float(chi2.ppf(1.0 - alpha, 1)) / 2.0

    def g(gamma):
        return profile_ll(gamma, j, X, y, beta_hat) - target

    center = float(beta_hat[j])
    step = max(0.25, 0.25 * abs(center))
    lo_hi = [None, None]
    for sign, slot in ((-1, 0), (1, 1)):
        far = center
        last = g(center)
        found = None
        for _ in range(80):
            far = far + sign * step
            cur = g(far)
            if last >= 0 and cur < 0:
                found = brentq(g, min(center, far), max(center, far))
                break
            last = cur
            step *= 1.35
        if found is None:
            raise RuntimeError("profile root not bracketed")
        lo_hi[slot] = found
        step = max(0.25, 0.25 * abs(center))
    return float(lo_hi[0]), float(lo_hi[1])


def probe_logistf():
    rscript = rb._rscript_path()
    if rscript is None:
        return False, "Rscript missing"
    env = rb.r_subprocess_env()
    import subprocess

    proc = subprocess.run(
        [rscript, "--vanilla", "-e", "cat(requireNamespace('logistf', quietly=TRUE))"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    ok = proc.stdout.strip().endswith("TRUE")
    detail = f"rc={proc.returncode} stdout={proc.stdout!r} stderr={proc.stderr!r} R_LIBS_USER={env.get('R_LIBS_USER')!r}"
    return ok, detail


_LOGISTF_PROBE = None


def wait_for_logistf(timeout_sec: float = 45.0):
    global _LOGISTF_PROBE
    if _LOGISTF_PROBE is not None:
        return _LOGISTF_PROBE
    deadline = time.time() + timeout_sec
    last = "not probed"
    while time.time() < deadline:
        ok, last = probe_logistf()
        if ok:
            _LOGISTF_PROBE = (True, last)
            return _LOGISTF_PROBE
        time.sleep(3)
    _LOGISTF_PROBE = (False, last)
    return _LOGISTF_PROBE


def require_logistf():
    ok, detail = wait_for_logistf()
    if not ok:
        pytest.fail(f"logistf not available for numeric execution; not treating skip as support. {detail}")


def prepend_engine(tmp_path: Path, preamble: str) -> Path:
    dest = tmp_path / "rf_binary_analysis_injected.R"
    dest.write_text(preamble + "\n" + rb.ENGINE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


def json_blob(payload) -> str:
    return json.dumps(payload)


def _chi2_95():
    from scipy.stats import chi2

    return float(chi2.ppf(0.95, 1))


def test_chi2_constant_matches_scipy():
    value = _chi2_95()
    assert 3.84 < value < 3.85


def test_firth_matrix_four_rows_only():
    keys = {
        (r["primary_method"], r["confounding_strategy"], r["missing_data"], r["measure"], r["target"], r["uncertainty"])
        for r in rb.supported_matrix()
    }
    firth = {k for k in keys if k[0] == "firth_logistic"}
    assert firth == {
        ("firth_logistic", "none", "error", "OR", "conditional", "firth_profile_likelihood"),
        ("firth_logistic", "none", "complete_case", "OR", "conditional", "firth_profile_likelihood"),
        ("firth_logistic", "multivariable", "error", "OR", "conditional", "firth_profile_likelihood"),
        ("firth_logistic", "multivariable", "complete_case", "OR", "conditional", "firth_profile_likelihood"),
    }


def test_firth_default_uncertainty_and_logistic_wald_unchanged():
    firth_cfg = rb.validate_plan(firth_plan())
    assert firth_cfg["primary_method"] == "firth_logistic"
    assert firth_cfg["variance"] == "firth_profile_likelihood"
    assert firth_cfg["measure"] == "OR"
    assert firth_cfg["target"] == "conditional"
    assert firth_cfg["bootstrap_reps"] == 0
    logit_cfg = rb.validate_plan(base_plan())
    assert logit_cfg["primary_method"] == "logistic"
    assert logit_cfg["variance"] == "glm_wald"
    assert logit_cfg["bootstrap_reps"] == 0


@pytest.mark.parametrize(
    "kwargs,code",
    [
        ({"uncertainty": {"method": "glm_wald"}}, "unsupported_variance"),
        ({"uncertainty": {"method": "wald"}}, "unsupported_variance"),
        ({"variance": "sandwich_hc0"}, "unsupported_variance"),
        ({"uncertainty": {"method": "bootstrap", "reps": 2000, "seed": 1}}, "unsupported_variance"),
        ({"uncertainty": {"method": "firth_profile_likelihood", "reps": 40}}, "unsupported_variance"),
        ({"uncertainty": {"method": "firth_profile_likelihood", "seed": 1}}, "unsupported_variance"),
        ({"test_mode": True}, "unsupported_variance"),
        ({"weighting": {"stabilized": True}}, "weighting_irrelevant"),
        ({"cluster_var": "site"}, "clusters_unsupported"),
        ({"missing_data": "mice"}, "unsupported_mice"),
        ({"confounding_strategy": "gcomp", "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "RD", "target": "ATE"}}, "unsupported_confounding_strategy"),
        ({"estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "ATE"}}, "conditional_or_rejects_marginal_target"),
        ({"formula": "event ~ exposed"}, "unsafe_plan_field"),
        ({"sensitivity": ["e_value"]}, "unsupported_sensitivity"),
        ({"cluster_var": "id"}, "clusters_unsupported"),
    ],
)
def test_firth_rejects_incompatible_controls(kwargs, code):
    plan = firth_plan(**kwargs)
    with pytest.raises(rb.UnsupportedRAnalysis) as exc:
        rb.validate_plan(plan)
    assert exc.value.code == code
    out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
    assert out["primary"]["status"] == "unsupported"
    assert out["primary"]["diagnostics"]["reason"] == code
    assert out["primary"]["estimate"] is None


def test_firth_emit_is_candidate_not_execution():
    script = rb.emit_r_script(firth_plan())
    assert "NOT verified by emission" in script
    assert "firth_logistic" in script
    assert "eval(parse" not in script
    assert "AUTHORITATIVE" not in script


def test_analysis_contract_python_engine_rejects_firth():
    with pytest.raises(ac.AnalysisContractError):
        ac.validate_plan(firth_plan(engine="python"), purpose="execute")


def test_analysis_contract_r_engine_accepts_firth_plan():
    spec = ac.validate_plan(firth_plan(), purpose="execute")
    assert spec["engine"] == "r"
    assert spec["primary_method"] == "firth_logistic"


def test_haldane_hand_check_algebra():
    # 8/2 vs 3/7 plus half-cell correction.
    assert haldane_or(8, 2, 3, 7) == pytest.approx((8.5 * 7.5) / (2.5 * 3.5), abs=1e-15)
    assert haldane_or(10, 0, 0, 10) == pytest.approx((10.5 * 10.5) / (0.5 * 0.5), abs=1e-15)


def test_scipy_oracle_matches_haldane_2x2():
    import numpy as np

    a, b, c, d = 8, 2, 3, 7
    y = np.array([1] * a + [0] * b + [1] * c + [0] * d, dtype=float)
    exp = np.array([1] * (a + b) + [0] * (c + d), dtype=float)
    X, yv = _design(y, exp)
    beta, ll = firth_mle(X, yv)
    assert math.exp(beta[1]) == pytest.approx(haldane_or(a, b, c, d), rel=1e-6, abs=1e-8)
    lo, hi = profile_ci(X, yv, 1, beta, ll)
    assert lo < beta[1] < hi
    half = _chi2_95() / 2.0
    g_lo = profile_ll(lo, 1, X, yv, beta) - (ll - half)
    g_hi = profile_ll(hi, 1, X, yv, beta) - (ll - half)
    assert abs(g_lo) < 1e-6
    assert abs(g_hi) < 1e-6


def _run_firth(path: Path, tmp_path: Path, **plan_kw):
    return rb.run_r_analysis(firth_plan(**plan_kw), str(path), str(tmp_path))


@requires_r
def test_missing_logistf_injected_requireNamespace(tmp_path, monkeypatch):
    preamble = """
requireNamespace <- function(package, quietly = TRUE, ...) {
  if (identical(as.character(package), "logistf")) return(FALSE)
  base::requireNamespace(package, quietly = quietly, ...)
}
"""
    monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
    data = write_counts_csv(tmp_path / "d.csv", 8, 2, 3, 7)
    out = _run_firth(data, tmp_path / "out")
    blob = json_blob(out)
    assert PHI not in blob
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "missing_r_package_logistf"
    assert out["primary"]["estimate"] is None


def _stub_fit_preamble(*, conv, pl_conv, pl_iter, maxit_pl=100):
    conv_csv = ",".join(str(x) for x in conv)
    pl_csv = ",".join(str(x) for x in pl_conv)
    return f"""
rf_firth_fit <- function(formula, data, plconf, control, plcontrol, ...) {{
  mm <- stats::model.matrix(formula, data)
  k <- ncol(mm)
  nms <- colnames(mm)
  coefs <- stats::setNames(rep(0.2, k), nms)
  ci.lo <- coefs - 0.5
  ci.hi <- coefs + 0.8
  pl.iter <- matrix(1, k, 3, dimnames = list(NULL, c("Lower", "Upper", "Null model")))
  pl.iter[{pl_iter[0]}, 1] <- {pl_iter[1]}
  pl.iter[{pl_iter[0]}, 2] <- {pl_iter[2]}
  pl.conv <- matrix(c({pl_csv}), nrow = 1, ncol = 4, byrow = TRUE)
  dimnames(pl.conv) <- list(as.list(plconf), c("lower, loglik","lower, beta","upper, loglik","upper, beta"))
  list(
    coefficients = coefs,
    ci.lower = ci.lo,
    ci.upper = ci.hi,
    conv = stats::setNames(c({conv_csv}), c("LL change","max abs score","beta change")),
    iter = c(full = 2, null = 1),
    loglik = c(full = -4.2, null = -8),
    n = nrow(data),
    y = data[[all.vars(formula)[1]]],
    method = "Penalized ML",
    method.ci = stats::setNames(rep("Profile Likelihood", k), nms),
    pl.iter = pl.iter,
    pl.conv = pl.conv,
    alpha = 0.05
  )
}}
"""


@requires_r
def test_finite_ci_does_not_prove_fit_convergence(tmp_path, monkeypatch):
    preamble = _stub_fit_preamble(conv=(1, 1, 1), pl_conv=(1e-8, 1e-8, 1e-8, 1e-8), pl_iter=(2, 1, 1))
    monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
    data = write_counts_csv(tmp_path / "d.csv", 8, 2, 3, 7, note=PHI)
    out = _run_firth(data, tmp_path / "out")
    blob = json_blob(out)
    assert PHI not in blob
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "firth_not_converged"
    assert out["primary"]["estimate"] is None


@requires_r
def test_finite_ci_does_not_prove_profile_convergence(tmp_path, monkeypatch):
    preamble = _stub_fit_preamble(conv=(1e-8, 1e-8, 1e-8), pl_conv=(1, 1, 1, 1), pl_iter=(2, 1, 1))
    monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
    data = write_counts_csv(tmp_path / "d.csv", 8, 2, 3, 7, note=PHI)
    out = _run_firth(data, tmp_path / "out")
    blob = json_blob(out)
    assert PHI not in blob
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "firth_profile_not_converged"
    assert out["primary"]["estimate"] is None


@requires_r
def test_haldane_2x2_matches_r_and_independent_profile(tmp_path):
    require_logistf()
    import numpy as np

    a, b, c, d = 8, 2, 3, 7
    data = write_counts_csv(tmp_path / "d.csv", a, b, c, d)
    out = _run_firth(data, tmp_path / "out")
    assert out["primary"]["status"] == "ok", out
    expected_or = haldane_or(a, b, c, d)
    assert out["primary"]["estimate"] == pytest.approx(expected_or, rel=OR_TOL, abs=1e-10)
    assert out["primary"]["effect_measure"] == "OR"
    assert out["primary"]["n"] == a + b + c + d
    assert out["primary"]["events"] == a + c
    y = np.array([1] * a + [0] * b + [1] * c + [0] * d, dtype=float)
    exp = np.array([1] * (a + b) + [0] * (c + d), dtype=float)
    X, yv = _design(y, exp)
    beta, ll = firth_mle(X, yv)
    lo, hi = profile_ci(X, yv, 1, beta, ll)
    assert math.exp(lo) < math.exp(hi)
    assert abs(math.exp(hi) - math.exp(lo)) != pytest.approx(2 * 1.96 * 0, abs=0)
    # Profile interval need not be symmetric on the OR scale.
    assert out["primary"]["ci_lower"] == pytest.approx(math.exp(lo), rel=PROFILE_TOL, abs=1e-6)
    assert out["primary"]["ci_upper"] == pytest.approx(math.exp(hi), rel=PROFILE_TOL, abs=1e-6)
    assert out["diagnostics"]["log_or_coef"] == pytest.approx(beta[1], rel=LOG_TOL, abs=1e-8)
    assert out["diagnostics"]["variance_method"] == "firth_profile_likelihood"
    assert out["diagnostics"]["fit_converged"] is True
    assert out["diagnostics"]["profile_converged"] is True
    assert out["diagnostics"]["estimator"] == "firth_logistic"
    assert out["software"]["packages"]["logistf"]
    assert out["result_cells"]["log_or"]["value"] == pytest.approx(beta[1], rel=LOG_TOL, abs=1e-8)
    assert out["result_cells"]["events"]["value"] == a + c
    # Product CI is exp(profile bounds), already matched to the SciPy roots above.


@requires_r
def test_complete_separation_finite_or_and_ordinary_logistic_fails(tmp_path):
    require_logistf()
    import numpy as np

    a, b, c, d = 10, 0, 0, 10
    data = write_counts_csv(tmp_path / "sep.csv", a, b, c, d, note=PHI)
    firth = _run_firth(data, tmp_path / "firth")
    blob = json_blob(firth)
    assert PHI not in blob
    assert firth["primary"]["status"] == "ok", firth
    expected = haldane_or(a, b, c, d)
    assert firth["primary"]["estimate"] == pytest.approx(expected, rel=1e-5, abs=1e-8)
    assert math.isfinite(firth["primary"]["ci_lower"])
    assert math.isfinite(firth["primary"]["ci_upper"])
    y = np.array([1] * a + [0] * b + [1] * c + [0] * d, dtype=float)
    exp = np.array([1] * (a + b) + [0] * (c + d), dtype=float)
    X, yv = _design(y, exp)
    beta, ll = firth_mle(X, yv)
    lo, hi = profile_ci(X, yv, 1, beta, ll)
    assert firth["primary"]["ci_lower"] == pytest.approx(math.exp(lo), rel=1e-3, abs=1e-6)
    assert firth["primary"]["ci_upper"] == pytest.approx(math.exp(hi), rel=1e-3, abs=1e-6)
    ordinary = rb.run_r_analysis(base_plan(confounding_strategy="none", covariates=[]), str(data), str(tmp_path / "glm"))
    assert ordinary["primary"]["status"] == "failed"
    assert ordinary["primary"]["diagnostics"]["reason"] in {
        "separation",
        "glm_not_converged",
        "nonfinite_coef",
        "nonfinite_estimate",
        "singular_fit",
        "vcov_failed",
    }
    assert ordinary["primary"]["estimate"] is None
    assert PHI not in json_blob(ordinary)


@requires_r
def test_adjusted_covariate_matches_scipy_oracle(tmp_path):
    require_logistf()
    import pandas as pd

    data = write_confounding_csv(tmp_path / "adj.csv")
    out = _run_firth(
        data,
        tmp_path / "out",
        confounding_strategy="multivariable",
        covariates=["age"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
    )
    assert out["primary"]["status"] == "ok", out
    df = pd.read_csv(data)
    X, y = _design(df["event"], df["exposed"], [df["age"]])
    beta, ll = firth_mle(X, y)
    lo, hi = profile_ci(X, y, 1, beta, ll)
    assert out["primary"]["estimate"] == pytest.approx(math.exp(beta[1]), rel=OR_TOL, abs=1e-8)
    assert out["primary"]["ci_lower"] == pytest.approx(math.exp(lo), rel=PROFILE_TOL, abs=1e-5)
    assert out["primary"]["ci_upper"] == pytest.approx(math.exp(hi), rel=PROFILE_TOL, abs=1e-5)
    assert out["diagnostics"]["n_analyzed"] == 200
    assert out["diagnostics"]["events_exposed"] + out["diagnostics"]["events_unexposed"] == out["primary"]["events"]


@requires_r
def test_missingness_policies_and_n_event_reconciliation(tmp_path):
    require_logistf()
    path = write_confounding_csv(tmp_path / "miss.csv")
    text = path.read_text(encoding="utf-8").rstrip("\n") + "\n1,,0\n"
    path.write_text(text, encoding="utf-8")
    blocked = _run_firth(
        path,
        tmp_path / "err",
        confounding_strategy="multivariable",
        covariates=["age"],
        missing_data="error",
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
    )
    assert blocked["primary"]["status"] == "failed"
    assert blocked["primary"]["diagnostics"]["reason"] == "missing_values_present"
    ok = _run_firth(
        path,
        tmp_path / "cc",
        confounding_strategy="multivariable",
        covariates=["age"],
        missing_data="complete_case",
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
    )
    assert ok["primary"]["status"] == "ok", ok
    assert ok["diagnostics"]["n_original"] == 201
    assert ok["diagnostics"]["n_analyzed"] == 200
    assert ok["diagnostics"]["n_excluded_missing"] == 1
    assert ok["primary"]["n"] == 200
    assert ok["primary"]["events"] == 18 + 82
    assert ok["diagnostics"]["n_exposed"] == 100
    assert ok["diagnostics"]["events_exposed"] == 18
    assert ok["diagnostics"]["events_unexposed"] == 82


@requires_r
def test_rank_deficient_all_outcome_all_exposure(tmp_path):
    require_logistf()
    path = tmp_path / "rank.csv"
    path.write_text(
        "exposed,event,age,age2,note\n"
        + "\n".join(f"1,1,0,0,{PHI}" for _ in range(5))
        + "\n"
        + "\n".join(f"0,0,1,1,{PHI}" for _ in range(5))
        + "\n",
        encoding="utf-8",
    )
    rank = _run_firth(
        path,
        tmp_path / "rank",
        confounding_strategy="multivariable",
        covariates=["age", "age2"],
        estimand={"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
    )
    assert PHI not in json_blob(rank)
    assert rank["primary"]["status"] == "failed"
    assert rank["primary"]["diagnostics"]["reason"] == "singular_fit"

    all_y = tmp_path / "ally.csv"
    all_y.write_text("exposed,event,note\n1,1," + PHI + "\n0,1," + PHI + "\n1,1," + PHI + "\n0,1," + PHI + "\n", encoding="utf-8")
    out_y = _run_firth(all_y, tmp_path / "ally")
    assert PHI not in json_blob(out_y)
    assert out_y["primary"]["status"] == "failed"
    assert out_y["primary"]["diagnostics"]["reason"] == "outcome_no_variation"

    all_a = tmp_path / "alla.csv"
    all_a.write_text("exposed,event,note\n1,1," + PHI + "\n1,0," + PHI + "\n1,1," + PHI + "\n1,0," + PHI + "\n", encoding="utf-8")
    out_a = _run_firth(all_a, tmp_path / "alla")
    assert PHI not in json_blob(out_a)
    assert out_a["primary"]["status"] == "failed"
    assert out_a["primary"]["diagnostics"]["reason"] == "empty_exposure_arm"


@requires_r
def test_public_analysis_contract_result_cells_and_provenance(tmp_path):
    require_logistf()
    data = write_counts_csv(tmp_path / "d.csv", 8, 2, 3, 7)
    plan = firth_plan()
    spec = ac.validate_plan(plan, purpose="execute")
    result = ac.execute_analysis(
        source="rehearsal",
        sap_version="v0.1",
        spec=spec,
        plan=plan,
        individual_df=None,
        counts={},
        data_path=str(data),
        plan_path=None,
        output_dir=str(tmp_path / "ac"),
        effects_fn=lambda counts: {},
        aggregate_fn=lambda counts: {},
        watermark="NOT REAL DATA — REHEARSAL ONLY",
    )
    assert result["execution_status"] == "complete"
    assert result["analysis_spec"]["primary_method"] == "firth_logistic"
    assert result["analysis_spec"]["engine"] == "r"
    cells = result["result_cells"]
    assert cells["primary_estimate"]["value"] == pytest.approx(haldane_or(8, 2, 3, 7), rel=OR_TOL, abs=1e-10)
    assert cells["n_total"]["value"] == 20
    assert cells["n_analyzed"]["value"] == 20
    assert "log_or" in cells
    software = result["provenance"]["software"]
    assert software.get("packages", {}).get("logistf")
    assert "r_version" in software or software.get("language") == "R"
    fit = result["model_fits"]["firth_logistic"]
    assert fit["effect_measure"] == "OR"
    assert fit["diagnostics"]["variance_method"] == "firth_profile_likelihood"
    assert fit["diagnostics"]["fit_converged"] is True
    assert result["results_sha256"] == ac.sha256_text(
        ac.canonical_dumps({k: v for k, v in result.items() if k != "results_sha256"})
    )
