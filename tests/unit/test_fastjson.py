"""Behaviour contract for the runtime's shared JSON helpers."""

import dataclasses
import importlib.metadata
import io
from datetime import date, datetime, timezone
from enum import Enum
from uuid import UUID

import pytest

from muxi.runtime.utils.fastjson import json


class Colour(Enum):
    RED = "red"


@dataclasses.dataclass
class Point:
    x: int
    colour: Colour


class TestDumps:
    def test_compact_by_default_and_keeps_unicode(self):
        assert json.dumps({"a": [1, "é"], "b": None}) == '{"a":[1,"é"],"b":null}'

    def test_any_indent_becomes_two_spaces(self):
        assert json.dumps({"a": [1]}, indent=4) == '{\n  "a": [\n    1\n  ]\n}'

    def test_sort_keys(self):
        assert json.dumps({"b": 1, "a": {"d": 1, "c": 2}}, sort_keys=True) == (
            '{"a":{"c":2,"d":1},"b":1}'
        )

    @pytest.mark.parametrize(
        "value, expected",
        [
            (datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc), '"2026-01-02T03:04:05+00:00"'),
            (date(2026, 1, 2), '"2026-01-02"'),
            (UUID(int=5), '"00000000-0000-0000-0000-000000000005"'),
            (Point(1, Colour.RED), '{"x":1,"colour":"red"}'),
            ({"n": float("nan"), "l": [float("inf"), 1.5]}, '{"n":null,"l":[null,1.5]}'),
        ],
    )
    def test_native_types(self, value, expected):
        assert json.dumps(value) == expected

    def test_default_hook_handles_other_types(self):
        assert json.dumps({"s": {1}}, default=list) == '{"s":[1]}'

    def test_unserializable_values_raise_type_error(self):
        circular = []
        circular.append(circular)
        for value in (object(), circular, "\ud800"):
            with pytest.raises(TypeError):
                json.dumps(value)

    def test_dump_writes_the_same_text(self):
        fp = io.StringIO()
        json.dump({"a": 1}, fp, indent=2)
        assert fp.getvalue() == json.dumps({"a": 1}, indent=2)


class TestLoads:
    @pytest.mark.parametrize("kind", [str, bytes, bytearray, memoryview])
    def test_input_types(self, kind):
        text = '{"a":"é"}'
        value = text if kind is str else kind(text.encode())
        assert json.loads(value) == {"a": "é"}

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "NaN",
            "[Infinity]",
            "1e400",
            '{"value":-1e400}',
            b"\xff",
            r'"\ud800"',
            '"' + chr(0xD800) + '"',
            "[" * 100_000,
            "1 2",
            None,
            5,
        ],
    )
    def test_invalid_input_raises_json_decode_error(self, value):
        with pytest.raises(json.JSONDecodeError):
            json.loads(value)

    def test_surrogate_pairs_are_accepted(self):
        assert json.loads(r'"\ud83d\ude00"') == "😀"

    def test_load_reads_a_file(self):
        assert json.load(io.StringIO("[1]")) == [1]


def test_orjson_is_not_a_dependency():
    """orjson has unpatched memory-safety bugs and must not come back."""
    requirements = importlib.metadata.requires("muxi-runtime") or []
    assert not [r for r in requirements if r.startswith("orjson")]
