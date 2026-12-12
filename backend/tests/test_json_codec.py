"""The stdlib JSON codec that replaced orjson keeps orjson's wire format.

orjson was dropped because every release carries unfixed advisories
(PYSEC-2026-4403..4406). The expected bytes below are what orjson 3.13.0
produced for the same values, so agents on the NATS mesh (including the
Rust crates) see identical payloads after the swap.
"""

import dataclasses
import datetime
import enum
import pathlib
import re
import uuid

import pytest

from app.utils import json_codec

BACKEND = pathlib.Path(__file__).resolve().parents[1]


class _Mood(enum.Enum):
    CALM = "calm"


@dataclasses.dataclass
class _Hop:
    agent: str
    timestamp: float


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            {
                "text": "héllo — 日本",
                "n": 1,
                "f": 1.5,
                "b": True,
                "z": None,
                "l": [1, 2.25, "x", []],
            },
            '{"text":"héllo — 日本","n":1,"f":1.5,"b":true,"z":null,"l":[1,2.25,"x",[]]}'.encode(),
        ),
        (
            datetime.datetime(2026, 12, 11, 13, 0, 0, 123456),
            b'"2026-12-11T13:00:00.123456"',
        ),
        (
            datetime.datetime(2026, 12, 11, 13, 0, tzinfo=datetime.UTC),
            b'"2026-12-11T13:00:00+00:00"',
        ),
        (datetime.date(2026, 1, 2), b'"2026-01-02"'),
        (datetime.time(4, 5, 6), b'"04:05:06"'),
        (
            uuid.UUID("8e36780c-a9fe-443b-a212-001a18bc009b"),
            b'"8e36780c-a9fe-443b-a212-001a18bc009b"',
        ),
        (_Mood.CALM, b'"calm"'),
        (_Hop("brain", 1.25), b'{"agent":"brain","timestamp":1.25}'),
        ({"k": '  \x00 "q" \\'}, '{"k":"  \\u0000 \\"q\\" \\\\"}'.encode()),
        (1e16, b"1e+16"),
        (123456789012345678, b"123456789012345678"),
    ],
)
def test_dumps_matches_orjson_bytes(value, expected):
    assert json_codec.dumps(value) == expected


def test_dumps_writes_non_finite_floats_as_null_like_orjson():
    payload = {
        "scores": [float("nan"), float("inf"), -float("inf"), 0.5],
        "x": float("nan"),
    }
    assert json_codec.dumps(payload) == b'{"scores":[null,null,null,0.5],"x":null}'


class _Level(enum.Enum):
    UNKNOWN = float("nan")


def test_dumps_writes_non_finite_floats_inside_dataclasses_and_enums_as_null():
    # orjson wrote {"hop":{"agent":"brain","timestamp":null},"level":null}.
    # The retry pass used to miss values that only appear once `_default`
    # expands a dataclass or Enum, so this raised instead.
    payload = {"hop": _Hop("brain", float("nan")), "level": _Level.UNKNOWN}
    assert (
        json_codec.dumps(payload)
        == b'{"hop":{"agent":"brain","timestamp":null},"level":null}'
    )
    assert json_codec.dumps(_Hop("brain", float("inf"))) == (
        b'{"agent":"brain","timestamp":null}'
    )


def test_dumps_rejects_unknown_types():
    with pytest.raises(TypeError):
        json_codec.dumps({"handle": object()})


@pytest.mark.parametrize(
    "raw",
    ['{"a":[1,"é"]}', '{"a":[1,"é"]}'.encode(), bytearray('{"a":[1,"é"]}'.encode())],
)
def test_loads_accepts_text_and_bytes(raw):
    assert json_codec.loads(raw) == {"a": [1, "é"]}


def test_loads_accepts_a_memoryview_by_copying_it():
    buffer = bytearray(b'{"ok":true}')
    view = memoryview(buffer)
    assert json_codec.loads(view) == {"ok": True}


@pytest.mark.parametrize("raw", ['{"x": NaN}', "[Infinity]", "-Infinity"])
def test_loads_rejects_non_standard_constants(raw):
    with pytest.raises(json_codec.JSONDecodeError):
        json_codec.loads(raw)


def test_loads_reports_invalid_utf8_as_a_decode_error():
    with pytest.raises(json_codec.JSONDecodeError):
        json_codec.loads(b'{"a":"\xff"}')


def test_loads_rejects_non_text_input_with_type_error():
    with pytest.raises(TypeError):
        json_codec.loads(42)


def test_decode_error_is_a_value_error_for_existing_handlers():
    assert issubclass(json_codec.JSONDecodeError, ValueError)


def test_round_trip_keeps_colliding_style_keys_distinct():
    # PYSEC-2026-4403: orjson's key cache could hand one key's value to a
    # different key. The stdlib decoder compares keys by value.
    document = {f"key_{i}": i for i in range(2_000)}
    assert json_codec.loads(json_codec.dumps(document)) == document


def test_orjson_is_no_longer_a_dependency_or_import():
    requirements = (BACKEND / "requirements-base.txt").read_text()
    assert not re.search(r"^\s*orjson\b", requirements, re.MULTILINE)
    offenders = [
        str(path.relative_to(BACKEND))
        for path in (BACKEND / "app").rglob("*.py")
        if re.search(
            r"^\s*(import orjson|from orjson\b)", path.read_text(), re.MULTILINE
        )
    ]
    assert offenders == []
