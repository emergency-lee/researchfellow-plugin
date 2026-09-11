"""Cohort information profile — aggregates only, no row/ID leakage."""

from __future__ import annotations

import json
import math

import pytest

from cohort_profile import SCHEMA_VERSION, profile_dataframe


def _no_phi(blob: str, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in blob, f"LEAK: {secret!r}"


def test_schema_version_and_top_level_keys():
    profile = profile_dataframe([{"exposed": 1, "event": 0}])
    assert profile["schema_version"] == SCHEMA_VERSION
    assert set(profile.keys()) == {
        "schema_version",
        "n_rows",
        "count_unit",
        "independence",
        "outcome",
        "exposure",
        "missing_fields",
        "imbalance",
        "candidate_parameter_df",
        "clusters",
        "follow_up",
        "weights",
        "flags",
    }
    json.dumps(profile, allow_nan=False)


def test_unidentified_independence_is_unknown_not_row_count():
    rows = [{"event": 1, "exposed": 0} for _ in range(8)]
    profile = profile_dataframe(rows)
    assert profile["n_rows"] == 8
    assert profile["independence"]["status"] == "unknown"
    assert profile["independence"]["n_independent"] is None
    assert profile["independence"]["id_var"] is None
    codes = {f["code"] for f in profile["flags"]}
    assert "independence_unknown" in codes


def test_duplicated_subject_rows_do_not_inflate_independent_n():
    rows = [
        {"patient_id": "P1", "event": 1, "exposed": 1},
        {"patient_id": "P1", "event": 1, "exposed": 1},
        {"patient_id": "P2", "event": 0, "exposed": 0},
        {"patient_id": "P2", "event": 0, "exposed": 0},
        {"patient_id": "P3", "event": 1, "exposed": 0},
    ]
    plan = {"id_var": "patient_id", "estimand": {"outcome_var": "event", "exposure_var": "exposed"}}
    profile = profile_dataframe(rows, plan)
    assert profile["n_rows"] == 5
    assert profile["independence"]["status"] == "identified"
    assert profile["independence"]["n_independent"] == 3
    assert profile["independence"]["n_duplicate_id_groups"] == 2
    dumped = json.dumps(profile)
    _no_phi(dumped, "P1", "P2", "P3")


def test_binary_sequence_counts_no_yes_nan_zero_one():
    rows = [{"event": v, "exposed": 0} for v in ["no", "yes", float("nan"), 0, 1]]
    profile = profile_dataframe(rows, {"estimand": {"outcome_var": "event", "exposure_var": "exposed"}})
    assert profile["outcome"]["status"] == "present"
    assert profile["outcome"]["n_event"] == 2
    assert profile["outcome"]["n_non_event"] == 2
    assert profile["outcome"]["n_missing"] == 1
    assert profile["outcome"]["n_invalid"] == 0


def test_absent_outcome_is_not_zero_true_events():
    rows = [{"exposed": 1}, {"exposed": 0}, {"exposed": 1}]
    profile = profile_dataframe(rows, {"estimand": {"outcome_var": "event", "exposure_var": "exposed"}})
    assert profile["outcome"]["status"] == "absent"
    assert profile["outcome"]["n_event"] is None
    assert profile["outcome"]["n_non_event"] is None
    codes = {f["code"] for f in profile["flags"]}
    assert "absent_outcome" in codes


def test_tiny_comparator_and_events_highlighted():
    rows = [{"exposed": 1, "event": 1}] * 2 + [{"exposed": 0, "event": 0}] * 20
    profile = profile_dataframe(rows)
    assert profile["exposure"]["n_exposed"] == 2
    assert profile["exposure"]["n_unexposed"] == 20
    assert profile["outcome"]["n_event"] == 2
    assert profile["imbalance"]["tiny_comparator"] is True
    assert profile["imbalance"]["tiny_events"] is True
    assert profile["imbalance"]["highlighted"] is True
    codes = {f["code"] for f in profile["flags"]}
    assert "tiny_comparator" in codes
    assert "tiny_events" in codes


def test_weights_ess_kish_formula():
    # Equal weights w=1, n=4 → ESS = 16/4 = 4
    rows = [
        {"exposed": 1, "event": 0, "w": 1.0},
        {"exposed": 1, "event": 1, "w": 1.0},
        {"exposed": 0, "event": 0, "w": 1.0},
        {"exposed": 0, "event": 1, "w": 1.0},
    ]
    plan = {"weight_var": "w", "estimand": {"exposure_var": "exposed", "outcome_var": "event"}}
    profile = profile_dataframe(rows, plan)
    assert profile["weights"]["status"] == "present"
    assert profile["weights"]["ess"] == pytest.approx(4.0)
    assert profile["weights"]["ess_by_exposure"]["exposed"] == pytest.approx(2.0)
    assert profile["weights"]["ess_by_exposure"]["unexposed"] == pytest.approx(2.0)

    # Kish: w = [1, 1, 1, 3]; sum=6, sumsq=12, ESS=36/12=3
    rows2 = [{"exposed": 0, "event": 0, "w": w} for w in (1, 1, 1, 3)]
    profile2 = profile_dataframe(rows2, plan)
    assert profile2["weights"]["ess"] == pytest.approx(3.0)


def test_negative_weights_withhold_ess():
    rows = [{"exposed": 1, "event": 0, "w": 1.0}, {"exposed": 0, "event": 0, "w": -0.5}]
    profile = profile_dataframe(rows, {"weight_var": "w"})
    assert profile["weights"]["status"] == "invalid"
    assert profile["weights"]["ess"] is None
    codes = {f["code"] for f in profile["flags"]}
    assert "invalid_weights" in codes


def test_no_implicit_ess_without_weight_var():
    rows = [{"exposed": 1, "event": 0, "w": 2.0}] * 4
    profile = profile_dataframe(rows)
    assert profile["weights"]["status"] == "absent"
    assert profile["weights"]["ess"] is None
    assert profile["weights"]["weight_var"] is None


def test_candidate_parameter_df_uses_categorical_contrasts():
    rows = []
    for sex in ("F", "M", "Other"):
        for i in range(4):
            rows.append({"exposed": i % 2, "event": 0, "sex": sex, "age": 40 + i})
    plan = {
        "covariates": ["sex", "age"],
        "estimand": {"exposure_var": "exposed", "outcome_var": "event"},
    }
    profile = profile_dataframe(rows, plan)
    block = profile["candidate_parameter_df"]
    assert block["excluding_intercept"] is True
    kinds = {c["variable"]: c for c in block["components"]}
    assert kinds["sex"]["kind"] == "categorical"
    assert kinds["sex"]["n_levels"] == 3
    assert kinds["sex"]["df"] == 2
    assert kinds["age"]["kind"] == "numeric"
    assert kinds["age"]["df"] == 1
    assert kinds["exposed"]["kind"] == "binary"
    assert kinds["exposed"]["df"] == 1
    # 1 (exposure) + 2 (sex) + 1 (age) — not 3 variable names
    assert block["df"] == 4
    dumped = json.dumps(profile)
    # category labels are not required in the aggregate; do not dump them as PHI-like payload
    assert "by_group" in dumped


def test_cluster_counts_without_cluster_ids():
    rows = []
    for hospital in ("H-SECRET-A", "H-SECRET-B"):
        for i in range(3):
            rows.append({"cluster": hospital, "exposed": 1, "event": 0})
    rows.append({"cluster": "H-SECRET-C", "exposed": 0, "event": 1})
    profile = profile_dataframe(rows, {"cluster_var": "cluster"})
    assert profile["clusters"]["status"] == "present"
    assert profile["clusters"]["n_clusters"] == 3
    assert profile["clusters"]["size_min"] == 1
    assert profile["clusters"]["size_max"] == 3
    assert profile["clusters"]["n_singleton_clusters"] == 1
    dumped = json.dumps(profile)
    _no_phi(dumped, "H-SECRET-A", "H-SECRET-B", "H-SECRET-C")


def test_follow_up_numeric_aggregates():
    rows = [{"time": t, "exposed": 0, "event": 0} for t in (1.0, 3.0, 5.0, 7.0)]
    profile = profile_dataframe(rows, {"estimand": {"time_var": "time"}})
    fu = profile["follow_up"]
    assert fu["status"] == "present"
    assert fu["n_observed"] == 4
    assert fu["min"] == 1.0
    assert fu["max"] == 7.0
    assert fu["median"] == 4.0
    assert fu["sum"] == 16.0


def test_explicit_value_map_not_silent_one_two():
    rows = [{"tx": 1, "event": 0}, {"tx": 2, "event": 1}]
    # Without map, 2 is invalid — not guessed as unexposed.
    raw = profile_dataframe(rows, {"estimand": {"exposure_var": "tx", "outcome_var": "event"}})
    assert raw["exposure"]["n_invalid"] == 1
    assert raw["exposure"]["n_exposed"] == 1
    mapped = profile_dataframe(
        rows,
        {
            "estimand": {"exposure_var": "tx", "outcome_var": "event"},
            "value_maps": {"tx": {1: 1, 2: 0}},
        },
    )
    assert mapped["exposure"]["n_exposed"] == 1
    assert mapped["exposure"]["n_unexposed"] == 1
    assert mapped["exposure"]["n_invalid"] == 0


def test_output_rejects_nan_and_does_not_echo_ids():
    rows = [{"patient_id": "RRN-LEAK", "event": float("nan"), "exposed": 0}]
    profile = profile_dataframe(rows, {"id_var": "patient_id"})
    dumped = json.dumps(profile, allow_nan=False)
    assert "RRN-LEAK" not in dumped
    assert "NaN" not in dumped
    assert math.isnan(float("nan"))
    assert profile["outcome"]["n_missing"] == 1


def test_pandas_dataframe_input():
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({
        "sid": ["a", "a", "b"],
        "exposed": pd.Series([1, 1, 0], dtype="Int64"),
        "event": pd.Series([True, False, pd.NA], dtype="boolean"),
    })
    profile = profile_dataframe(df, {"id_var": "sid", "estimand": {"exposure_var": "exposed", "outcome_var": "event"}})
    assert profile["n_rows"] == 3
    assert profile["independence"]["n_independent"] == 2
    assert profile["outcome"]["n_event"] == 1
    assert profile["outcome"]["n_non_event"] == 1
    assert profile["outcome"]["n_missing"] == 1
    dumped = json.dumps(profile)
    assert "sid" in dumped  # field name is schema
    assert '"a"' not in dumped
    assert '"b"' not in dumped
