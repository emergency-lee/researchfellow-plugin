"""MICE + Rubin/Barnard-Rubin logistic conditional OR.

Numeric expectations are recomputed in Python from independently completed
datasets (direct mice call) plus statsmodels logistic and the Rubin formulas.
Engine output is never copied as the expected value.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import time
from pathlib import Path

import pytest

import analysis_contract as ac
import r_backend as rb

from test_r_backend import base_plan, requires_r, write_confounding_csv, _confounding_rows, statsmodels_logit_or, load_df

R_MI_LIB = os.environ.get("RF_TEST_R_LIBRARY", "")
USER_R_LIB = str(Path.home() / ".researchfellow" / "r-library")
PHI = "SECRETPHI_MI_TOKEN"
MI_SEED = 20260912
MI_M = 5
MI_MAXIT = 5
OR_TOL = 1e-5
LOG_TOL = 1e-6
CI_TOL = 5e-4
MISSING_AGE_ROWS = (3, 7, 12, 18, 25, 40, 55, 70, 90, 110, 130, 150, 170, 185, 199)


@pytest.fixture(autouse=True)
def _mi_r_libs(monkeypatch):
    existing = os.environ.get("R_LIBS_USER", "")
    parts = [p for p in existing.split(os.pathsep) if p]
    for path in (R_MI_LIB, USER_R_LIB):
        if path and path not in parts:
            parts.append(path)
    monkeypatch.setenv("R_LIBS_USER", os.pathsep.join(parts))


def mi_plan(**overrides):
    plan = base_plan(
        missing_data="mice",
        engine="r",
        imputation={"method": "pmm", "m": MI_M, "maxit": MI_MAXIT, "seed": MI_SEED},
        uncertainty={"method": "rubin_barnard_rubin"},
    )
    plan.update(overrides)
    return plan


_ORIGINAL_ENGINE = Path(rb.ENGINE_PATH).resolve()


def prepend_engine(tmp_path: Path, preamble: str) -> Path:
    dest = tmp_path / f"rf_binary_analysis_injected_{abs(hash(preamble)) & 0xFFFFFFFF:x}.R"
    dest.write_text(preamble + "\n" + _ORIGINAL_ENGINE.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


def json_blob(payload) -> str:
    return json.dumps(payload)


def write_missing_age_csv(path: Path, *, note: str | None = None, extra_numeric: bool = False) -> Path:
    rows = _confounding_rows(extra_numeric=extra_numeric)
    header = list(rows[0])
    if note is not None:
        header.append("note")
        rows[0] = header
        for i in range(1, len(rows)):
            rows[i] = list(rows[i]) + [note]
    for idx in MISSING_AGE_ROWS:
        # header is row 0; data rows are 1-indexed in the file, 0-indexed age col=2
        if 1 <= idx < len(rows):
            row = list(rows[idx])
            row[2] = ""
            rows[idx] = row
    path.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    return path


def probe_mice():
    rscript = rb._rscript_path()
    if rscript is None:
        return False, "Rscript missing"
    env = rb.r_subprocess_env()
    proc = subprocess.run(
        [rscript, "--vanilla", "-e", "cat(requireNamespace('mice', quietly=TRUE))"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    ok = proc.stdout.strip().endswith("TRUE")
    detail = f"rc={proc.returncode} stdout={proc.stdout!r} stderr={proc.stderr!r}"
    return ok, detail


_MICE_PROBE = None


def wait_for_mice(timeout_sec: float = 45.0):
    global _MICE_PROBE
    if _MICE_PROBE is not None:
        return _MICE_PROBE
    deadline = time.time() + timeout_sec
    last = "not probed"
    while time.time() < deadline:
        ok, last = probe_mice()
        if ok:
            _MICE_PROBE = (True, last)
            return _MICE_PROBE
        time.sleep(3)
    _MICE_PROBE = (False, last)
    return _MICE_PROBE


def require_mice():
    ok, detail = wait_for_mice()
    if not ok:
        pytest.fail(f"mice not available for numeric execution; not treating skip as support. {detail}")


def barnard_rubin_df(m: int, b: float, t: float, dfcom: float) -> float:
    lam = 0.0 if t == 0 else ((1.0 + 1.0 / m) * b) / t
    tmp = (1.0 - lam) * (1.0 + dfcom) * dfcom
    denom = (dfcom + 3.0) * (m - 1) + (lam ** 2) * tmp
    return (m - 1) * tmp / denom


def pool_rubin(betas, vars_, n: int, k: int):
    import numpy as np
    from scipy.stats import t as student_t

    betas = np.asarray(betas, dtype=float)
    vars_ = np.asarray(vars_, dtype=float)
    m = int(len(betas))
    qbar = float(betas.mean())
    ubar = float(vars_.mean())
    b = float(betas.var(ddof=1)) if m > 1 else 0.0
    ttot = ubar + (1.0 + 1.0 / m) * b
    df = barnard_rubin_df(m, b, ttot, n - k)
    se = math.sqrt(ttot)
    tcrit = float(student_t.ppf(0.975, df))
    lo = qbar - tcrit * se
    hi = qbar + tcrit * se
    return {
        "qbar": qbar,
        "ubar": ubar,
        "b": b,
        "t": ttot,
        "df": df,
        "lo": lo,
        "hi": hi,
        "or": math.exp(qbar),
        "or_lo": math.exp(lo),
        "or_hi": math.exp(hi),
        "mean_or": float(np.exp(betas).mean()),
        "fmi": 0.0 if ttot == 0 else ((1.0 + 1.0 / m) * b) / ttot,
    }


def statsmodels_log_or(df, y, a, x):
    sm = pytest.importorskip("statsmodels.api")
    cols = [a] + list(x)
    design = sm.add_constant(df[cols].astype(float), has_constant="add")
    fit = sm.Logit(df[y].astype(float), design).fit(disp=0)
    beta = float(fit.params[a])
    var = float(fit.cov_params().loc[a, a])
    k = int(design.shape[1])
    return beta, var, k


INDEPENDENT_MICE_R = r"""
args <- commandArgs(trailingOnly = TRUE)
data_path <- args[[1]]
out_dir <- args[[2]]
m <- as.integer(args[[3]])
maxit <- as.integer(args[[4]])
seed <- as.integer(args[[5]])
if (!requireNamespace("mice", quietly = TRUE)) {
  stop("missing_r_package_mice")
}
dat <- utils::read.csv(data_path, stringsAsFactors = FALSE, check.names = FALSE, fileEncoding = "UTF-8")
analytic <- dat[, c("event", "exposed", "age"), drop = FALSE]
analytic$event <- as.numeric(analytic$event)
analytic$exposed <- as.numeric(analytic$exposed)
analytic$age <- as.numeric(analytic$age)
meth <- c(event = "", exposed = "", age = "pmm")
pred <- matrix(1, 3, 3, dimnames = list(c("event", "exposed", "age"), c("event", "exposed", "age")))
diag(pred) <- 0
if (!any(is.na(analytic$age))) {
  meth[["age"]] <- ""
}
imp <- mice::mice(
  analytic,
  m = m,
  maxit = maxit,
  seed = seed,
  method = meth,
  predictorMatrix = pred,
  printFlag = FALSE
)
dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
for (i in seq_len(m)) {
  utils::write.csv(mice::complete(imp, i), file.path(out_dir, sprintf("imp_%02d.csv", i)), row.names = FALSE)
}
writeLines(as.character(nrow(imp$loggedEvents)), file.path(out_dir, "n_logged.txt"))
"""


def independent_mice_complete(data_path: Path, out_dir: Path, m: int = MI_M, maxit: int = MI_MAXIT, seed: int = MI_SEED) -> list[Path]:
    rscript = rb._rscript_path()
    if rscript is None:
        pytest.fail("Rscript missing")
    out_dir.mkdir(parents=True, exist_ok=True)
    script = out_dir / "independent_mice.R"
    script.write_text(INDEPENDENT_MICE_R, encoding="utf-8")
    proc = subprocess.run(
        [rscript, "--vanilla", str(script), str(data_path), str(out_dir), str(m), str(maxit), str(seed)],
        capture_output=True,
        text=True,
        env=rb.r_subprocess_env(),
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        pytest.fail(f"independent mice failed rc={proc.returncode} stderr={proc.stderr!r}")
    paths = [out_dir / f"imp_{i:02d}.csv" for i in range(1, m + 1)]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        pytest.fail(f"independent mice missing completes: {missing}")
    return paths


def python_pool_from_completes(paths: list[Path]):
    pandas = pytest.importorskip("pandas")
    betas = []
    vars_ = []
    k = None
    n = None
    events = None
    for path in paths:
        df = pandas.read_csv(path)
        if n is None:
            n = int(len(df))
            events = int(df["event"].astype(float).sum())
        beta, var, kk = statsmodels_log_or(df, "event", "exposed", ["age"])
        betas.append(beta)
        vars_.append(var)
        k = kk
    pooled = pool_rubin(betas, vars_, n, k)
    pooled["betas"] = betas
    pooled["vars"] = vars_
    pooled["n"] = n
    pooled["events"] = events
    pooled["k"] = k
    return pooled


def test_zero_b_barnard_rubin_df_formula():
    m = 5
    b = 0.0
    ubar = 0.04
    ttot = ubar
    n, k = 200, 3
    df = barnard_rubin_df(m, b, ttot, n - k)
    dfcom = n - k
    expected = dfcom * (dfcom + 1) / (dfcom + 3)
    assert df == pytest.approx(expected, abs=1e-12)
    pooled = pool_rubin([0.1] * m, [ubar] * m, n, k)
    assert pooled["b"] == pytest.approx(0.0, abs=1e-15)
    assert pooled["or"] == pytest.approx(math.exp(0.1), abs=1e-15)
    assert pooled["mean_or"] == pytest.approx(pooled["or"], abs=1e-15)


def test_average_or_differs_from_exp_mean_log():
    betas = [-0.4, -0.1, 0.05, 0.2, 0.55]
    vars_ = [0.05] * 5
    pooled = pool_rubin(betas, vars_, 200, 3)
    assert pooled["mean_or"] != pytest.approx(pooled["or"], rel=1e-6, abs=1e-8)
    assert pooled["or"] == pytest.approx(math.exp(sum(betas) / 5), abs=1e-15)


def test_mice_plan_rejects_incompatible_controls():
    cases = [
        (mi_plan(cluster_var="site"), "clusters_unsupported"),
        (mi_plan(weighting={"stabilized": True}), "weighting_irrelevant"),
        (mi_plan(uncertainty={"method": "glm_wald"}), "unsupported_variance"),
        (mi_plan(uncertainty={"method": "bootstrap", "reps": 2000, "seed": 1}), "unsupported_variance"),
        (mi_plan(variance="sandwich_hc0"), "unsupported_variance"),
        (mi_plan(uncertainty={"method": "rubin_barnard_rubin", "reps": 40}), "unsupported_variance"),
        (mi_plan(uncertainty={"method": "rubin_barnard_rubin", "seed": 1}), "unsupported_variance"),
        (mi_plan(test_mode=True), "unsupported_variance"),
        (mi_plan(imputation={"method": "pmm", "m": MI_M, "maxit": MI_MAXIT, "seed": MI_SEED, "ridge": 0.1}), "unknown_imputation_key"),
        (mi_plan(imputation={"method": "norm", "m": MI_M, "maxit": MI_MAXIT, "seed": MI_SEED}), "unsupported_imputation_method"),
        (mi_plan(imputation={"method": "pmm", "m": 1, "maxit": MI_MAXIT, "seed": MI_SEED}), "invalid_m"),
        (mi_plan(imputation={"method": "pmm", "m": 101, "maxit": MI_MAXIT, "seed": MI_SEED}), "invalid_m"),
        (mi_plan(imputation={"method": "pmm", "m": MI_M, "maxit": 0, "seed": MI_SEED}), "invalid_maxit"),
        (mi_plan(imputation={"method": "pmm", "m": MI_M, "maxit": MI_MAXIT, "seed": -1}), "invalid_seed"),
        (mi_plan(covariates=[]), "mice_requires_covariates"),
        (base_plan(imputation={"method": "pmm", "m": 5, "maxit": 2, "seed": 1}), "imputation_requires_mice"),
        (
            {
                "primary_method": "firth_logistic",
                "engine": "r",
                "confounding_strategy": "none",
                "covariates": [],
                "missing_data": "error",
                "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
                "imputation": {"method": "pmm", "m": 5, "maxit": 2, "seed": 1},
            },
            "imputation_requires_mice",
        ),
        (
            {
                "primary_method": "firth_logistic",
                "engine": "r",
                "confounding_strategy": "multivariable",
                "covariates": ["age"],
                "missing_data": "mice",
                "estimand": {"exposure_var": "exposed", "outcome_var": "event", "measure": "OR", "target": "conditional"},
            },
            "unsupported_mice",
        ),
        (mi_plan(formula="event ~ exposed + age"), "unsafe_plan_field"),
        (mi_plan(sensitivity=["e_value"]), "unsupported_sensitivity"),
        (mi_plan(options={"foo": 1}), "unsupported_options"),
    ]
    for plan, code in cases:
        with pytest.raises(rb.UnsupportedRAnalysis) as exc:
            rb.validate_plan(plan)
        assert exc.value.code == code, (code, exc.value.code, plan)
        out = rb.run_r_analysis(plan, "/nonexistent.csv", "/tmp")
        assert out["primary"]["status"] == "unsupported"
        assert out["primary"]["diagnostics"]["reason"] == code
        assert out["primary"]["estimate"] is None


def test_mice_emit_is_candidate_not_execution():
    script = rb.emit_r_script(mi_plan())
    assert "NOT verified by emission" in script
    assert "rubin_barnard_rubin" in script
    assert "eval(parse" not in script
    assert "AUTHORITATIVE" not in script


@requires_r
def test_pooled_or_matches_independent_mice_and_python_rubin(tmp_path):
    require_mice()
    data = write_missing_age_csv(tmp_path / "data.csv", note=PHI)
    completes = independent_mice_complete(data, tmp_path / "ind")
    expected = python_pool_from_completes(completes)
    out = rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "out"))
    blob = json_blob(out)
    assert PHI not in blob
    assert out["primary"]["status"] == "ok", out
    assert out["primary"]["effect_measure"] == "OR"
    assert out["primary"]["n"] == expected["n"] == 200
    assert out["primary"]["events"] == expected["events"] == 100
    assert out["diagnostics"]["pooling"]["log_or"] == pytest.approx(expected["qbar"], abs=LOG_TOL, rel=1e-5)
    assert out["primary"]["estimate"] == pytest.approx(expected["or"], abs=OR_TOL, rel=1e-5)
    assert out["primary"]["ci_lower"] == pytest.approx(expected["or_lo"], rel=CI_TOL, abs=1e-5)
    assert out["primary"]["ci_upper"] == pytest.approx(expected["or_hi"], rel=CI_TOL, abs=1e-5)
    assert expected["b"] > 0
    assert expected["mean_or"] != pytest.approx(expected["or"], rel=1e-10, abs=0)
    assert out["primary"]["estimate"] != pytest.approx(expected["mean_or"], rel=1e-10, abs=0)
    imps = out["diagnostics"]["imputations"]
    assert len(imps) == MI_M
    for i, row in enumerate(imps):
        assert row["index"] == i + 1
        assert row["log_or"] == pytest.approx(expected["betas"][i], abs=1e-5, rel=1e-4)
        assert row["variance"] == pytest.approx(expected["vars"][i], rel=1e-3, abs=1e-8)
        assert row["converged"] is True
    pooling = out["diagnostics"]["pooling"]
    assert pooling["method"] == "rubin_barnard_rubin"
    assert pooling["within_variance"] == pytest.approx(expected["ubar"], rel=1e-3, abs=1e-8)
    assert pooling["between_variance"] == pytest.approx(expected["b"], rel=1e-3, abs=1e-8)
    assert pooling["total_variance"] == pytest.approx(expected["t"], rel=1e-3, abs=1e-8)
    assert pooling["df"] == pytest.approx(expected["df"], rel=1e-3, abs=1e-4)
    assert pooling["fmi"] == pytest.approx(expected["fmi"], rel=1e-3, abs=1e-8)
    assert pooling["k"] == expected["k"]
    assert pooling["n"] == 200
    imp = out["diagnostics"]["imputation"]
    assert imp["method"] == "pmm"
    assert imp["m_requested"] == MI_M
    assert imp["m_attempted"] == MI_M
    assert imp["m_successful"] == MI_M
    assert imp["seed"] == MI_SEED
    assert imp["maxit"] == MI_MAXIT
    assert imp["no_missing_to_impute"] is False
    assert "not MAR justification" in imp["note"]
    assert out["software"]["packages"]["mice"]
    assert out["diagnostics"]["missing"]["covariates"]["age"] == len(MISSING_AGE_ROWS)
    assert out["diagnostics"]["missing"]["exposure"] == 0
    assert out["diagnostics"]["missing"]["outcome"] == 0
    assert "adequate" not in blob


@requires_r
def test_no_missing_limiting_case_zero_between(tmp_path):
    require_mice()
    data = write_confounding_csv(tmp_path / "complete.csv")
    out = rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "out"))
    assert out["primary"]["status"] == "ok", out
    df = load_df(data)
    or_hat, lo_z, hi_z, beta = statsmodels_logit_or(df, "event", "exposed", ["age"])
    assert out["primary"]["estimate"] == pytest.approx(or_hat, abs=OR_TOL)
    pooling = out["diagnostics"]["pooling"]
    assert pooling["between_variance"] == pytest.approx(0.0, abs=1e-12)
    assert out["diagnostics"]["imputation"]["no_missing_to_impute"] is True
    assert out["diagnostics"]["imputation"]["m_successful"] == MI_M
    n, k = 200, 3
    beta_sm, var_sm, k_sm = statsmodels_log_or(df, "event", "exposed", ["age"])
    expected = pool_rubin([beta_sm] * MI_M, [var_sm] * MI_M, n, k_sm)
    assert out["diagnostics"]["pooling"]["log_or"] == pytest.approx(expected["qbar"], abs=LOG_TOL)
    assert out["primary"]["ci_lower"] == pytest.approx(expected["or_lo"], rel=CI_TOL, abs=1e-5)
    assert out["primary"]["ci_upper"] == pytest.approx(expected["or_hi"], rel=CI_TOL, abs=1e-5)
    # t interval is not the glm Wald z interval
    assert out["primary"]["ci_lower"] != pytest.approx(lo_z, rel=1e-6, abs=1e-8)
    assert out["primary"]["n"] == 200
    assert out["primary"]["events"] == 100


@requires_r
def test_all_missing_and_no_donors_fail_without_phi(tmp_path):
    require_mice()
    all_miss = tmp_path / "allmiss.csv"
    rows = ["exposed,event,age,note"]
    for i in range(20):
        rows.append(f"{i % 2},{1 if i < 10 else 0},,{PHI}")
    all_miss.write_text("\n".join(rows) + "\n", encoding="utf-8")
    out = rb.run_r_analysis(mi_plan(), str(all_miss), str(tmp_path / "all"))
    assert PHI not in json_blob(out)
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "covariate_all_missing"
    assert out["primary"]["estimate"] is None

    one_obs = tmp_path / "onor.csv"
    rows = ["exposed,event,age,note"]
    for i in range(20):
        age = "1.25" if i == 0 else ""
        rows.append(f"{i % 2},{1 if i < 10 else 0},{age},{PHI}")
    one_obs.write_text("\n".join(rows) + "\n", encoding="utf-8")
    out2 = rb.run_r_analysis(mi_plan(), str(one_obs), str(tmp_path / "one"))
    assert PHI not in json_blob(out2)
    assert out2["primary"]["status"] == "failed"
    assert out2["primary"]["diagnostics"]["reason"] in {"covariate_no_donors", "covariate_constant"}
    assert out2["primary"]["estimate"] is None


@requires_r
def test_missing_outcome_or_exposure_not_imputed(tmp_path):
    require_mice()
    path = tmp_path / "miss_y.csv"
    rows = _confounding_rows()
    rows[4][1] = ""
    path.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    out = rb.run_r_analysis(mi_plan(), str(path), str(tmp_path / "y"))
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "missing_exposure_or_outcome"
    assert out["primary"]["estimate"] is None

    path_a = tmp_path / "miss_a.csv"
    rows = _confounding_rows()
    rows[4][0] = ""
    path_a.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    out_a = rb.run_r_analysis(mi_plan(), str(path_a), str(tmp_path / "a"))
    assert out_a["primary"]["status"] == "failed"
    assert out_a["primary"]["diagnostics"]["reason"] == "missing_exposure_or_outcome"


@requires_r
def test_failed_imputation_model_does_not_pool_remainder(tmp_path, monkeypatch):
    require_mice()
    preamble = """
rf_mice_fit_ok <- function(i, m) {
  if (as.integer(i) == 3L) return(FALSE)
  TRUE
}
"""
    monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
    data = write_missing_age_csv(tmp_path / "data.csv", note=PHI)
    out = rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "out"))
    blob = json_blob(out)
    assert PHI not in blob
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "glm_not_converged"
    assert out["primary"]["estimate"] is None
    extra = out["diagnostics"].get("imputation") or {}
    assert extra.get("m_attempted") == MI_M
    assert extra.get("m_successful") == 2
    assert extra.get("failed_index") == 3


@requires_r
def test_mice_logged_events_hard_vs_unclassified(tmp_path, monkeypatch):
    require_mice()

    def run_with(preamble: str):
        monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
        data = write_missing_age_csv(tmp_path / "data.csv", note=PHI)
        return rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "out"))

    collinear = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  imp$loggedEvents <- data.frame(it=0, im=0, dep="", meth="collinear", out="age", stringsAsFactors=FALSE)
  imp
}
"""
    out_c = run_with(collinear)
    assert PHI not in json_blob(out_c)
    assert out_c["primary"]["status"] == "failed"
    assert out_c["primary"]["diagnostics"]["reason"] == "mice_logged_collinear"
    assert out_c["primary"]["estimate"] is None

    constant = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  imp$loggedEvents <- data.frame(it=0, im=0, dep="", meth="constant", out="age", stringsAsFactors=FALSE)
  imp
}
"""
    out_k = run_with(constant)
    assert PHI not in json_blob(out_k)
    assert out_k["primary"]["status"] == "failed"
    assert out_k["primary"]["diagnostics"]["reason"] == "mice_logged_constant"

    other = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  imp$loggedEvents <- data.frame(it=0, im=0, dep="", meth="undocumented_event", out="", stringsAsFactors=FALSE)
  imp
}
"""
    out_u = run_with(other)
    assert PHI not in json_blob(out_u)
    assert out_u["primary"]["status"] == "failed"
    assert out_u["primary"]["diagnostics"]["reason"] == "mice_logged_event_unclassified"

    altered = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  imp$loggedEvents <- NULL
  meth <- imp$method
  meth[["event"]] <- "pmm"
  imp$method <- meth
  imp
}
"""
    out_a = run_with(altered)
    assert PHI not in json_blob(out_a)
    assert out_a["primary"]["status"] == "failed"
    assert out_a["primary"]["diagnostics"]["reason"] == "mice_predictor_altered"


@requires_r
def test_mice_method_and_predictor_labels_required(tmp_path, monkeypatch):
    require_mice()

    def run_with(preamble: str):
        monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
        data = write_missing_age_csv(tmp_path / "data.csv", note=PHI)
        return rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "out"))

    renamed_pred = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  nr <- nrow(imp$predictorMatrix)
  nc <- ncol(imp$predictorMatrix)
  dimnames(imp$predictorMatrix) <- list(
    paste0("badrow", seq_len(nr)),
    paste0("badcol", seq_len(nc))
  )
  imp
}
"""
    out_p = run_with(renamed_pred)
    blob_p = json_blob(out_p)
    assert PHI not in blob_p
    assert "badrow" not in blob_p
    assert "badcol" not in blob_p
    assert out_p["primary"]["status"] == "failed"
    assert out_p["primary"]["diagnostics"]["reason"] == "mice_predictor_altered"
    assert out_p["primary"]["estimate"] is None

    renamed_method = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  names(imp$method) <- paste0("badmeth", seq_along(imp$method))
  imp
}
"""
    out_m = run_with(renamed_method)
    blob_m = json_blob(out_m)
    assert PHI not in blob_m
    assert "badmeth" not in blob_m
    assert out_m["primary"]["status"] == "failed"
    assert out_m["primary"]["diagnostics"]["reason"] == "mice_predictor_altered"
    assert out_m["primary"]["estimate"] is None

    missing_method_names = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  names(imp$method) <- NULL
  imp
}
"""
    out_nm = run_with(missing_method_names)
    assert PHI not in json_blob(out_nm)
    assert out_nm["primary"]["status"] == "failed"
    assert out_nm["primary"]["diagnostics"]["reason"] == "mice_predictor_altered"

    missing_pred_dimnames = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  dimnames(imp$predictorMatrix) <- NULL
  imp
}
"""
    out_np = run_with(missing_pred_dimnames)
    assert PHI not in json_blob(out_np)
    assert out_np["primary"]["status"] == "failed"
    assert out_np["primary"]["diagnostics"]["reason"] == "mice_predictor_altered"

    dup_pred_rows = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  rn <- rownames(imp$predictorMatrix)
  if (length(rn) >= 2) {
    rn[[1]] <- rn[[2]]
    rownames(imp$predictorMatrix) <- rn
  }
  imp
}
"""
    out_d = run_with(dup_pred_rows)
    assert PHI not in json_blob(out_d)
    assert out_d["primary"]["status"] == "failed"
    assert out_d["primary"]["diagnostics"]["reason"] == "mice_predictor_altered"

    same_label_reorder = """
rf_mice_impute <- function(...) {
  imp <- mice::mice(...)
  ord <- rev(seq_along(imp$method))
  imp$method <- imp$method[ord]
  pm <- imp$predictorMatrix
  imp$predictorMatrix <- pm[ord, ord, drop = FALSE]
  imp
}
"""
    out_ok = run_with(same_label_reorder)
    assert PHI not in json_blob(out_ok)
    assert out_ok["primary"]["status"] == "ok", out_ok
    assert out_ok["primary"]["estimate"] is not None
    assert out_ok["diagnostics"]["imputation"]["m_successful"] == MI_M


@requires_r
def test_collinear_covariates_fail_before_or_at_mice(tmp_path):
    require_mice()
    data = write_missing_age_csv(tmp_path / "data.csv", note=PHI)
    pandas = pytest.importorskip("pandas")
    df = pandas.read_csv(data)
    df["age2"] = df["age"]
    coll = tmp_path / "coll.csv"
    df.to_csv(coll, index=False)
    plan = mi_plan(covariates=["age", "age2"])
    out = rb.run_r_analysis(plan, str(coll), str(tmp_path / "out"))
    assert PHI not in json_blob(out)
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] in {
        "singular_fit",
        "mice_logged_collinear",
        "mice_predictor_altered",
        "covariate_constant",
    }
    assert out["primary"]["estimate"] is None


@requires_r
def test_unused_column_and_id_not_in_mice(tmp_path):
    require_mice()
    data = write_missing_age_csv(tmp_path / "plain.csv")
    extra = write_missing_age_csv(tmp_path / "extra.csv", extra_numeric=True, note=PHI)
    a = rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "a"))
    b = rb.run_r_analysis(mi_plan(), str(extra), str(tmp_path / "b"))
    assert a["primary"]["status"] == "ok", a
    assert b["primary"]["status"] == "ok", b
    assert a["primary"]["estimate"] == pytest.approx(b["primary"]["estimate"], abs=1e-10)
    assert PHI not in json_blob(b)
    with_id = tmp_path / "id.csv"
    pandas = pytest.importorskip("pandas")
    df = pandas.read_csv(data)
    df.insert(0, "pid", range(1, len(df) + 1))
    df.to_csv(with_id, index=False)
    c = rb.run_r_analysis(mi_plan(id_var="pid"), str(with_id), str(tmp_path / "c"))
    assert c["primary"]["status"] == "ok", c
    assert c["primary"]["estimate"] == pytest.approx(a["primary"]["estimate"], abs=1e-10)


@requires_r
def test_duplicate_id_rejected(tmp_path):
    require_mice()
    pandas = pytest.importorskip("pandas")
    data = write_missing_age_csv(tmp_path / "data.csv")
    df = pandas.read_csv(data)
    df.insert(0, "pid", [1] * len(df))
    path = tmp_path / "dup.csv"
    df.to_csv(path, index=False)
    out = rb.run_r_analysis(mi_plan(id_var="pid"), str(path), str(tmp_path / "out"))
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "repeated_subjects_unsupported"


@requires_r
def test_public_analysis_contract_result_cells_and_provenance(tmp_path):
    require_mice()
    data = write_missing_age_csv(tmp_path / "data.csv")
    plan = mi_plan()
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
    assert result["analysis_spec"]["primary_method"] == "logistic"
    assert result["analysis_spec"]["engine"] == "r"
    cells = result["result_cells"]
    assert cells["primary_estimate"]["value"] == pytest.approx(result["model_fits"]["glm_binomial"]["estimate"], abs=1e-12)
    assert cells["n_analyzed"]["value"] == 200
    assert "log_or" in cells
    software = result["provenance"]["software"]
    assert software.get("packages", {}).get("mice")
    fit = result["model_fits"]["glm_binomial"]
    assert fit["effect_measure"] == "OR"
    assert fit["diagnostics"]["variance_method"] == "rubin_barnard_rubin"
    assert result["results_sha256"] == ac.sha256_text(
        ac.canonical_dumps({k: v for k, v in result.items() if k != "results_sha256"})
    )


@requires_r
def test_missing_mice_package_injected(tmp_path, monkeypatch):
    preamble = """
requireNamespace <- function(package, quietly = TRUE, ...) {
  if (identical(as.character(package), "mice")) return(FALSE)
  base::requireNamespace(package, quietly = quietly, ...)
}
"""
    monkeypatch.setattr(rb, "ENGINE_PATH", prepend_engine(tmp_path, preamble))
    data = write_missing_age_csv(tmp_path / "data.csv", note=PHI)
    out = rb.run_r_analysis(mi_plan(), str(data), str(tmp_path / "out"))
    assert PHI not in json_blob(out)
    assert out["primary"]["status"] == "failed"
    assert out["primary"]["diagnostics"]["reason"] == "missing_r_package_mice"
    assert out["primary"]["estimate"] is None
