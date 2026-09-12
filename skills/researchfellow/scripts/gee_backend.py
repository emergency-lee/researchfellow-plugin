#!/usr/bin/env python3
"""Exchangeable binomial-logit GEE with robust cluster sandwich.

Plan validation, binary coding, missingness, and the result envelope stay in
analysis_contract. This module fits statsmodels GEE (Binomial, Logit,
Exchangeable, cov_type='robust') and refuses nonconverged, singular, or
nonfinite sandwich results. Messages never include raw outcomes or cluster IDs.
"""

from __future__ import annotations

import math
import warnings
from typing import Any, Dict, Mapping, Sequence

import numpy as np


class GEEFitError(Exception):
    """PHI-safe GEE failure. Messages must never echo raw cell values."""


_Z95 = 1.959963984540054  # scipy.stats.norm.ppf(0.975); set at import if scipy present


def _norm_ppf_975() -> float:
    try:
        from scipy.stats import norm

        return float(norm.ppf(0.975))
    except Exception:
        return _Z95


def exchangeable_pd(alpha: float, max_cluster_size: int) -> bool:
    """True when the exchangeable correlation is positive definite for size k."""
    if not math.isfinite(alpha):
        return False
    k = int(max_cluster_size)
    if k < 2:
        return False
    if (1.0 - alpha) <= 1e-12:
        return False
    if (1.0 + (k - 1) * alpha) <= 1e-12:
        return False
    return True


def _cluster_sizes(groups: np.ndarray) -> Dict[str, int]:
    _values, counts = np.unique(groups, return_counts=True)
    if counts.size == 0:
        raise GEEFitError("insufficient clusters")
    return {
        "n_clusters": int(counts.size),
        "cluster_size_min": int(counts.min()),
        "cluster_size_max": int(counts.max()),
        "n_rows": int(groups.shape[0]),
    }


def _warns_failure(caught: Sequence[Any]) -> str | None:
    for item in caught:
        text = f"{getattr(item.category, '__name__', '')} {item.message}".lower()
        if "singular" in text:
            return "singular GEE update"
        if "iteration limit" in text or "prior to convergence" in text:
            return "GEE did not converge"
        if "unable to estimate" in text:
            return "GEE fit failed"
        if "covariance structure" in text and "singular" in text:
            return "invalid sandwich covariance"
    return None


def fit_exchangeable_logit_gee(
    endog: Any,
    exog: Any,
    groups: Any,
    *,
    exposure_index: int,
) -> Dict[str, Any]:
    """Fit population-averaged logit GEE with exchangeable working correlation.

    Covariance is the empirical cluster sandwich (statsmodels cov_type='robust'),
    not the model-based/naive estimator. CI is exp(beta ± z_{0.975} * robust SE).
    """
    import statsmodels.api as sm
    from statsmodels.tools.sm_exceptions import ConvergenceWarning, IterationLimitWarning

    y = np.asarray(endog, dtype=float).reshape(-1)
    x = np.asarray(exog, dtype=float)
    g = np.asarray(groups)
    if y.ndim != 1 or x.ndim != 2 or y.shape[0] != x.shape[0] or g.shape[0] != y.shape[0]:
        raise GEEFitError("GEE design is invalid")
    if not np.all(np.isfinite(y)) or not np.all(np.isfinite(x)):
        raise GEEFitError("nonfinite GEE design")
    if set(np.unique(y)) - {0.0, 1.0}:
        raise GEEFitError("logistic outcome must be binary")

    sizes = _cluster_sizes(g)
    if sizes["n_clusters"] < 2:
        raise GEEFitError("gee_logistic requires at least two clusters")
    if sizes["cluster_size_max"] < 2:
        raise GEEFitError("exchangeable GEE requires within-cluster replication")

    rank = int(np.linalg.matrix_rank(x))
    if rank < x.shape[1]:
        raise GEEFitError("singular design")

    family = sm.families.Binomial(link=sm.families.links.Logit())
    cov_struct = sm.cov_struct.Exchangeable()
    try:
        model = sm.GEE(y, x, groups=g, family=family, cov_struct=cov_struct)
    except Exception:
        raise GEEFitError("GEE fit failed") from None

    caught: list[Any] = []
    result = None
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            warnings.simplefilter("always", ConvergenceWarning)
            warnings.simplefilter("always", IterationLimitWarning)
            result = model.fit(maxiter=60, ctol=1e-6, cov_type="robust")
    except Exception:
        raise GEEFitError("GEE fit failed") from None

    warn_reason = _warns_failure(caught)
    if warn_reason:
        raise GEEFitError(warn_reason)
    if result is None:
        raise GEEFitError("GEE fit failed")
    if bool(getattr(result, "converged", False)) is not True:
        raise GEEFitError("GEE did not converge")

    params = np.asarray(result.params, dtype=float).reshape(-1)
    if params.shape[0] != x.shape[1]:
        raise GEEFitError("GEE fit failed")
    if not np.all(np.isfinite(params)):
        raise GEEFitError("nonfinite model results")

    idx = int(exposure_index)
    if idx < 0 or idx >= params.shape[0]:
        raise GEEFitError("exposure coefficient is missing")
    beta = float(params[idx])

    cov_robust = np.asarray(getattr(result, "cov_robust", None), dtype=float)
    cov_naive = np.asarray(getattr(result, "cov_naive", None), dtype=float)
    if cov_robust.ndim != 2 or cov_robust.shape != (x.shape[1], x.shape[1]):
        raise GEEFitError("invalid sandwich covariance")
    if not np.all(np.isfinite(cov_robust)):
        raise GEEFitError("invalid sandwich covariance")
    robust_var = float(cov_robust[idx, idx])
    if not math.isfinite(robust_var) or robust_var <= 0.0:
        raise GEEFitError("invalid sandwich covariance")
    robust_se = math.sqrt(robust_var)

    naive_se = None
    if cov_naive.ndim == 2 and cov_naive.shape == cov_robust.shape and np.all(np.isfinite(cov_naive)):
        naive_var = float(cov_naive[idx, idx])
        if naive_var > 0.0:
            naive_se = math.sqrt(naive_var)

    alpha = float(np.asarray(result.cov_struct.dep_params).reshape(-1)[0])
    if not exchangeable_pd(alpha, sizes["cluster_size_max"]):
        raise GEEFitError("invalid working correlation")

    score_norm = float(getattr(result, "score_norm", math.nan))
    if not math.isfinite(score_norm):
        raise GEEFitError("GEE did not converge")

    z = _norm_ppf_975()
    lo = beta - z * robust_se
    hi = beta + z * robust_se
    try:
        or_est = math.exp(beta)
        ci_lo = math.exp(lo)
        ci_hi = math.exp(hi)
    except OverflowError:
        raise GEEFitError("nonfinite model results") from None
    if not all(math.isfinite(v) for v in (or_est, ci_lo, ci_hi)):
        raise GEEFitError("nonfinite model results")

    mu = np.asarray(result.fittedvalues, dtype=float).reshape(-1)
    if mu.shape[0] != y.shape[0] or not np.all(np.isfinite(mu)):
        raise GEEFitError("GEE fit failed")
    var = np.clip(mu * (1.0 - mu), 1e-12, None)
    pearson = (y - mu) / np.sqrt(var)
    pearson_mean = float(np.mean(pearson))
    pearson_rms = float(np.sqrt(np.mean(pearson ** 2)))
    if not math.isfinite(pearson_mean) or not math.isfinite(pearson_rms):
        raise GEEFitError("nonfinite model results")

    p_value = float(2.0 * (1.0 - _phi(abs(beta) / robust_se)))
    if not math.isfinite(p_value):
        raise GEEFitError("nonfinite model results")

    n_clusters = sizes["n_clusters"]
    small_cluster = n_clusters < 30
    packages = _package_versions()
    return {
        "status": "ok",
        "method": "GEE logistic (exchangeable, robust sandwich)",
        "n": int(sizes["n_rows"]),
        "coef": beta,
        "robust_se": robust_se,
        "odds_ratio": or_est,
        "or_ci95": [ci_lo, ci_hi],
        "p_value": p_value,
        "effect_measure": "OR",
        "estimate": or_est,
        "ci_lower": ci_lo,
        "ci_upper": ci_hi,
        "params": [float(v) for v in params],
        "diagnostics": {
            "estimator": "gee_logistic",
            "family": "binomial",
            "link": "logit",
            "working_correlation": "exchangeable",
            "exchangeable_alpha": alpha,
            "cov_type": "robust",
            "variance_method": "empirical_cluster_sandwich",
            "interval_method": "asymptotic_cluster_wald",
            "wald_cutoff": z,
            "robust_se": robust_se,
            "model_based_se": naive_se,
            "converged": True,
            "score_norm": score_norm,
            "estimating_equation_norm": score_norm,
            "pearson_residual_mean": pearson_mean,
            "pearson_residual_rms": pearson_rms,
            "n_rows": int(sizes["n_rows"]),
            "n_clusters": n_clusters,
            "cluster_size_min": sizes["cluster_size_min"],
            "cluster_size_max": sizes["cluster_size_max"],
            "small_cluster_caution": small_cluster,
            "few_cluster_inference": "not_calibrated",
            "estimand": (
                "population-averaged logit coefficient; integrates within-cluster "
                "dependence, conditional on declared covariates; not standardized "
                "population RR/RD or causal ATE"
            ),
            "packages": packages,
        },
    }


def _phi(z: float) -> float:
    try:
        from scipy.stats import norm

        return float(norm.cdf(z))
    except Exception:
        return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _package_versions() -> Dict[str, str]:
    versions: Dict[str, str] = {}
    for name in ("numpy", "scipy", "pandas", "statsmodels"):
        try:
            mod = __import__(name)
            versions[name] = str(getattr(mod, "__version__", "unknown"))
        except ImportError:
            continue
    return versions


def software_versions() -> Mapping[str, str]:
    return _package_versions()
