#!/usr/bin/env python3
"""Strict scalar binary decoder for exposure/outcome flags.

``parse_binary(value) -> 0 | 1 | None``

Accepted positives: ``True``, ``1`` (integral or exact real), and the
normalized tokens ``yes`` / ``true``.
Accepted negatives: ``False``, ``0``, ``no`` / ``false``.
Missing (returns None, never an event): ``None``, blank, NaN, pandas.NA,
and the declared string sentinels in ``MISSING_STRING_SENTINELS``.

Unknown tokens raise ``ValueError`` whose message does **not** echo the
raw value. Arbitrary non-empty strings are not truthy. Codes such as
``1``/``2`` are not guessed here; an explicit map belongs on a higher-level
profile config.

Clinically valid zero is ``0``, not missing.
"""

from __future__ import annotations

import math
import numbers
from typing import Any, FrozenSet, Optional

# Declared missing sentinels (matched after str.strip().lower() for strings).
# Not a category, not an event. Do not add unknown/other — those are invalid.
MISSING_STRING_SENTINELS: FrozenSet[str] = frozenset({
    "",
    "na",
    "n/a",
    "nan",
    "null",
    "none",
    "missing",
    ".",
    "-",
    "nat",
    "<na>",
    "<nat>",
})

_TRUE_TOKENS: FrozenSet[str] = frozenset({"1", "yes", "true"})
_FALSE_TOKENS: FrozenSet[str] = frozenset({"0", "no", "false"})

_INVALID_MSG = "invalid binary value"


class BinaryParseError(ValueError):
    """Invalid binary token. The message never includes the raw value."""

    def __init__(self, message: str = _INVALID_MSG) -> None:
        super().__init__(message)


def _pandas_isna(value: Any) -> bool:
    """True for scalar pandas/numpy NA. False for arrays or import-less NaN path."""
    try:
        import pandas as pd
    except ImportError:
        return False
    try:
        result = pd.isna(value)
    except (ValueError, TypeError):
        return False
    shape = getattr(result, "shape", ())
    if shape not in ((), None):
        return False
    try:
        return bool(result)
    except (ValueError, TypeError):
        return False


def is_missing_value(value: Any) -> bool:
    """True for None / blank / NaN / pandas.NA / declared missing sentinels.

    ``0`` and ``False`` are not missing. Sequences are not scalar-missing.
    """
    if value is None:
        return True
    if _pandas_isna(value):
        return True
    if isinstance(value, numbers.Real) and not isinstance(value, bool):
        try:
            fv = float(value)
        except (TypeError, ValueError, OverflowError):
            return False
        if math.isnan(fv):
            return True
    if isinstance(value, str):
        return value.strip().lower() in MISSING_STRING_SENTINELS
    return False


def _reject() -> None:
    raise BinaryParseError(_INVALID_MSG)


def parse_binary(value: Any) -> Optional[int]:
    """Return 0, 1, or None (missing). Raise ValueError for unknown tokens.

    The exception text does not include ``value``.
    """
    if is_missing_value(value):
        return None

    if isinstance(value, bool):
        return 1 if value else 0

    # numpy 2: numpy.bool is neither Python bool nor numbers.Integral.
    type_name = type(value).__name__
    if type_name in {"bool", "bool_"} and type(value).__module__.startswith("numpy"):
        return 1 if bool(value) else 0

    if isinstance(value, numbers.Integral):
        iv = int(value)
        if iv == 0:
            return 0
        if iv == 1:
            return 1
        _reject()

    if isinstance(value, numbers.Real):
        try:
            fv = float(value)
        except (TypeError, ValueError, OverflowError):
            _reject()
        if not math.isfinite(fv):
            # inf is not a missing sentinel and not a binary code
            _reject()
        if fv == 0.0:
            return 0
        if fv == 1.0:
            return 1
        _reject()

    if isinstance(value, str):
        token = value.strip().lower()
        if token in MISSING_STRING_SENTINELS:
            return None
        if token in _TRUE_TOKENS:
            return 1
        if token in _FALSE_TOKENS:
            return 0
        _reject()

    _reject()
    return None  # pragma: no cover — _reject never returns
