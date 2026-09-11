"""Strict binary parser — 0/1/None, no truthy strings, no raw-value echo."""

from __future__ import annotations

import math

import pytest

from binary_values import BinaryParseError, is_missing_value, parse_binary


def test_bool_and_exact_zero_one():
    assert parse_binary(True) == 1
    assert parse_binary(False) == 0
    assert parse_binary(1) == 1
    assert parse_binary(0) == 0
    assert parse_binary(1.0) == 1
    assert parse_binary(0.0) == 0


def test_normalized_yes_no_true_false():
    assert parse_binary("yes") == 1
    assert parse_binary("YES") == 1
    assert parse_binary("  Yes  ") == 1
    assert parse_binary("true") == 1
    assert parse_binary("True") == 1
    assert parse_binary("no") == 0
    assert parse_binary("NO") == 0
    assert parse_binary("false") == 0
    assert parse_binary("1") == 1
    assert parse_binary("0") == 0


def test_no_is_not_an_event():
    """Non-empty strings must not be treated as true."""
    assert parse_binary("no") == 0
    assert parse_binary("false") == 0


def test_sequence_no_yes_nan_zero_one():
    values = ["no", "yes", float("nan"), 0, 1]
    parsed = [parse_binary(v) for v in values]
    assert parsed == [0, 1, None, 0, 1]
    assert parsed.count(1) == 2
    assert parsed.count(0) == 2
    assert parsed.count(None) == 1


def test_declared_missing_sentinels_are_none():
    for raw in (None, "", "  ", "NA", "n/a", "NaN", "null", "None", "missing", ".", "-", float("nan")):
        assert parse_binary(raw) is None, "missing sentinel must not become an event"
        assert is_missing_value(raw) is True or (isinstance(raw, float) and math.isnan(raw))


def test_clinically_valid_zero_is_not_missing():
    assert is_missing_value(0) is False
    assert is_missing_value(0.0) is False
    assert is_missing_value(False) is False
    assert parse_binary(0) == 0
    assert parse_binary("0") == 0


def test_pandas_nullable_values():
    pd = pytest.importorskip("pandas")
    assert parse_binary(pd.NA) is None
    assert parse_binary(pd.NaT) is None
    bools = pd.Series([True, False, pd.NA], dtype="boolean")
    assert parse_binary(bools.iloc[0]) == 1
    assert parse_binary(bools.iloc[1]) == 0
    assert parse_binary(bools.iloc[2]) is None
    ints = pd.Series([0, 1, pd.NA], dtype="Int64")
    assert parse_binary(ints.iloc[0]) == 0
    assert parse_binary(ints.iloc[1]) == 1
    assert parse_binary(ints.iloc[2]) is None


def test_invalid_unknown_raises_without_echo():
    secrets = ["maybe", "exposed", "y", "n", "2", "1/2", "Kim Cheolsu", "010-1234-5678"]
    for secret in secrets:
        with pytest.raises(ValueError) as ei:
            parse_binary(secret)
        assert str(ei.value) == "invalid binary value"
        assert isinstance(ei.value, BinaryParseError)
        # Fixed message — the token is not interpolated (substring overlap with
        # "binary" is not an echo).
        assert secret not in str(ei.value).replace("invalid binary value", "")
        assert repr(secret) not in repr(ei.value)


def test_numeric_two_is_invalid_not_guessed():
    with pytest.raises(ValueError) as ei:
        parse_binary(2)
    assert "2" not in str(ei.value)
    with pytest.raises(ValueError) as ei:
        parse_binary(1.5)
    assert "1.5" not in str(ei.value)


def test_string_one_point_zero_is_invalid():
    with pytest.raises(ValueError) as ei:
        parse_binary("1.0")
    assert "1.0" not in str(ei.value)


def test_infinity_is_invalid_not_missing():
    with pytest.raises(ValueError):
        parse_binary(float("inf"))
    with pytest.raises(ValueError):
        parse_binary(float("-inf"))
