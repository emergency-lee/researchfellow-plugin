#!/usr/bin/env python3
"""Test-only independent numerical oracle.

Host mathematics, implemented with NumPy plus base-R index draws only.
Each CSV row is one independent record. Stdout is JSON; no files are written.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
from typing import Any, Sequence

import numpy as np

Z_NORM = 1.959963984540054
GRAD_TOL = 1e-9
MAX_ITER = 200
LINESEARCH_STEPS = 40
DEFAULT_BOOTSTRAP_REPS = 2000
MAX_N = 1_000_000
MAX_REPS = 100_000
# float64 exp overflows near 709.78; clip the exponent only.
EXP_CLIP = 709.0
# Near-root full Newton is well-behaved when the score is already far below
# the O(n) first-iteration scale and the step is a small parameter update.
# Loglik comparisons at that scale sit at a few ulps (~1e-14) and must not
# block the unit step. Success remains GRAD_TOL on the raw score.
NEAR_ROOT_SCORE = 1e-3
NEAR_ROOT_STEP = 1e-6
MAX_WELL_BEHAVED_STEP = 10.0


class OracleError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _die(code: str, message: str, exit_code: int = 2) -> None:
    json.dump({"error": code, "message": message}, sys.stdout, allow_nan=False)
    sys.stdout.write("\n")
    raise SystemExit(exit_code)


def _as_finite_float(name: str, raw: Any) -> float:
    if raw is None:
        raise OracleError("non_numeric", f"{name} is missing")
    text = str(raw).strip()
    if text == "":
        raise OracleError("non_numeric", f"{name} is empty")
    try:
        value = float(text)
    except ValueError as exc:
        raise OracleError("non_numeric", f"{name} is not numeric") from exc
    if not math.isfinite(value):
        raise OracleError("non_numeric", f"{name} is not finite")
    return value


def _is_synthetic_one(raw: Any) -> bool:
    return str(raw).strip() in {"1", "1.0"}


def _is_binary01(values: np.ndarray) -> bool:
    return bool(np.all((values == 0.0) | (values == 1.0)))


def _expit(eta: np.ndarray) -> np.ndarray:
    z = np.clip(eta, -EXP_CLIP, EXP_CLIP)
    return 1.0 / (1.0 + np.exp(-z))


def _poisson_mu(eta: np.ndarray) -> np.ndarray:
    return np.exp(np.clip(eta, -EXP_CLIP, EXP_CLIP))


def _loglik(y: np.ndarray, eta: np.ndarray, family: str) -> float:
    z = np.clip(eta, -EXP_CLIP, EXP_CLIP)
    if family == "poisson":
        return float(np.sum(y * z - np.exp(z)))
    softplus = np.maximum(z, 0.0) + np.log1p(np.exp(-np.abs(z)))
    return float(np.sum(y * z - softplus))


def _eta_mu_weight(
    x: np.ndarray, beta: np.ndarray, family: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    eta = x @ beta
    if family == "poisson":
        mu = _poisson_mu(eta)
        weight = mu
    else:
        mu = _expit(eta)
        weight = mu * (1.0 - mu)
    return eta, mu, weight


def _newton(
    x: np.ndarray,
    y: np.ndarray,
    family: str,
    tol: float = GRAD_TOL,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, bool]:
    n, p = x.shape
    beta = np.zeros(p, dtype=np.float64)
    mean_y = float(np.mean(y))
    if family == "poisson":
        if mean_y > 0.0:
            beta[0] = math.log(mean_y)
    else:
        clipped = min(max(mean_y, 1e-12), 1.0 - 1e-12)
        beta[0] = math.log(clipped / (1.0 - clipped))

    score = np.zeros(p, dtype=np.float64)
    mu = np.zeros(n, dtype=np.float64)
    for _ in range(MAX_ITER):
        eta, mu, weight = _eta_mu_weight(x, beta, family)
        score = x.T @ (y - mu)
        score_norm = float(np.max(np.abs(score)))
        if score_norm < tol:
            return beta, mu, score, True
        if not np.all(np.isfinite(weight)) or not np.all(np.isfinite(score)):
            return beta, mu, score, False
        info = x.T @ (x * np.maximum(weight, 1e-18)[:, None])
        try:
            step = np.linalg.solve(info, score)
        except np.linalg.LinAlgError:
            return beta, mu, score, False
        if not np.all(np.isfinite(step)):
            return beta, mu, score, False
        step_norm = float(np.max(np.abs(step)))
        beta_full = beta + step
        eta_full = x @ beta_full if np.all(np.isfinite(beta_full)) else None
        finite_full = (
            eta_full is not None
            and np.all(np.isfinite(beta_full))
            and np.all(np.isfinite(eta_full))
            and step_norm < MAX_WELL_BEHAVED_STEP
        )
        if finite_full:
            near_root = score_norm <= NEAR_ROOT_SCORE or step_norm <= NEAR_ROOT_STEP
            if near_root:
                beta = beta_full
                continue
            ll_full = _loglik(y, eta_full, family)
            base_ll = _loglik(y, eta, family)
            if math.isfinite(ll_full) and ll_full >= base_ll:
                beta = beta_full
                continue
        else:
            base_ll = _loglik(y, eta, family)

        step_size = 0.5
        accepted = False
        for _ls in range(LINESEARCH_STEPS):
            beta_try = beta + step_size * step
            if not np.all(np.isfinite(beta_try)):
                step_size *= 0.5
                continue
            eta_try = x @ beta_try
            if not np.all(np.isfinite(eta_try)):
                step_size *= 0.5
                continue
            ll_try = _loglik(y, eta_try, family)
            if math.isfinite(ll_try) and ll_try >= base_ll:
                beta = beta_try
                accepted = True
                break
            step_size *= 0.5
        if not accepted:
            return beta, mu, score, False

    eta, mu, _weight = _eta_mu_weight(x, beta, family)
    score = x.T @ (y - mu)
    return beta, mu, score, bool(float(np.max(np.abs(score))) < tol)


def _design_matrix(exposure: np.ndarray, covariates: Sequence[np.ndarray]) -> np.ndarray:
    columns = [np.ones(exposure.shape[0], dtype=np.float64), exposure.astype(np.float64)]
    columns.extend(col.astype(np.float64) for col in covariates)
    return np.column_stack(columns)


def _arm_counts(y: np.ndarray, exposure: np.ndarray) -> dict[str, int]:
    exposed = exposure == 1.0
    return {
        "n": int(y.shape[0]),
        "events": int(np.sum(y)),
        "n_exposed": int(np.sum(exposed)),
        "n_unexposed": int(np.sum(~exposed)),
        "events_exposed": int(np.sum(y[exposed])),
        "events_unexposed": int(np.sum(y[~exposed])),
    }


def _load_csv(
    path: str,
    exposure: str,
    outcome: str,
    covariates: Sequence[str],
) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise OracleError("empty_data", "CSV has no header")
            fieldnames = [name.strip() for name in reader.fieldnames]
            if len(set(fieldnames)) != len(fieldnames):
                raise OracleError("duplicate_column", "CSV has duplicate column names")
            rows = [{k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()} for row in reader]
    except OSError as exc:
        raise OracleError("io_error", f"cannot read {path}") from exc
    if not rows:
        raise OracleError("empty_data", "CSV has no records")
    if len(rows) > MAX_N:
        raise OracleError("n_cap", f"n={len(rows)} exceeds cap {MAX_N}")

    needed = [exposure, outcome, "is_synthetic", *covariates]
    missing = [name for name in needed if name not in fieldnames]
    if missing:
        raise OracleError("missing_column", "missing columns: " + ", ".join(missing))

    if not all(_is_synthetic_one(row["is_synthetic"]) for row in rows):
        raise OracleError("not_synthetic", "is_synthetic must be 1 on every row")

    y = np.array([_as_finite_float(outcome, row[outcome]) for row in rows], dtype=np.float64)
    a = np.array([_as_finite_float(exposure, row[exposure]) for row in rows], dtype=np.float64)
    covs = []
    for name in covariates:
        col = np.array([_as_finite_float(name, row[name]) for row in rows], dtype=np.float64)
        covs.append(col)
    if not _is_binary01(a):
        raise OracleError("non_binary_exposure", "exposure must be 0/1")
    if int(np.sum(a == 1.0)) == 0 or int(np.sum(a == 0.0)) == 0:
        raise OracleError("empty_exposure_arm", "both exposure arms are required")
    return y, a, covs


def _rank_deficient(x: np.ndarray) -> bool:
    if x.shape[0] < x.shape[1]:
        return True
    return int(np.linalg.matrix_rank(x, tol=1e-12)) < x.shape[1]


def fit_poisson_hc0(
    y: np.ndarray,
    exposure: np.ndarray,
    covariates: Sequence[np.ndarray],
) -> dict[str, Any]:
    if np.any(y < 0.0):
        raise OracleError("negative_outcome", "poisson outcome must be nonnegative")
    x = _design_matrix(exposure, covariates)
    if _rank_deficient(x):
        raise OracleError("singular_design", "design matrix is rank deficient")
    beta, mu, score, converged = _newton(x, y, "poisson")
    if not converged or not np.all(np.isfinite(beta)) or not np.all(np.isfinite(mu)):
        raise OracleError("not_converged", "poisson Newton did not converge")
    info = x.T @ (x * mu[:, None])
    resid2 = (y - mu) ** 2
    meat = x.T @ (x * resid2[:, None])
    try:
        inv_info = np.linalg.inv(info)
    except np.linalg.LinAlgError as exc:
        raise OracleError("singular_information", "poisson information is singular") from exc
    vcov = inv_info @ meat @ inv_info
    var_a = float(vcov[1, 1])
    if not math.isfinite(var_a) or var_a < 0.0:
        raise OracleError("hc0_failed", "HC0 variance for exposure is not usable")
    se = math.sqrt(var_a)
    beta_a = float(beta[1])
    rr = math.exp(beta_a)
    result = _arm_counts(y, exposure)
    result.update(
        {
            "method": "poisson_hc0",
            "rr": rr,
            "ci_lower": math.exp(beta_a - Z_NORM * se),
            "ci_upper": math.exp(beta_a + Z_NORM * se),
            "se_log_rr": se,
            "log_rr": beta_a,
            "converged": True,
            "score_residual": float(np.max(np.abs(score))),
        }
    )
    return result


def _gcomp_rr(beta: np.ndarray, x: np.ndarray) -> tuple[float, float, float]:
    x1 = np.array(x, copy=True)
    x0 = np.array(x, copy=True)
    x1[:, 1] = 1.0
    x0[:, 1] = 0.0
    risk1 = float(np.mean(_expit(x1 @ beta)))
    risk0 = float(np.mean(_expit(x0 @ beta)))
    if not math.isfinite(risk1) or not math.isfinite(risk0) or risk0 <= 0.0:
        raise OracleError("gcomp_undefined", "standardized risks are not estimable")
    rr = risk1 / risk0
    if not math.isfinite(rr):
        raise OracleError("gcomp_undefined", "standardized RR is not finite")
    return risk1, risk0, rr


def _fit_logistic_gcomp_point(
    y: np.ndarray,
    exposure: np.ndarray,
    covariates: Sequence[np.ndarray],
) -> tuple[np.ndarray, float, float, float, float, bool]:
    if not _is_binary01(y):
        raise OracleError("non_binary_outcome", "logistic outcome must be 0/1")
    if float(np.min(y)) == float(np.max(y)):
        raise OracleError("outcome_no_variation", "logistic outcome has no variation")
    x = _design_matrix(exposure, covariates)
    if _rank_deficient(x):
        raise OracleError("singular_design", "design matrix is rank deficient")
    beta, _mu, score, converged = _newton(x, y, "logistic")
    if not converged or not np.all(np.isfinite(beta)):
        raise OracleError("not_converged", "logistic Newton did not converge")
    risk1, risk0, rr = _gcomp_rr(beta, x)
    return beta, risk1, risk0, rr, float(np.max(np.abs(score))), True


def _replicate_estimable(
    y: np.ndarray,
    exposure: np.ndarray,
    covariates: Sequence[np.ndarray],
) -> float | None:
    if exposure.shape[0] < 2:
        return None
    if int(np.sum(exposure == 1.0)) == 0 or int(np.sum(exposure == 0.0)) == 0:
        return None
    if not _is_binary01(y) or float(np.min(y)) == float(np.max(y)):
        return None
    x = _design_matrix(exposure, covariates)
    if _rank_deficient(x):
        return None
    beta, _mu, _score, converged = _newton(x, y, "logistic")
    if not converged or not np.all(np.isfinite(beta)):
        return None
    try:
        _risk1, _risk0, rr = _gcomp_rr(beta, x)
    except OracleError:
        return None
    if not math.isfinite(rr):
        return None
    return float(rr)


def _r_bootstrap_indices(n: int, reps: int, seed: int) -> tuple[np.ndarray, str]:
    expr = (
        "args <- commandArgs(trailingOnly=TRUE); "
        "n <- as.integer(args[[1L]]); "
        "reps <- as.integer(args[[2L]]); "
        "seed <- as.integer(args[[3L]]); "
        "set.seed(seed); "
        "cat(paste(RNGkind(), collapse=','), '\\n', sep=''); "
        "for (b in seq_len(reps)) { cat(sample.int(n, n, replace=TRUE), '\\n') }"
    )
    try:
        proc = subprocess.run(
            ["Rscript", "--vanilla", "-e", expr, str(n), str(reps), str(seed)],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise OracleError("rscript_missing", "Rscript is required for bootstrap indices") from exc
    except subprocess.TimeoutExpired as exc:
        raise OracleError("rscript_timeout", "Rscript index generation timed out") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        tail = detail[-1] if detail else f"exit {proc.returncode}"
        raise OracleError("rscript_failed", tail)
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise OracleError("rscript_failed", "Rscript produced no index output")
    rng_kind = lines[0]
    if len(lines) - 1 != reps:
        raise OracleError("rscript_failed", f"expected {reps} index rows, got {len(lines) - 1}")
    indices = np.empty((reps, n), dtype=np.int64)
    for b, line in enumerate(lines[1:]):
        parts = line.split()
        if len(parts) != n:
            raise OracleError("rscript_failed", f"index row {b + 1} has {len(parts)} values, expected {n}")
        row = np.fromiter((int(part) - 1 for part in parts), dtype=np.int64, count=n)
        if np.any(row < 0) or np.any(row >= n):
            raise OracleError("rscript_failed", "R sample.int produced an out-of-range index")
        indices[b] = row
    return indices, rng_kind


def fit_logistic_gcomp(
    y: np.ndarray,
    exposure: np.ndarray,
    covariates: Sequence[np.ndarray],
    reps: int,
    seed: int,
) -> dict[str, Any]:
    _beta, risk1, risk0, rr, score_residual, converged = _fit_logistic_gcomp_point(
        y, exposure, covariates
    )
    n = int(y.shape[0])
    indices, rng_kind = _r_bootstrap_indices(n, reps, seed)
    draws = np.empty(reps, dtype=np.float64)
    failures = 0
    cov_arr = [np.asarray(col, dtype=np.float64) for col in covariates]
    for b in range(reps):
        idx = indices[b]
        y_b = y[idx]
        a_b = exposure[idx]
        l_b = [col[idx] for col in cov_arr]
        est = _replicate_estimable(y_b, a_b, l_b)
        if est is None:
            failures += 1
            draws[b] = np.nan
        else:
            draws[b] = est
    result = _arm_counts(y, exposure)
    if failures == 0:
        ci = np.quantile(draws, [0.025, 0.975], method="linear")
        ci_lower = float(ci[0])
        ci_upper = float(ci[1])
    else:
        ci_lower = None
        ci_upper = None
    result.update(
        {
            "method": "logistic_gcomp",
            "risk1": risk1,
            "risk0": risk0,
            "rr": rr,
            "ci_lower": ci_lower,
            "ci_upper": ci_upper,
            "bootstrap_reps": int(reps),
            "seed": int(seed),
            "bootstrap_failures": int(failures),
            "rng_kind": rng_kind,
            "converged": bool(converged),
            "score_residual": score_residual,
        }
    )
    return result


def _validate_reps(reps: int) -> None:
    if reps <= 0:
        raise OracleError("invalid_reps", "bootstrap-reps must be > 0")
    if reps > MAX_REPS:
        raise OracleError("reps_cap", f"bootstrap-reps={reps} exceeds cap {MAX_REPS}")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test-only independent numerical oracle")
    parser.add_argument("--data", required=True, help="synthetic CSV path")
    parser.add_argument("--exposure", required=True)
    parser.add_argument("--outcome", required=True)
    parser.add_argument("--covariate", action="append", default=None)
    parser.add_argument(
        "--method",
        required=True,
        choices=("poisson_hc0", "logistic_gcomp"),
    )
    parser.add_argument(
        "--bootstrap-reps",
        type=int,
        default=DEFAULT_BOOTSTRAP_REPS,
    )
    parser.add_argument("--seed", type=int, default=None)
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> dict[str, Any]:
    covariates = list(args.covariate or [])
    y, exposure, covs = _load_csv(args.data, args.exposure, args.outcome, covariates)
    payload: dict[str, Any]
    if args.method == "poisson_hc0":
        payload = fit_poisson_hc0(y, exposure, covs)
    else:
        if args.seed is None:
            raise OracleError("seed_required", "--seed is required for logistic_gcomp")
        _validate_reps(args.bootstrap_reps)
        payload = fit_logistic_gcomp(y, exposure, covs, args.bootstrap_reps, args.seed)
    payload["covariates"] = covariates
    return payload


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        payload = run(args)
    except OracleError as exc:
        _die(exc.code, exc.message)
    json.dump(payload, sys.stdout, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
