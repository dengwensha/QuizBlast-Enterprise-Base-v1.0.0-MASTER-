"""Database-independent, strict comparison of structured JSON inventories."""
from dataclasses import dataclass
import json
import math


class MetadataError(ValueError):
    """Invalid comparison input; messages intentionally exclude input values."""


@dataclass(frozen=True)
class SectionSpec:
    keys: tuple[str, ...]
    fields: frozenset[str]
    allow_empty_keys: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Difference:
    section: str
    kind: str
    fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comparison:
    matched: int
    differences: tuple[Difference, ...]

    @property
    def passed(self) -> bool:
        return not self.differences


def _json_value(value):
    if type(value) in (str, int, bool, type(None)):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for item in value:
            _json_value(item)
        return
    if type(value) is dict and all(type(k) is str for k in value):
        for item in value.values():
            _json_value(item)
        return
    raise MetadataError("Invalid JSON metadata value")


def _canonical(value):
    _json_value(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":"))


def _index(rows, spec):
    if type(rows) is not list:
        raise MetadataError("Invalid metadata section")
    result = {}
    for row in rows:
        if type(row) is not dict or set(row) != spec.fields:
            raise MetadataError("Invalid metadata fields")
        _canonical(row)
        key = tuple(row[k] for k in spec.keys)
        if any(type(v) is not str or (not v.strip() and
               not (v == "" and k in spec.allow_empty_keys))
               for k, v in zip(spec.keys, key)):
            raise MetadataError("Invalid metadata identity")
        if key in result:
            raise MetadataError("Duplicate metadata identity")
        result[key] = row
    return result


def compare(expected, actual, specs):
    """Compare JSON rows as unordered sets, preserving field/list semantics.

    The caller defines trusted section and field names. Results never include
    row identities or values. Invalid inputs raise MetadataError, not PASS.
    """
    if type(specs) is not dict or not specs:
        raise MetadataError("Invalid section specifications")
    for name, spec in specs.items():
        if (type(name) is not str or not name or
                not isinstance(spec, SectionSpec) or
                type(spec.keys) is not tuple or not spec.keys or
                any(type(k) is not str or not k for k in spec.keys) or
                len(set(spec.keys)) != len(spec.keys) or
                type(spec.fields) is not frozenset or
                any(type(f) is not str or not f for f in spec.fields) or
                not set(spec.keys).issubset(spec.fields) or
                type(spec.allow_empty_keys) is not frozenset or
                not spec.allow_empty_keys.issubset(spec.keys)):
            raise MetadataError("Invalid section specifications")
    for inventory in (expected, actual):
        if type(inventory) is not dict or set(inventory) != set(specs):
            raise MetadataError("Invalid metadata sections")
    matched = 0
    differences = []
    for name in sorted(specs):
        left = _index(expected[name], specs[name])
        right = _index(actual[name], specs[name])
        for key in sorted(left.keys() | right.keys()):
            if key not in right:
                differences.append(Difference(name, "MISSING"))
            elif key not in left:
                differences.append(Difference(name, "UNEXPECTED"))
            else:
                fields = tuple(f for f in sorted(specs[name].fields)
                               if _canonical(left[key][f]) != _canonical(right[key][f]))
                if fields:
                    differences.append(Difference(name, "MODIFIED", fields))
                else:
                    matched += 1
    return Comparison(matched, tuple(differences))
