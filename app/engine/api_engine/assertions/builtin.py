"""Built-in assertions: explicit configuration errors and typed JSON semantics."""
from __future__ import annotations

import re
from typing import Any

from app.engine.api_engine._utils import compare_values, is_number, json_equal, navigate_json_path, parse_json_path
from app.engine.api_engine.assertions.base import BaseAssertion, register_assertion
from app.engine.api_engine.checks import _validate_parameters, has_template
from app.engine.api_engine.results import AssertionOutcome


COMPARISON_OPS = ["equals", "not_equals", "contains", "in", "regex", "gt", "gte", "lt", "lte"]


def object_schema(properties, required=()):
    return {"type": "object", "properties": {"name": {"type": "string"}, **properties},
            "required": list(required), "additionalProperties": False}


def _known(value, runtime):
    return runtime or not has_template(value)


def validate_comparison(config, *, runtime=False):
    op = config.get("op", "equals")
    if not _known(op, runtime):
        return
    if op not in ("exists", "not_exists") and "value" not in config:
        raise ValueError("config.value 必填（exists/not_exists 除外）")
    expected = config.get("value")
    if not _known(expected, runtime):
        return
    if op == "regex":
        if not isinstance(expected, str):
            raise ValueError("config.value 必须是正则字符串")
        try:
            re.compile(expected)
        except re.error as exc:
            raise ValueError(f"正则非法: {exc}") from exc
    elif op in ("gt", "gte", "lt", "lte") and not is_number(expected):
        raise ValueError("config.value 必须为有限数值，不能为 bool")
    elif op == "in" and not isinstance(expected, (list, dict, str)):
        raise ValueError("in 的 config.value 必须为数组、对象或字符串")


class CheckedAssertion(BaseAssertion):
    """Runtime validation also protects callers that invoke a plugin directly."""

    def check(self, response, config, ctx):
        try:
            _validate_parameters(config, self.parameter_schema, runtime=True)
            self.validate_config(config, runtime=True)
            return self._check(response, config, ctx)
        except Exception as exc:
            return AssertionOutcome(
                type=self.type_name, name=str(config.get("name", self.type_name)) if isinstance(config, dict) else self.type_name,
                passed=False, message=str(exc), error=f"{type(exc).__name__}: {exc}",
            )

    def _outcome(self, config, passed, message, expected=None, actual=None):
        return AssertionOutcome(type=self.type_name, name=config.get("name") or self.type_name,
                                passed=passed, message=message, expected=expected, actual=actual)


@register_assertion
class StatusCodeAssertion(CheckedAssertion):
    type_name = "status_code"
    parameter_schema = object_schema({"expected": {"type": "integer", "minimum": 100, "maximum": 599}}, ["expected"])

    def _check(self, response, config, ctx):
        expected = config["expected"]
        return self._outcome(config, response.status_code == expected,
                             f"期望 {expected}, 实际 {response.status_code}", expected, response.status_code)


@register_assertion
class JsonPathAssertion(CheckedAssertion):
    type_name = "json_path"
    parameter_schema = object_schema({"path": {"type": "string", "minLength": 1},
                                      "op": {"enum": COMPARISON_OPS + ["exists", "not_exists"]},
                                      "value": {}}, ["path"])

    def validate_config(self, config, *, runtime=False):
        if _known(config["path"], runtime):
            parse_json_path(config["path"])
        validate_comparison(config, runtime=runtime)

    def _check(self, response, config, ctx):
        path, op = config["path"], config.get("op", "equals")
        found, actual = navigate_json_path(response.body, path)
        if op in ("exists", "not_exists"):
            return self._outcome(config, found if op == "exists" else not found,
                                 f"路径 {path} {'存在' if found else '不存在'}", op, found)
        expected = config["value"]
        if not found:
            return self._outcome(config, False, f"路径 {path} 不存在", expected, {"present": False})
        passed, message = compare_values(op, actual, expected)
        return self._outcome(config, passed, message, expected, actual)

    _compare = staticmethod(compare_values)


@register_assertion
class TextContainsAssertion(CheckedAssertion):
    type_name = "text_contains"
    parameter_schema = object_schema({"value": {"type": "string"}, "negate": {"type": "boolean"},
                                      "case_sensitive": {"type": "boolean"}}, ["value"])

    def _check(self, response, config, ctx):
        actual = response.body_raw if response.body_raw is not None else ""
        if isinstance(actual, bytes):
            actual = actual.decode(response.encoding or "utf-8", errors="replace")
        if not isinstance(actual, str):
            raise ValueError("响应 body_raw 必须为文本或 bytes 数据")
        needle = config["value"]
        haystack = actual
        if not config.get("case_sensitive", True):
            needle, haystack = needle.lower(), haystack.lower()
        matched = needle in haystack
        passed = not matched if config.get("negate", False) else matched
        return self._outcome(config, passed, f"文本 {'包含' if matched else '不包含'} {config['value']!r}", config["value"], actual)


@register_assertion
class ResponseTimeAssertion(CheckedAssertion):
    type_name = "response_time"
    parameter_schema = object_schema({"max_ms": {"type": "number", "minimum": 0}}, ["max_ms"])

    def validate_config(self, config, *, runtime=False):
        value = config["max_ms"]
        if _known(value, runtime) and (not is_number(value) or value < 0):
            raise ValueError("config.max_ms 必须为有限非负数值")

    def _check(self, response, config, ctx):
        actual, expected = response.elapsed_ms, config["max_ms"]
        passed = is_number(actual) and actual <= expected
        return self._outcome(config, passed, f"耗时 {actual}ms, 上限 {expected}ms", expected, actual)


@register_assertion
class HeaderAssertion(CheckedAssertion):
    type_name = "header"
    parameter_schema = object_schema({"name": {"type": "string", "minLength": 1},
                                      "op": {"enum": ["exists", "not_exists", "equals", "not_equals", "contains", "regex"]},
                                      "value": {}}, ["name"])

    def validate_config(self, config, *, runtime=False):
        validate_comparison(config, runtime=runtime)

    def _check(self, response, config, ctx):
        key, op = config["name"].lower(), config.get("op", "equals")
        headers = {name.lower(): value for name, value in (response.headers or {}).items()}
        found = key in headers
        actual = headers.get(key)
        if op in ("exists", "not_exists"):
            return self._outcome(config, found if op == "exists" else not found,
                                 f"Header {key} {'存在' if found else '不存在'}", op, actual)
        if not found:
            return self._outcome(config, False, f"Header {key} 不存在", config["value"], {"present": False})
        passed, message = compare_values(op, actual, config["value"])
        return self._outcome(config, passed, message, config["value"], actual)


@register_assertion
class JsonSubsetAssertion(CheckedAssertion):
    type_name = "json_subset"
    parameter_schema = object_schema({"expected": {}}, ["expected"])

    def _check(self, response, config, ctx):
        diffs: list[str] = []
        passed = self._matches(config["expected"], response.body, path="$", diffs=diffs)
        return self._outcome(config, passed, "子结构匹配通过" if passed else "; ".join(diffs[:5]),
                             config["expected"], response.body)

    def _matches(self, expected: Any, actual: Any, *, path: str, diffs: list[str]) -> bool:
        if isinstance(expected, dict):
            if not isinstance(actual, dict):
                diffs.append(f"{path}: 期望对象, 实际 {type(actual).__name__}")
                return False
            matched = True
            for key, value in expected.items():
                if key not in actual:
                    diffs.append(f"{path}.{key}: 缺字段")
                    matched = False
                elif not self._matches(value, actual[key], path=f"{path}.{key}", diffs=diffs):
                    matched = False
            return matched
        if isinstance(expected, list):
            if not isinstance(actual, list) or len(expected) != len(actual):
                diffs.append(f"{path}: 数组类型或长度不同")
                return False
            matched = True
            for index, (left, right) in enumerate(zip(expected, actual)):
                if not self._matches(left, right, path=f"{path}[{index}]", diffs=diffs):
                    matched = False
            return matched
        matched = json_equal(expected, actual)
        if not matched:
            diffs.append(f"{path}: 期望 {expected!r}, 实际 {actual!r}")
        return matched
