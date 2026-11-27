"""Bounded JSON diff; missing values are represented with explicit presence flags."""
from __future__ import annotations

import json
from typing import Any

from app.engine.api_engine._utils import is_number, json_equal, parse_json_path


DIFF_PROPERTIES = {
    "ignore_paths": {"type": "array", "items": {"type": "string"}},
    "ignore_profile": {
        "type": "object", "required": ["name", "ignore_paths"],
        "properties": {"name": {"type": "string", "minLength": 1},
                       "ignore_paths": {"type": "array", "items": {"type": "string"}}},
        "additionalProperties": False,
    },
    "ignore_mode": {"enum": ["merge", "replace"]},
    "tolerances": {"type": "object", "additionalProperties": {"type": "number", "minimum": 0}},
    "normalizers": {"type": "object", "additionalProperties": {"enum": ["strip", "lower", "upper"]}},
    "max_diffs": {"type": "integer", "minimum": 1, "maximum": 1000},
    "max_depth": {"type": "integer", "minimum": 1, "maximum": 200},
}


def _key(path: str) -> tuple[str, ...]:
    return tuple(map(str, parse_json_path(path)))


def _display(path: tuple[str | int, ...]) -> str:
    result = "$"
    for segment in path:
        if isinstance(segment, int):
            result += f"[{segment}]"
        elif segment and all(c.isalnum() or c in "_-" for c in segment):
            result += "." + segment
        else:
            result += "[" + json.dumps(segment, ensure_ascii=False) + "]"
    return result


def validate_diff_options(config: dict[str, Any], *, runtime: bool = False) -> None:
    from app.engine.api_engine.checks import has_template

    def known_container(key, expected_type, empty):
        value = config.get(key, empty)
        if not runtime and has_template(value) and not isinstance(value, expected_type):
            return empty
        return value

    paths = list(known_container("ignore_paths", list, []))
    profile = known_container("ignore_profile", dict, {})
    profile_paths = profile.get("ignore_paths", [])
    if runtime or not has_template(profile_paths) or isinstance(profile_paths, list):
        paths += profile_paths
    tolerances = known_container("tolerances", dict, {})
    paths += list(tolerances) + list(known_container("normalizers", dict, {}))
    for path in paths:
        if runtime or not has_template(path):
            parse_json_path(path)
    for value in tolerances.values():
        if not runtime and has_template(value):
            continue
        if not is_number(value) or value < 0:
            raise ValueError("tolerances 必须为有限非负数")


def deep_diff(expected: Any, actual: Any, **options: Any) -> dict[str, Any]:
    """Compare JSON without implicit coercion, ignores, sorting or remote access."""
    from app.engine.api_engine.checks import _validate_parameters

    _validate_parameters(options, {"type": "object", "properties": DIFF_PROPERTIES,
                                  "additionalProperties": False}, runtime=True)
    validate_diff_options(options, runtime=True)
    max_diffs = options.get("max_diffs", 100)
    max_depth = options.get("max_depth", 100)
    sources: dict[str, list[str]] = {}
    profile = options.get("ignore_profile", {})
    if options.get("ignore_mode", "merge") == "merge":
        for path in profile.get("ignore_paths", []):
            sources.setdefault(_display(parse_json_path(path)), []).append("profile:" + profile["name"])
    for path in options.get("ignore_paths", []):
        source = sources.setdefault(_display(parse_json_path(path)), [])
        if "run" not in source:
            source.append("run")
    ignores = [_key(path) for path in sources]
    tolerances = {_key(path): value for path, value in options.get("tolerances", {}).items()}
    normalizers = {_key(path): value for path, value in options.get("normalizers", {}).items()}
    differences: list[dict[str, Any]] = []
    truncated = False

    def record(path, kind, left, right, left_present=True, right_present=True):
        nonlocal truncated
        path_key = tuple(map(str, path))
        if any(path_key[:len(ignore)] == ignore for ignore in ignores):
            return
        if len(differences) >= max_diffs:
            truncated = True
            return
        differences.append({"path": _display(path), "kind": kind,
                            "expected_present": left_present, "actual_present": right_present,
                            "expected": left if left_present else None,
                            "actual": right if right_present else None})

    def check_json(value, depth=0):
        if depth > max_depth:
            raise ValueError("JSON 比较超过 max_depth")
        if value is None or isinstance(value, (str, bool)) or is_number(value):
            return
        if isinstance(value, list):
            for item in value:
                check_json(item, depth + 1)
        elif isinstance(value, dict) and all(isinstance(k, str) for k in value):
            for item in value.values():
                check_json(item, depth + 1)
        else:
            raise ValueError(f"不支持的 JSON 值类型: {type(value).__name__}")

    def walk(left, right, path=()):
        path_key = tuple(map(str, path))
        if any(path_key[:len(ignore)] == ignore for ignore in ignores):
            return
        if path_key in normalizers:
            operation = normalizers[path_key]
            left = getattr(left, operation)() if isinstance(left, str) else left
            right = getattr(right, operation)() if isinstance(right, str) else right
        if is_number(left) and is_number(right) and path_key in tolerances:
            if abs(left - right) <= tolerances[path_key]:
                return
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(left.keys() | right.keys()):
                child = path + (key,)
                child_key = tuple(map(str, child))
                if any(child_key[:len(ignore)] == ignore for ignore in ignores):
                    continue
                if key not in left or key not in right:
                    record(child, "missing", left.get(key), right.get(key), key in left, key in right)
                else:
                    walk(left[key], right[key], child)
        elif isinstance(left, list) and isinstance(right, list):
            for index in range(max(len(left), len(right))):
                if index >= len(left) or index >= len(right):
                    record(path + (index,), "missing",
                           left[index] if index < len(left) else None,
                           right[index] if index < len(right) else None,
                           index < len(left), index < len(right))
                else:
                    walk(left[index], right[index], path + (index,))
        elif not json_equal(left, right):
            same_type = type(left) is type(right) or is_number(left) and is_number(right)
            record(path, "value" if same_type else "type", left, right)

    check_json(expected)
    check_json(actual)
    walk(expected, actual)
    return {"equal": not differences, "differences": differences, "truncated": truncated,
            "ignore_paths": list(sources), "ignore_sources": sources,
            "tolerances": dict(options.get("tolerances", {})),
            "normalizers": dict(options.get("normalizers", {}))}
