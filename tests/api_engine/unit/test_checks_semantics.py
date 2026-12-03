"""Offline checks for externally observable assertion/extraction contracts."""
from types import SimpleNamespace

import pytest

from app.engine.api_engine._utils import navigate_json_path
from app.engine.api_engine.assertions import AssertionRegistry, BaseAssertion
from app.engine.api_engine.checks import validate_assertion, validate_extractor
from app.engine.api_engine.extractors import ExtractorRegistry
from app.engine.api_engine.results import AssertionOutcome, ResponseRecord
from app.engine.api_engine.specs import AssertionRule, ExtractRule


def response(body=None, raw="hello world", status=200):
    return ResponseRecord(status, "OK", {"X-Test": "ready"}, body, raw, 0, "utf-8", 12)


def check(kind, config, body=None, **kwargs):
    return AssertionRegistry.get(kind).check(response(body, **kwargs), config, SimpleNamespace(responses={}))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("core checks must not open a socket")
    monkeypatch.setattr("socket.socket", denied)


@pytest.mark.parametrize("kind,good,bad,invalid", [
    ("status_code", {"expected": 200}, {"expected": 400}, {"expected": True}),
    ("json_path", {"path": "$.value", "value": None}, {"path": "$.missing", "value": None}, {"path": "$.value", "op": "unknown", "value": None}),
    ("text_contains", {"value": "world"}, {"value": "absent"}, {"value": "world", "negate": "false"}),
    ("response_time", {"max_ms": 20}, {"max_ms": 1}, {"max_ms": float("inf")}),
    ("header", {"name": "x-test", "value": "ready"}, {"name": "missing", "op": "exists"}, {"name": "x-test", "op": "regex", "value": "["}),
    ("json_subset", {"expected": {"value": None}}, {"expected": {"missing": None}}, {}),
])
def test_builtin_pass_failure_and_configuration_error(kind, good, bad, invalid):
    assert check(kind, good, {"value": None}).passed
    mismatch = check(kind, bad, {"value": None})
    assert not mismatch.passed and mismatch.error is None
    invalid_result = check(kind, invalid, {"value": None})
    assert not invalid_result.passed and invalid_result.error
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule(kind, invalid))


@pytest.mark.parametrize("actual,expected", [(True, 1), ([True], [1]), ({"v": True}, {"v": 1})])
def test_json_equality_never_confuses_booleans_with_numbers(actual, expected):
    assert not check("json_path", {"path": "$", "value": expected}, actual).passed
    assert not check("json_subset", {"expected": expected}, actual).passed


def test_contains_and_in_use_json_equality():
    assert not check("json_path", {"path": "$", "op": "contains", "value": 1}, [True]).passed
    assert not check("json_path", {"path": "$", "op": "in", "value": [1]}, True).passed
    assert check("json_path", {"path": "$", "op": "equals", "value": 1.0}, 1).passed


def test_present_null_and_missing_are_different_for_checks_and_extractors():
    obj = response({"value": None})
    plugin = ExtractorRegistry.get("json_path")
    present = plugin.extract(obj, "value", "$.value", "fallback")
    missing = plugin.extract(obj, "value", "$.missing", None)
    assert present.succeeded and present.value is None
    assert not missing.succeeded and missing.value is None
    assert check("json_path", {"path": "$.value", "op": "exists"}, obj.body).passed
    assert check("json_path", {"path": "$.missing", "op": "not_exists"}, obj.body).passed
    assert not check("json_path", {"path": "$.value", "op": "not_exists"}, obj.body).passed


@pytest.mark.parametrize("kind,expr,body,raw,expected", [
    ("json_path", '$["a.b"][0].value', {"a.b": [{"value": 0}]}, "", 0),
    ("regex", r"trace=(\w+)", None, "trace=abc", "abc"),
    ("header", "x-TEST", None, "", "ready"),
])
def test_extractors_return_observed_values_and_explicit_misses(kind, expr, body, raw, expected):
    plugin = ExtractorRegistry.get(kind)
    outcome = plugin.extract(response(body, raw), "saved", expr, "fallback")
    assert outcome.succeeded and outcome.value == expected
    miss_expr = {"json_path": "$.missing", "regex": "absent", "header": "Missing"}[kind]
    missing = plugin.extract(response(body, raw), "saved", miss_expr, "fallback")
    assert not missing.succeeded and missing.value == "fallback"


def test_optional_regex_group_is_missing_not_a_successful_token():
    result = ExtractorRegistry.get("regex").extract(response(raw="b"), "token", "(a)?b", None)
    assert not result.succeeded


@pytest.mark.parametrize("path", ["$..a", "$.a[", "$[*]", "$foo", "$.a."])
def test_unsupported_paths_rejected_in_preflight(path):
    with pytest.raises(ValueError):
        validate_extractor(ExtractRule("v", "json_path", path))


def test_json_paths_preserve_root_null_numeric_keys_and_negative_indices():
    assert navigate_json_path(None, "$") == (True, None)
    assert navigate_json_path({"0": [10, 20]}, "0.-1") == (True, 20)
    assert navigate_json_path([], "$[0]") == (False, None)


def test_deferred_value_still_requires_structure_and_runtime_validation():
    validate_assertion(AssertionRule("status_code", {"expected": "{{status}}"}))
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("status_code", {"expected": "{{status}}"}), runtime=True)
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("status_code", {"expected": "{{status}}", "unknown": 1}))
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("json_path", {"path": "{{path}}"}))
    validate_extractor(ExtractRule("v", "regex", "{{pattern}}"))
    with pytest.raises(ValueError):
        validate_extractor(ExtractRule("v", "regex", "["))
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("status_code", {"expected": "{{unsupported[0]}}"}))
    # Dot/hyphen names are exact variable keys, still checked after resolution.
    validate_assertion(AssertionRule("status_code", {"expected": "{{ expected.status-code }}"}))
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("status_code", {"expected": "{{ expected.status-code }}"}), runtime=True)


def test_unknown_plugins_and_duplicate_registration_fail_without_losing_builtins():
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("no_such_check", {}))
    with pytest.raises(ValueError):
        validate_extractor(ExtractRule("v", "no_such_extractor", "$"))
    with pytest.raises(ValueError):
        AssertionRegistry.register(AssertionRegistry.get("status_code"))
    with pytest.raises(ValueError):
        ExtractorRegistry.register(ExtractorRegistry.get("json_path"))
    assert "status_code" in AssertionRegistry.known_types()


def test_registration_snapshot_and_capability_descriptions_are_isolated():
    class LocalRegistry(AssertionRegistry):
        _registry = {}

    class Plugin(BaseAssertion):
        type_name = "local"
        parameter_schema = {"type": "object", "properties": {"n": {"type": "number"}}}

        def __init__(self):
            self.state = []

        def check(self, response, config, ctx):
            return AssertionOutcome(self.type_name, "local", True, "ok")

    plugin = Plugin()
    LocalRegistry.register(plugin)
    snapshot = LocalRegistry.snapshot()
    plugin.state.append("changed")
    assert snapshot["local"].state == []
    with pytest.raises(TypeError):
        snapshot["other"] = plugin
    description = LocalRegistry.describe()
    description[0]["parameter_schema"]["properties"].clear()
    assert "n" in LocalRegistry.describe()[0]["parameter_schema"]["properties"]


def test_snapshots_freeze_class_metadata_and_enforce_requested_version():
    class LocalRegistry(AssertionRegistry):
        _registry = {}

    class VersionedPlugin(BaseAssertion):
        type_name = "versioned"
        version = "1.0"
        required_capabilities = ("variables",)
        parameter_schema = {"type": "object", "required": ["n"], "properties": {"n": {"type": "number"}}}

        def check(self, response, config, ctx):
            return AssertionOutcome(self.type_name, "versioned", True, "ok")

    LocalRegistry.register(VersionedPlugin())
    snapshot = LocalRegistry.snapshot()
    VersionedPlugin.version = "2.0"
    VersionedPlugin.required_capabilities = ("new_capability",)
    VersionedPlugin.parameter_schema["properties"]["n"] = {"type": "string"}
    rule = AssertionRule("versioned", {"n": 1}, version="1.0")
    validate_assertion(rule, registry=snapshot)
    assert snapshot["versioned"].required_capabilities == ("variables",)
    with pytest.raises(ValueError, match="版本不兼容"):
        validate_assertion(rule, registry=LocalRegistry.snapshot())


@pytest.mark.parametrize("version", ["2.0", "1.x", "", 1, True])
def test_incompatible_and_invalid_explicit_versions_are_rejected(version):
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("status_code", {"expected": 200}, version=version))
    with pytest.raises(ValueError):
        validate_extractor(ExtractRule("value", "json_path", "$", version=version))


def test_explicit_supported_versions_are_serialized_and_validated():
    assertion = AssertionRule("status_code", {"expected": 200}, version="1.0")
    extractor = ExtractRule("value", "json_path", "$", version="1.0")
    validate_assertion(assertion)
    validate_extractor(extractor)
    assert assertion.to_dict()["version"] == extractor.to_dict()["version"] == "1.0"
