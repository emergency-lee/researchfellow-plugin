"""Independent references and validation checks for R g-computation targets."""

from __future__ import annotations

import itertools
import math
from pathlib import Path

import pytest

import r_backend as rb

requires_r = pytest.mark.skipif(rb._rscript_path() is None, reason="Rscript missing")
TEST_SEED = 20260924


def _write_data(
    path: Path,
    *,
    categorical: bool = False,
    tied_levels: bool = False,
    c_only_exposed: bool = False,
    missing: bool = False,
) -> Path:
    header = ["exposed", "event", "age"] + (["site"] if categorical else [])
    rows = [header]
    sizes = {"A": 60, "B": 90, "C": 60} if categorical else {"A": 1}
    if tied_levels:
        sizes = {"A": 72, "B": 72, "C": 72}
    effects = {"A": -0.35, "B": 0.0, "C": 0.4}

    for exposed, age in itertools.product((0, 1), repeat=2):
        sites = ("A", "B", "C") if categorical else ("A",)
        for site in sites:
            if not categorical:
                n = 90
            else:
                n = sizes[site]
                if c_only_exposed and exposed == 0 and site == "C":
                    continue
            eta = -1.25 + 0.62 * exposed + 0.48 * age + (effects[site] if categorical else 0.0)
            p = 1.0 / (1.0 + math.exp(-eta))
            events = round(n * p)
            for i in range(n):
                row = [str(exposed), str(int(i < events)), str(age)]
                if categorical:
                    row.append(site)
                rows.append(row)

    if missing:
        # Complete-case handling excludes one otherwise valid analyzed row.
        rows[1][2] = ""
    path.write_text("\n".join(",".join(row) for row in rows) + "\n", encoding="utf-8")
    return path


def _plan(
    target: str,
    measure: str,
    *,
    categorical: bool = False,
    missing_data: str = "error",
    reps: int = rb.MIN_TEST_BOOTSTRAP_REPS,
) -> dict:
    plan = {
        "primary_method": "logistic",
        "confounding_strategy": "gcomp",
        "covariates": ["age"] + (["site"] if categorical else []),
        "missing_data": missing_data,
        "estimand": {
            "exposure_var": "exposed",
            "outcome_var": "event",
            "measure": measure,
            "target": target,
        },
        "uncertainty": {"method": "bootstrap", "reps": reps, "seed": TEST_SEED, "test_mode": True},
        "test_mode": True,
    }
    if categorical:
        plan["categorical_covariates"] = ["site"]
    return plan


def _statsmodels_reference(path: Path, target: str, categorical: bool):
    pd = pytest.importorskip("pandas")
    np = pytest.importorskip("numpy")
    sm = pytest.importorskip("statsmodels.api")

    frame = pd.read_csv(path).dropna(subset=["event", "exposed", "age"] + (["site"] if categorical else []))
    levels = sorted(frame["site"].astype(str).unique()) if categorical else []
    reference = None
    if categorical:
        counts = frame["site"].astype(str).value_counts()
        top = counts[counts == counts.max()].index.tolist()
        reference = sorted(top)[0]

    def design(data):
        cols = {
            "exposed": data["exposed"].astype(float),
            "age": data["age"].astype(float),
        }
        if categorical:
            site = data["site"].astype(str)
            for level in levels:
                if level != reference:
                    cols[f"site_{level}"] = (site == level).astype(float)
        return sm.add_constant(pd.DataFrame(cols, index=data.index), has_constant="add").astype(float)

    fit = sm.Logit(frame["event"].astype(float), design(frame)).fit(disp=0, maxiter=200)
    target_rows = frame if target == "ATE" else frame.loc[frame["exposed"] == (1 if target == "ATT" else 0)]
    d1 = target_rows.copy()
    d0 = target_rows.copy()
    d1["exposed"] = np.ones(len(d1), dtype=int)
    d0["exposed"] = np.zeros(len(d0), dtype=int)
    r1 = float(fit.predict(design(d1)).mean())
    r0 = float(fit.predict(design(d0)).mean())
    return frame, r1, r0, reference, levels


def _estimate(r1: float, r0: float, measure: str) -> float:
    return r1 - r0 if measure == "RD" else r1 / r0


def test_supported_matrix_adds_att_atc_gcomp_only():
    rows = rb.supported_matrix()
    keys = {
        (row["primary_method"], row["confounding_strategy"], row["missing_data"], row["measure"], row["target"], row["uncertainty"])
        for row in rows
    }
    for target, measure, missing in itertools.product(("ATT", "ATC"), ("RD", "RR"), ("error", "complete_case")):
        assert (
            "logistic",
            "gcomp",
            missing,
            measure,
            target,
            "bootstrap_iid_refit_nuisance",
        ) in keys
    for strategy in ("iptw", "overlap", "doubly_robust"):
        assert not any(key[1] == strategy and key[4] in {"ATT", "ATC"} for key in keys)


def test_att_atc_rejected_for_weighted_strategies():
    for strategy in ("iptw", "overlap", "doubly_robust"):
        for target in ("ATT", "ATC"):
            plan = _plan(target, "RD")
            plan["confounding_strategy"] = strategy
            with pytest.raises(rb.UnsupportedRAnalysis) as exc:
                rb.validate_plan(plan)
            assert exc.value.code == "unsupported_target"


def test_categorical_covariates_rejected_on_every_non_gcomp_matrix_row():
    for row in rb.supported_matrix():
        if row["confounding_strategy"] == "gcomp":
            continue
        plan = {
            "primary_method": row["primary_method"],
            "confounding_strategy": row["confounding_strategy"],
            "covariates": ["age"],
            "categorical_covariates": ["age"],
            "missing_data": row["missing_data"],
            "estimand": {"measure": row["measure"], "target": row["target"]},
        }
        with pytest.raises(rb.UnsupportedRAnalysis) as exc:
            rb.validate_plan(plan)
        assert exc.value.code == "categorical_covariates_only_for_gcomp"


@pytest.mark.parametrize(
    ("categories", "code"),
    [
        ("site", "invalid_categorical_covariates"),
        (["site"], "categorical_covariates_not_in_covariates"),
        (["age", "age"], "duplicate_categorical_covariates"),
        (["bad-name"], "invalid_identifier"),
    ],
)
def test_invalid_categorical_covariate_declarations_are_rejected(categories, code):
    plan = _plan("ATE", "RD")
    plan["categorical_covariates"] = categories
    with pytest.raises(rb.UnsupportedRAnalysis) as exc:
        rb.validate_plan(plan)
    assert exc.value.code == code


@requires_r
def test_point_estimates_match_statsmodels_for_all_targets_and_measures(tmp_path):
    for categorical, suffix in ((False, "numeric"), (True, "categorical")):
        data = _write_data(tmp_path / f"{suffix}.csv", categorical=categorical, c_only_exposed=categorical)
        for target, measure in itertools.product(("ATE", "ATT", "ATC"), ("RD", "RR")):
            plan = _plan(target, measure, categorical=categorical)
            out = rb.run_r_analysis(plan, str(data), str(tmp_path / f"{suffix}-{target}-{measure}"))
            assert out["primary"]["status"] == "ok", out
            _, r1, r0, reference, levels = _statsmodels_reference(data, target, categorical)
            expected = _estimate(r1, r0, measure)
            assert out["primary"]["estimate"] == pytest.approx(expected, abs=1e-6)
            assert out["diagnostics"]["risk_exposed"] == pytest.approx(r1, abs=1e-6)
            assert out["diagnostics"]["risk_unexposed"] == pytest.approx(r0, abs=1e-6)
            if categorical:
                info = out["diagnostics"]["categorical_levels"]["site"]
                assert info["levels"] == levels
                assert info["reference"] == reference == "B"


@requires_r
def test_gcomp_bootstrap_intervals_are_seed_reproducible_and_contain_estimate(tmp_path):
    cases = ((False, "ATT", "RD"), (True, "ATC", "RR"))
    for categorical, target, measure in cases:
        data = _write_data(tmp_path / f"repeat-{categorical}.csv", categorical=categorical, c_only_exposed=categorical)
        plan = _plan(target, measure, categorical=categorical)
        first = rb.run_r_analysis(plan, str(data), str(tmp_path / f"first-{categorical}"))
        second = rb.run_r_analysis(plan, str(data), str(tmp_path / f"second-{categorical}"))
        assert first["primary"]["status"] == second["primary"]["status"] == "ok"
        assert first["primary"]["ci_lower"] == pytest.approx(second["primary"]["ci_lower"], abs=1e-12)
        assert first["primary"]["ci_upper"] == pytest.approx(second["primary"]["ci_upper"], abs=1e-12)
        assert first["primary"]["ci_lower"] <= first["primary"]["estimate"] <= first["primary"]["ci_upper"]
        boot = first["diagnostics"]["bootstrap"]
        assert boot["reps_requested"] == rb.MIN_TEST_BOOTSTRAP_REPS
        assert boot["seed"] == TEST_SEED
        assert boot["refit_nuisance"] is True


@requires_r
def test_categorical_reference_ties_choose_lexicographically_first(tmp_path):
    data = _write_data(tmp_path / "tied.csv", categorical=True, tied_levels=True)
    plan = _plan("ATE", "RD", categorical=True)
    out = rb.run_r_analysis(plan, str(data), str(tmp_path / "tied-out"))
    assert out["primary"]["status"] == "ok", out
    info = out["diagnostics"]["categorical_levels"]["site"]
    assert info["levels"] == ["A", "B", "C"]
    assert info["reference"] == "A"


@requires_r
def test_complete_case_target_and_too_many_levels(tmp_path):
    data = _write_data(tmp_path / "missing.csv", categorical=True, c_only_exposed=True, missing=True)
    blocked = rb.run_r_analysis(
        _plan("ATC", "RR", categorical=True, missing_data="error"),
        str(data),
        str(tmp_path / "missing-error"),
    )
    assert blocked["primary"]["status"] == "failed"
    assert blocked["primary"]["diagnostics"]["reason"] == "missing_values_present"

    plan = _plan("ATC", "RR", categorical=True, missing_data="complete_case")
    out = rb.run_r_analysis(plan, str(data), str(tmp_path / "missing-cc"))
    assert out["primary"]["status"] == "ok", out
    frame, r1, r0, _, _ = _statsmodels_reference(data, "ATC", True)
    assert out["primary"]["n"] == len(frame)
    assert out["primary"]["estimate"] == pytest.approx(r1 / r0, abs=1e-6)

    many = tmp_path / "many.csv"
    rows = ["exposed,event,age,site"]
    for i in range(42):
        rows.append(f"{i % 2},{(i // 2) % 2},{i % 2},level{i:02d}")
    many.write_text("\n".join(rows) + "\n", encoding="utf-8")
    too_many = rb.run_r_analysis(
        _plan("ATE", "RD", categorical=True),
        str(many),
        str(tmp_path / "many-out"),
    )
    assert too_many["primary"]["status"] == "failed"
    assert too_many["primary"]["diagnostics"]["reason"] == "too_many_levels"
