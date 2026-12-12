"""Compact JSON encode/decode on the standard library.

This replaces `orjson`, which has four published advisories with no fixed
release (PYSEC-2026-4403, -4404, -4405, -4406: a key-hash collision on
decode, a released-memoryview read, and two serializer heap overflows).
Every orjson version carries at least two of them, so pinning an older
release does not help.

The functions keep the behaviour the call sites relied on from orjson:

* `dumps` returns compact UTF-8 `bytes` (no spaces, non-ASCII kept as-is),
  so payloads on the NATS mesh are byte-for-byte what orjson wrote for
  ordinary str/int/float/bool/None/list/dict data.
* `datetime`, `date`, `time`, `UUID`, `Enum` and dataclass instances
  serialize the way orjson serialized them by default.
* Non-finite floats (`nan`, `inf`) become `null`, as orjson wrote them,
  instead of the invalid `NaN`/`Infinity` tokens `json` would emit.
* `loads` accepts `str`, `bytes`, `bytearray` and `memoryview`, rejects
  `NaN`/`Infinity` literals and invalid UTF-8 with `JSONDecodeError`, as
  orjson did.
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import json
import math
import uuid
from typing import Any

JSONDecodeError = json.JSONDecodeError

_SEPARATORS = (",", ":")


def _default(obj: Any) -> Any:
    if isinstance(obj, (datetime.datetime, datetime.date, datetime.time)):
        return obj.isoformat()
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, enum.Enum):
        return obj.value
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {
            field.name: getattr(obj, field.name) for field in dataclasses.fields(obj)
        }
    raise TypeError(f"Type is not JSON serializable: {type(obj).__name__}")


def _finite(obj: Any) -> Any:
    """A copy of `obj` with every non-finite float replaced by None."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {key: _finite(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite(value) for value in obj]
    return obj


def _finite_default(obj: Any) -> Any:
    """`_default` for the retry pass: a dataclass or Enum expanded by
    `_default` can itself hold a non-finite float that `_finite` never saw,
    so normalize what `_default` returns as well."""
    return _finite(_default(obj))


def _encode(obj: Any, default: Any = _default) -> str:
    return json.dumps(
        obj,
        ensure_ascii=False,
        separators=_SEPARATORS,
        allow_nan=False,
        default=default,
    )


def dumps(obj: Any) -> bytes:
    """Serialize `obj` to compact UTF-8 JSON bytes."""
    try:
        text = _encode(obj)
    except ValueError as error:
        if "Out of range float values" not in str(error):
            raise
        text = _encode(_finite(obj), default=_finite_default)
    return text.encode("utf-8")


def _reject_constant(name: str) -> Any:
    raise ValueError(f"invalid JSON constant {name}")


def loads(data: str | bytes | bytearray | memoryview) -> Any:
    """Parse JSON from text or UTF-8 bytes."""
    if isinstance(data, memoryview):
        data = data.tobytes()
    if isinstance(data, (bytes, bytearray)):
        try:
            data = bytes(data).decode("utf-8")
        except UnicodeDecodeError as error:
            raise JSONDecodeError(
                f"input is not valid UTF-8: {error.reason}", "", 0
            ) from error
    if not isinstance(data, str):
        raise TypeError(
            f"Input must be bytes, bytearray, memoryview, or str, not {type(data).__name__}"
        )
    try:
        return json.loads(data, parse_constant=_reject_constant)
    except JSONDecodeError:
        raise
    except ValueError as error:
        raise JSONDecodeError(str(error), data, 0) from error
