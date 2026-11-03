# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bounded JSON shapes for model arguments.

Adapted from the pilot src/ciw/agent_tools.py `_shape_json` and `_shape_schema`.
net_inspect, net_observe, and net_compare are the pilot names for
capture_inspect, observe, and compare.
"""

from __future__ import annotations

import math
from typing import Any

NET_TOOLS = {
    "net_inspect": "capture_inspect",
    "net_observe": "observe",
    "net_compare": "compare",
}


def shape_json(value: Any, *, nodes: int = 262144) -> None:
    remaining = [nodes]
    active: set[int] = set()

    def visit(item: Any, depth: int) -> None:
        remaining[0] -= 1
        if remaining[0] < 0 or depth > 24:
            raise ValueError("Argument traversal exceeds bounds")
        if item is None or isinstance(item, bool):
            return
        if isinstance(item, str):
            if len(item) > 65536:
                raise ValueError("Argument text exceeds bounds")
            return
        if isinstance(item, (int, float)):
            if isinstance(item, int) and item.bit_length() > 1024:
                raise ValueError("Argument number exceeds bounds")
            if not math.isfinite(item):
                raise ValueError("Argument number exceeds bounds")
            return
        if not isinstance(item, (list, dict)) or len(item) > (65536 if isinstance(item, list) else 1024):
            raise ValueError("Argument is not bounded JSON")
        if id(item) in active:
            raise ValueError("Argument contains a cycle")
        active.add(id(item))
        try:
            if isinstance(item, dict):
                for key, child in item.items():
                    if not isinstance(key, str) or not key.strip() or len(key) > 512:
                        raise ValueError("Argument object key exceeds bounds")
                    visit(child, depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
        finally:
            active.remove(id(item))

    visit(value, 0)


_SHAPE_TYPES = {
    "string": (str,),
    "object": (dict,),
    "integer": (int,),
    "array": (list,),
    "boolean": (bool,),
    "null": (type(None),),
    "number": (int, float),
}
_SHAPE_KEYS = frozenset(
    {
        "type",
        "enum",
        "const",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "minItems",
        "maxItems",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "pattern",
        "anyOf",
        "oneOf",
    }
)
_SHAPE_PATTERNS = {
    "^sha256:[0-9a-f]{64}$": frozenset("0123456789abcdef"),
    "^sha256:[a-fA-F0-9]{64}$": frozenset("0123456789abcdefABCDEF"),
}


class ShapeMismatch(ValueError):
    """A supported schema did not match. This is not a grant."""


def shape_schema(spec: Any) -> None:
    """Check every branch before matching, including branches that are not selected."""
    if type(spec) is not dict or set(spec) - _SHAPE_KEYS:
        raise ValueError("Unsupported argument schema")
    if "type" in spec and (type(spec["type"]) is not str or spec["type"] not in _SHAPE_TYPES):
        raise ValueError("Unsupported argument schema type")
    if "enum" in spec and (type(spec["enum"]) is not list or not 1 <= len(spec["enum"]) <= 256):
        raise ValueError("Invalid argument schema enum")
    for low, high in (("minLength", "maxLength"), ("minItems", "maxItems"), ("minimum", "maximum")):
        for name in (low, high):
            if name in spec:
                bound = spec[name]
                if low == "minimum":
                    valid = type(bound) in (int, float) and abs(bound) <= 1e150 and math.isfinite(bound)
                else:
                    valid = type(bound) is int and 0 <= bound <= 2**53
                if not valid:
                    raise ValueError("Invalid argument schema bound")
        if low in spec and high in spec and spec[low] > spec[high]:
            raise ValueError("Invalid argument schema interval")
    if "pattern" in spec and (type(spec["pattern"]) is not str or spec["pattern"] not in _SHAPE_PATTERNS):
        raise ValueError("Unsupported argument schema pattern")
    if "required" in spec:
        names = spec["required"]
        if type(names) is not list or any(type(name) is not str for name in names) or len(names) != len(set(names)):
            raise ValueError("Invalid argument schema required fields")
    if "additionalProperties" in spec and type(spec["additionalProperties"]) is not bool:
        raise ValueError("Unsupported argument schema additional properties")
    if "properties" in spec:
        if type(spec["properties"]) is not dict:
            raise ValueError("Invalid argument schema properties")
        for child in spec["properties"].values():
            shape_schema(child)
    if "items" in spec:
        shape_schema(spec["items"])
    for name in ("anyOf", "oneOf"):
        if name in spec:
            branches = spec[name]
            if type(branches) is not list or not 1 <= len(branches) <= 64:
                raise ValueError("Invalid argument schema alternatives")
            for child in branches:
                shape_schema(child)


def shape(value: Any, spec: Any) -> None:
    """Match a bounded schema. Validation does not change values or grant permissions."""
    shape_json(spec, nodes=4096)
    shape_schema(spec)
    shape_json(value)
    remaining = [1048576]

    def tick() -> None:
        remaining[0] -= 1
        if remaining[0] < 0:
            raise ValueError("Argument validation work exceeds bounds")

    def same(left: Any, right: Any) -> bool:
        tick()
        if type(left) is not type(right):
            return False
        if type(left) is list:
            return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right))
        if type(left) is dict:
            return left.keys() == right.keys() and all(same(left[key], right[key]) for key in left)
        return left == right

    def check(item: Any, rule: dict[str, Any]) -> None:
        tick()
        for name in ("anyOf", "oneOf"):
            if name in rule:
                matched = 0
                for child in rule[name]:
                    try:
                        check(item, child)
                        matched += 1
                    except ShapeMismatch:
                        pass
                if not matched or (name == "oneOf" and matched != 1):
                    raise ShapeMismatch("Argument does not match declared alternatives")
        kind = type(item)
        if "type" in rule and kind not in _SHAPE_TYPES[rule["type"]]:
            raise ShapeMismatch("Argument has incorrect type")
        if ("enum" in rule and not any(same(item, option) for option in rule["enum"])) or (
            "const" in rule and not same(item, rule["const"])
        ):
            raise ShapeMismatch("Argument is outside the declared set")
        if kind is str:
            if not rule.get("minLength", 0) <= len(item) <= rule.get("maxLength", 65536):
                raise ShapeMismatch("Argument text exceeds bounds")
            if "pattern" in rule and (
                len(item) != 71 or not item.startswith("sha256:") or not set(item[7:]) <= _SHAPE_PATTERNS[rule["pattern"]]
            ):
                raise ShapeMismatch("Argument does not match declared pattern")
        if kind in (int, float) and kind is not bool:
            default = 2**53 if kind is int else 1e150
            if not rule.get("minimum", -default) <= item <= rule.get("maximum", default):
                raise ShapeMismatch("Numeric argument exceeds bounds")
        if kind is list:
            if not rule.get("minItems", 0) <= len(item) <= rule.get("maxItems", 65536):
                raise ShapeMismatch("Array argument exceeds bounds")
            if "items" in rule:
                for child in item:
                    check(child, rule["items"])
        if kind is dict:
            properties = rule.get("properties", {})
            extras = item.keys() - properties.keys()
            additional = rule.get("additionalProperties", "properties" not in rule)
            if not set(rule.get("required", ())) <= item.keys() or (extras and not additional):
                raise ShapeMismatch("Unexpected or missing tool arguments")
            for name in item.keys() & properties.keys():
                check(item[name], properties[name])

    check(value, spec)


def select_fields(document: Any, selector: list[Any], *, offset: int = 0, limit: int = 20) -> Any:
    """Page a frozen artifact the way net_inspect does. No paths are accepted."""
    current = document
    for step in selector:
        if isinstance(step, str):
            if not isinstance(current, dict) or step not in current:
                raise KeyError(step)
            current = current[step]
        elif isinstance(step, int):
            if not isinstance(current, list) or step >= len(current):
                raise IndexError(step)
            current = current[step]
        else:
            raise TypeError(step)
    if isinstance(current, list):
        return current[offset : offset + limit]
    return current
