"""
Shared JSON helpers with one consistent behaviour across the runtime.

Usage:
    from muxi.runtime.utils.fastjson import json

Supported functions: dumps, loads, dump, load, JSONDecodeError.

This module used to wrap orjson. orjson has unpatched memory-corruption and
key-confusion vulnerabilities in every release up to and including 3.13.0
(CVE-2026-120506, CVE-2026-111182, CVE-2026-111186, CVE-2026-111189), so it is
now built on the standard library. The behaviour callers rely on is unchanged:

- Output is compact by default, or 2-space indented when indent is truthy.
  Any non-None indent value (e.g. indent=4) is coerced to 2-space output.
- Non-ASCII text is written as is, not escaped.
- datetime, date, time, UUID, Enum and dataclass values serialize natively.
  NaN and Infinity serialize as null.
- dumps raises TypeError for anything it cannot serialize.
- loads accepts str, bytes, bytearray and memoryview, and raises
  JSONDecodeError for any invalid input, including NaN, Infinity, floats out
  of range, invalid UTF-8, lone surrogates and nesting that is too deep.
- separators, parsing hooks (object_hook, parse_float, parse_int,
  parse_constant, cls) and formatting options (skipkeys, ensure_ascii,
  check_circular, allow_nan) are accepted but ignored.
"""

import dataclasses
import json as _json
import math
from datetime import date, datetime, time
from enum import Enum
from uuid import UUID

JSONDecodeError = _json.JSONDecodeError


def _native_default(default):
    """Build an encoder hook for the extra types, falling back to ``default``."""

    def encode(value):
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, (datetime, date, time)):
            return value.isoformat()
        if isinstance(value, UUID):
            return str(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {
                f.name: getattr(value, f.name)
                for f in dataclasses.fields(value)
                if not f.name.startswith("_")
            }
        if default is not None:
            return default(value)
        raise TypeError(f"Type is not JSON serializable: {type(value).__name__}")

    return encode


def _non_finite_to_none(value):
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _non_finite_to_none(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_non_finite_to_none(v) for v in value]
    return value


def dumps(obj, *, indent=None, separators=None, sort_keys=False, default=None, **kwargs) -> str:
    encode = _native_default(default)
    options = {
        "ensure_ascii": False,
        "allow_nan": False,
        "sort_keys": sort_keys,
        "indent": 2 if indent else None,
        "separators": (",", ": ") if indent else (",", ":"),
    }
    try:
        try:
            text = _json.dumps(obj, default=encode, **options)
        except ValueError:
            # NaN or Infinity somewhere in the data (a circular reference also
            # lands here, and fails again below). Rare, so only pay for the
            # extra pass when it happens.
            text = _json.dumps(
                _non_finite_to_none(obj),
                default=lambda value: _non_finite_to_none(encode(value)),
                **options,
            )
        text.encode("utf-8")  # reject lone surrogates here, not at the caller's write
    except (ValueError, RecursionError) as e:
        raise TypeError(f"Object is not JSON serializable: {e}") from e
    return text


def _reject_constant(name):
    raise ValueError(f"{name} is not valid JSON")


def _parse_finite_float(text):
    value = float(text)
    if math.isinf(value):
        raise ValueError(f"{text} is out of range")
    return value


def loads(s, **kwargs):
    if isinstance(s, (bytes, bytearray, memoryview)):
        try:
            s = str(s, "utf-8")
        except UnicodeDecodeError as e:
            raise JSONDecodeError(f"Input is not valid UTF-8: {e}", "", 0) from e
    elif not isinstance(s, str):
        raise JSONDecodeError("Input must be bytes, bytearray, memoryview, or str", "", 0)
    try:
        if not s.isascii():
            s.encode("utf-8")  # reject lone surrogates already in the text
        result = _json.loads(s, parse_float=_parse_finite_float, parse_constant=_reject_constant)
        if "\\ud" in s or "\\uD" in s:
            # Surrogate escapes are only valid in pairs; the stdlib lets lone ones through.
            _json.dumps(result, ensure_ascii=False).encode("utf-8")
    except JSONDecodeError:
        raise
    except (ValueError, RecursionError) as e:
        raise JSONDecodeError(str(e), s, 0) from e
    return result


def dump(obj, fp, *, indent=None, separators=None, sort_keys=False, default=None, **kwargs):
    fp.write(dumps(obj, indent=indent, sort_keys=sort_keys, default=default))


def load(fp, **kwargs):
    return loads(fp.read())


class _FastJsonModule:
    """Mimics the stdlib json module interface so `import fastjson as json` works."""

    dumps = staticmethod(dumps)
    loads = staticmethod(loads)
    dump = staticmethod(dump)
    load = staticmethod(load)
    JSONDecodeError = JSONDecodeError


json = _FastJsonModule()
