"""Deterministic JSON paths and comparisons shared by checks and extractors."""
from __future__ import annotations

import json
import math
import re
from typing import Any


def parse_json_path(path: str) -> tuple[str | int, ...]:
    """Parse $, dotted keys/indices, numeric brackets and JSON-quoted keys.

    Wildcards, filters, recursive descent and executable expressions are rejected.
    Numeric dotted keys stay strings so an object key '0' is not lost.
    """
    if not isinstance(path, str) or not path:
        raise ValueError("JSON path 必须是非空字符串")
    text = path if path.startswith("$") else "$." + path
    parts: list[str | int] = []
    index = 1
    while index < len(text):
        if text[index] == ".":
            match = re.match(r"[^.\[\]$*]+", text[index + 1:])
            if not match:
                raise ValueError(f"不支持的 JSON path: {path!r}")
            parts.append(match.group())
            index += 1 + len(match.group())
        elif text[index] == "[":
            tail = text[index + 1:]
            if tail.startswith('"'):
                try:
                    key, length = json.JSONDecoder().raw_decode(tail)
                except ValueError as exc:
                    raise ValueError(f"不支持的 JSON path: {path!r}") from exc
                if not isinstance(key, str) or tail[length:length + 1] != "]":
                    raise ValueError(f"不支持的 JSON path: {path!r}")
                parts.append(key)
                index += length + 2
            else:
                match = re.match(r"(-?\d+)\]", tail)
                if not match:
                    raise ValueError(f"不支持的 JSON path: {path!r}")
                parts.append(int(match.group(1)))
                index += len(match.group()) + 1
        else:
            raise ValueError(f"不支持的 JSON path: {path!r}")
    return tuple(parts)


def navigate_json_path(data: Any, path: str) -> tuple[bool, Any]:
    """Return (found, value), preserving present null separately from missing."""
    current = data
    for part in parse_json_path(path):
        if isinstance(current, dict) and isinstance(part, str) and part in current:
            current = current[part]
        elif isinstance(current, list) and (
            isinstance(part, int) or isinstance(part, str) and re.fullmatch(r"-?\d+", part)
        ):
            index = int(part)
            if not -len(current) <= index < len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return not isinstance(value, float) or math.isfinite(value)


def json_equal(left: Any, right: Any) -> bool:
    """JSON equality: booleans never equal numbers; arrays keep their order."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(json_equal(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    if is_number(left) and is_number(right):
        return left == right
    return type(left) is type(right) and left == right


def compare_values(op: str, actual: Any, expected: Any) -> tuple[bool, str]:
    if op in ("equals", "not_equals"):
        matched = json_equal(actual, expected)
        return (matched if op == "equals" else not matched), f"期望 {op} {expected!r}, 实际 {actual!r}"
    if op in ("contains", "in"):
        container, value = (actual, expected) if op == "contains" else (expected, actual)
        if isinstance(container, list):
            matched = any(json_equal(value, item) for item in container)
        elif isinstance(container, dict):
            matched = isinstance(value, str) and value in container
        elif isinstance(container, str):
            matched = isinstance(value, str) and value in container
        else:
            matched = False
        return matched, f"期望 {op} {expected!r}, 实际 {actual!r}"
    if op == "regex":
        if not isinstance(expected, str):
            raise ValueError("regex value 必须为字符串")
        try:
            regex = re.compile(expected)
        except re.error as exc:
            raise ValueError(f"正则非法: {exc}") from exc
        return isinstance(actual, str) and regex.search(actual) is not None, f"期望 regex {expected!r}, 实际 {actual!r}"
    if op in ("gt", "gte", "lt", "lte"):
        if not is_number(expected):
            raise ValueError("数值比较 value 必须为有限数值，不能是 bool")
        if not is_number(actual):
            return False, f"实际值不是有限数值: {actual!r}"
        matched = {"gt": actual > expected, "gte": actual >= expected,
                   "lt": actual < expected, "lte": actual <= expected}[op]
        return matched, f"期望 {op} {expected!r}, 实际 {actual!r}"
    raise ValueError(f"不支持的 op: {op}")
