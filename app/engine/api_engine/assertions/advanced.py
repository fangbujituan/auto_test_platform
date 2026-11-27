"""Diff, fixed-version JSON Schema and completed-response comparisons."""
from __future__ import annotations

from app.engine.api_engine._utils import compare_values, navigate_json_path, parse_json_path
from app.engine.api_engine.assertions.base import register_assertion
from app.engine.api_engine.assertions.builtin import CheckedAssertion, object_schema
from app.engine.api_engine.checks import has_template, json_schema_validator, validate_json_schema
from app.engine.api_engine.extensions.diff import DIFF_PROPERTIES, deep_diff, validate_diff_options


def _diff_config(config):
    return {key: value for key, value in config.items() if key in DIFF_PROPERTIES}


def _validate_path(config, key, runtime):
    value = config.get(key, "$")
    if runtime or not has_template(value):
        parse_json_path(value)


@register_assertion
class DiffAssertion(CheckedAssertion):
    type_name = "diff"
    parameter_schema = object_schema({"expected": {}, "path": {"type": "string", "minLength": 1},
                                      **DIFF_PROPERTIES}, ["expected"])

    def validate_config(self, config, *, runtime=False):
        _validate_path(config, "path", runtime)
        validate_diff_options(config, runtime=runtime)

    def _check(self, response, config, ctx):
        found, actual = navigate_json_path(response.body, config.get("path", "$"))
        if not found:
            return self._outcome(config, False, "比较路径不存在", config["expected"], {"present": False})
        result = deep_diff(config["expected"], actual, **_diff_config(config))
        return self._outcome(config, result["equal"], "JSON 相同" if result["equal"] else "JSON 存在差异",
                             config["expected"], result)


@register_assertion
class JsonSchemaAssertion(CheckedAssertion):
    type_name = "json_schema"
    parameter_schema = object_schema({"schema": {"type": ["object", "boolean"]},
                                      "path": {"type": "string", "minLength": 1}}, ["schema"])

    def validate_config(self, config, *, runtime=False):
        _validate_path(config, "path", runtime)
        validate_json_schema(config["schema"], runtime=runtime)

    def _check(self, response, config, ctx):
        found, actual = navigate_json_path(response.body, config.get("path", "$"))
        if not found:
            return self._outcome(config, False, "schema 校验路径不存在", config["schema"], {"present": False})
        validator = json_schema_validator(config["schema"])
        # A single validator result decides failure; bounded details do not alter it.
        errors = []
        for error in validator.iter_errors(actual):
            errors.append({"path": list(error.absolute_path), "keyword": error.validator, "message": error.message})
            if len(errors) >= 100:
                break
        return self._outcome(config, not errors, "schema 匹配" if not errors else "schema 不匹配",
                             config["schema"], {"value": actual, "errors": errors})


@register_assertion
class ResponseCompareAssertion(CheckedAssertion):
    type_name = "response_compare"
    required_capabilities = ("responses",)
    parameter_schema = object_schema({
        "response_id": {"type": "string", "minLength": 1},
        "target_id": {"type": "string", "minLength": 1},
        "path": {"type": "string", "minLength": 1},
        "other_path": {"type": "string", "minLength": 1},
        "op": {"enum": ["equals", "not_equals", "contains", "in", "gt", "gte", "lt", "lte"]},
        **DIFF_PROPERTIES,
    }, ["response_id"])

    def validate_config(self, config, *, runtime=False):
        _validate_path(config, "path", runtime)
        _validate_path(config, "other_path", runtime)
        validate_diff_options(config, runtime=runtime)
        op = config.get("op", "equals")
        if (runtime or not has_template(op)) and op not in ("equals", "not_equals") and _diff_config(config):
            raise ValueError("diff 选项仅可用于 equals/not_equals，不能被其他 op 静默忽略")

    def _check(self, response, config, ctx):
        target_id = config.get("target_id")
        if target_id is not None and target_id == getattr(ctx, "target_id", None):
            return self._outcome(config, True, "基线引用，未执行跨目标比较", actual={
                "reference_only": True, "target_id": target_id, "response_id": config["response_id"],
            })
        responses = getattr(ctx, "responses", {})
        # Target-qualified responses live in a separate key space; arbitrary
        # local response names cannot shadow a comparison baseline.
        response_key = (target_id, config["response_id"]) if target_id is not None else config["response_id"]
        previous = responses.get(response_key)
        if previous is None:
            raise ValueError(f"前序响应不可用: {response_key}")
        left_found, expected = navigate_json_path(previous.body, config.get("other_path", "$"))
        right_found, actual = navigate_json_path(response.body, config.get("path", "$"))
        if not left_found or not right_found:
            return self._outcome(config, False, "跨响应检查路径不存在",
                                 {"present": left_found, "value": expected},
                                 {"present": right_found, "value": actual})
        op = config.get("op", "equals")
        if op in ("equals", "not_equals"):
            result = deep_diff(expected, actual, **_diff_config(config))
            passed = result["equal"] if op == "equals" else not result["equal"]
            return self._outcome(config, passed, f"跨响应 {op}", expected, result)
        passed, message = compare_values(op, actual, expected)
        return self._outcome(config, passed, message, expected, actual)
