"""Diff/schema/response relations run against data only, without business I/O."""
import json
from types import SimpleNamespace

import pytest

from app.engine.api_engine.assertions import AssertionRegistry
from app.engine.api_engine.checks import validate_assertion
from app.engine.api_engine.extensions.diff import deep_diff
from app.engine.api_engine.results import ResponseRecord
from app.engine.api_engine.specs import AssertionRule


def response(body):
    return ResponseRecord(200, "OK", {}, body, json.dumps(body), 0, "utf-8", 0)


def check(kind, config, body, previous=None):
    return AssertionRegistry.get(kind).check(response(body), config, SimpleNamespace(responses=previous or {}))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("schema/checks must never retrieve remote resources")
    monkeypatch.setattr("socket.socket", denied)


def test_diff_preserves_missing_null_types_array_order_and_json_serialization():
    result = deep_diff({"missing": None, "flag": True, "items": [1, 2]}, {"flag": 1, "items": [2, 1]})
    assert not result["equal"]
    missing = next(item for item in result["differences"] if item["path"] == "$.missing")
    assert missing["expected_present"] and not missing["actual_present"]
    assert any(item["kind"] == "type" for item in result["differences"])
    assert len(result["differences"]) == 4
    json.dumps(result, allow_nan=False)


def test_diff_policy_is_explicit_path_scoped_and_does_not_modify_input():
    expected = {"price": 10, "untolerated": 10, "label": " READY ", "id": 1}
    actual = {"price": 10.01, "untolerated": 10.01, "label": "READY", "id": 2}
    result = deep_diff(expected, actual, tolerances={"$.price": 0.02},
                       normalizers={"$.label": "strip"}, ignore_paths=["$.id"])
    assert [item["path"] for item in result["differences"]] == ["$.untolerated"]
    assert expected["label"] == " READY "
    assert not deep_diff(expected, actual)["equal"]


def test_ignore_profile_merges_with_sources_and_replacement_is_explicit():
    options = {"ignore_profile": {"name": "generated", "ignore_paths": ["$.id"]},
               "ignore_paths": ["$.id", "$.timestamp"]}
    merged = deep_diff({"id": 1, "timestamp": 1}, {"id": 2, "timestamp": 2}, **options)
    assert merged["equal"] and merged["ignore_sources"]["$.id"] == ["profile:generated", "run"]
    replaced = deep_diff({"id": 1}, {"id": 2}, ignore_profile=options["ignore_profile"],
                        ignore_mode="replace", ignore_paths=[])
    assert not replaced["equal"] and replaced["ignore_paths"] == []


def test_diff_bounds_limit_details_without_turning_failures_into_success():
    result = deep_diff([1, 2, 3], [4, 5, 6], max_diffs=1)
    assert not result["equal"] and result["truncated"] and len(result["differences"]) == 1
    with pytest.raises(ValueError):
        deep_diff([[[1]]], [[[1]]], max_depth=1)
    with pytest.raises(ValueError):
        deep_diff(1, 2, tolerances={"$": float("inf")})
    with pytest.raises(ValueError):
        deep_diff({"unsupported": object()}, {})


def test_diff_assertion_reports_data_mismatch_and_configuration_error_separately():
    mismatch = check("diff", {"expected": {"v": None}}, {})
    assert not mismatch.passed and mismatch.error is None
    invalid = check("diff", {"expected": {}, "normalizers": {"$": "arbitrary_function"}}, {})
    assert not invalid.passed and invalid.error


def test_schema_uses_draft_2020_12_and_document_local_refs():
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$defs": {"id": {"type": "integer"}},
              "type": "object", "required": ["id"], "properties": {"id": {"$ref": "#/$defs/id"}}}
    validate_assertion(AssertionRule("json_schema", {"schema": schema}))
    assert check("json_schema", {"schema": schema}, {"id": 3}).passed
    invalid_data = check("json_schema", {"schema": schema}, {"id": True})
    assert not invalid_data.passed and invalid_data.error is None
    assert check("json_schema", {"schema": True}, None).passed
    assert not check("json_schema", {"schema": False}, None).passed


@pytest.mark.parametrize("schema", [
    {"type": "unknown_type"}, {"$ref": "https://example.invalid/schema"},
    {"$ref": "file:///etc/passwd"}, {"$ref": "#/$defs/missing"},
    {"$schema": "https://json-schema.org/draft-07/schema", "type": "object"},
    {"$schema": "https://example.invalid/unknown-dialect", "type": "object"},
])
def test_invalid_or_external_schemas_are_rejected_before_execution(schema):
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("json_schema", {"schema": schema}))
    result = check("json_schema", {"schema": schema}, {})
    assert result.error and not result.passed


def test_schema_literal_ref_fields_do_not_trigger_remote_retrieval():
    literal = {"$ref": "https://example.invalid/ordinary-data"}
    assert check("json_schema", {"schema": {"const": literal}}, literal).passed


def test_response_comparison_distinguishes_unavailable_response_missing_path_and_null():
    config = {"response_id": "first", "path": "$.id", "other_path": "$.value"}
    missing_response = check("response_compare", config, {"id": None})
    assert missing_response.error
    missing_path = check("response_compare", config, {"id": None}, {"first": response({})})
    assert not missing_path.passed and missing_path.error is None
    assert check("response_compare", config, {"id": None}, {"first": response({"value": None})}).passed
    assert not check("response_compare", config, {"id": True}, {"first": response({"value": 1})}).passed


def test_response_comparison_cannot_silently_ignore_diff_options_for_order_relations():
    config = {"response_id": "first", "op": "gt", "ignore_paths": ["$.id"]}
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("response_compare", config))
    assert check("response_compare", {"response_id": "first", "op": "gt"}, 2, {"first": response(1)}).passed


def test_cross_target_baseline_is_marked_as_reference_only_and_target_is_checked():
    plugin = AssertionRegistry.get("response_compare")
    config = {"response_id": "read", "target_id": "base"}
    baseline = plugin.check(response({"v": 1}), config, SimpleNamespace(target_id="base", responses={}))
    assert baseline.passed and baseline.actual["reference_only"]
    matching = plugin.check(response({"v": 1}), config, SimpleNamespace(target_id="target", responses={("base", "read"): response({"v": 1})}))
    assert matching.passed and not matching.actual.get("reference_only")
    missing = plugin.check(response({"v": 1}), config, SimpleNamespace(target_id="target", responses={"read": response({"v": 1})}))
    assert missing.error


def test_dynamic_schema_values_do_not_hide_static_schema_errors():
    validate_assertion(AssertionRule("json_schema", {"schema": {"type": "number", "minimum": "{{minimum}}"}}))
    with pytest.raises(ValueError):
        validate_assertion(AssertionRule("json_schema", {"schema": {"type": "unknown_type", "minimum": "{{minimum}}"}}))


def test_dynamic_diff_option_containers_defer_values_but_validate_at_runtime():
    rule = AssertionRule("diff", {"expected": {}, "ignore_profile": "{{profile}}", "tolerances": "{{tolerances}}"})
    validate_assertion(rule)
    with pytest.raises(ValueError):
        validate_assertion(rule, runtime=True)


def test_array_ignore_paths_apply_when_one_side_is_missing():
    assert deep_diff([1, 2], [1], ignore_paths=["$[1]"])["equal"]


def test_schema_local_reference_respects_nested_resource_scope():
    schema = {
        "$defs": {"inner": {"$id": "inner", "$defs": {"local": {"type": "string"}}, "$ref": "#/$defs/local"}},
        "type": "object", "properties": {"value": {"$ref": "#/$defs/inner"}},
    }
    validate_assertion(AssertionRule("json_schema", {"schema": schema}))
    assert check("json_schema", {"schema": schema}, {"value": "ok"}).passed
    mismatch = check("json_schema", {"schema": schema}, {"value": 1})
    assert not mismatch.passed and mismatch.error is None
