"""Preflight rules without executing a transport, extractor or assertion."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry, Resource
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012
from app.engine.api_engine.exceptions import AssertionTypeNotFoundError, ExtractorTypeNotFoundError
from app.engine.api_engine.variables.resolver import VARIABLE_PATTERN


# Match the core resolver grammar exactly; unsupported expressions must not
# bypass static value checks on the assumption that they will be rendered.
_VARIABLE = VARIABLE_PATTERN


def has_template(value: Any) -> bool:
    if isinstance(value, str):
        return _VARIABLE.search(value) is not None
    if isinstance(value, dict):
        return any(has_template(k) or has_template(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(has_template(v) for v in value)
    return False


def _validate_parameters(config: Any, schema: dict[str, Any], *, runtime: bool) -> None:
    if not isinstance(config, dict):
        raise ValueError("config 必须是对象")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError(f"插件 parameter_schema 非法: {exc.message}") from exc
    for error in json_schema_validator(schema).iter_errors(config):
        # A value not known until execution may defer its value checks, but
        # required keys and unsupported fields must never evade preflight.
        if (not runtime and error.path and has_template(error.instance)
                and error.validator not in ("required", "additionalProperties")):
            continue
        path = "config" + "".join(f"[{part}]" for part in error.absolute_path)
        raise ValueError(f"{path}: {error.message}")


def _validate_version(rule: Any, plugin: Any) -> None:
    requested = getattr(rule, "version", None)
    if requested is None:
        return
    if not isinstance(requested, str) or not requested:
        raise ValueError("plugin version 必须为非空字符串，或省略以绑定已安装版本")
    if requested != plugin.version:
        raise ValueError(f"插件版本不兼容: {rule.type} 要求 {requested}，已安装 {plugin.version}")


def validate_assertion(rule: Any, *, runtime: bool = False, registry: Mapping | None = None) -> None:
    from app.engine.api_engine.assertions import AssertionRegistry

    type_name = getattr(rule, "type", None)
    if not isinstance(type_name, str) or not type_name:
        raise ValueError("assertion.type 必须是非空字符串")
    try:
        plugin = registry[type_name] if registry is not None else AssertionRegistry.get(type_name)
    except (KeyError, AssertionTypeNotFoundError) as exc:
        # Registry has a legacy typed exception; public preflight promises ValueError.
        raise ValueError(f"未注册的断言类型: {type_name}") from exc
    _validate_version(rule, plugin)
    config = getattr(rule, "config", None)
    _validate_parameters(config, plugin.parameter_schema, runtime=runtime)
    plugin.validate_config(config, runtime=runtime)


def validate_extractor(rule: Any, *, runtime: bool = False, registry: Mapping | None = None) -> None:
    from app.engine.api_engine.extractors import ExtractorRegistry

    if not isinstance(getattr(rule, "name", None), str) or not rule.name.strip():
        raise ValueError("extract.name 必须是非空字符串")
    for key in ("required", "has_default"):
        if hasattr(rule, key) and not isinstance(getattr(rule, key), bool):
            raise ValueError(f"extract.{key} 必须为 bool")
    type_name = getattr(rule, "type", None)
    if not isinstance(type_name, str) or not type_name:
        raise ValueError("extract.type 必须是非空字符串")
    try:
        plugin = registry[type_name] if registry is not None else ExtractorRegistry.get(type_name)
    except (KeyError, ExtractorTypeNotFoundError) as exc:
        raise ValueError(f"未注册的抽取器类型: {type_name}") from exc
    _validate_version(rule, plugin)
    config = {"expression": getattr(rule, "expression", None)}
    _validate_parameters(config, plugin.parameter_schema, runtime=runtime)
    plugin.validate_config(config, runtime=runtime)


def _schema_nodes(schema: Any):
    """Walk schema-valued keywords, leaving literal const/default/examples alone."""
    if not isinstance(schema, dict):
        return
    yield schema
    for key in ("$defs", "definitions", "properties", "patternProperties", "dependentSchemas"):
        for value in schema.get(key, {}).values():
            yield from _schema_nodes(value)
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        for value in schema.get(key, []):
            yield from _schema_nodes(value)
    for key in ("not", "if", "then", "else", "items", "contains", "propertyNames",
                "additionalProperties", "unevaluatedProperties", "unevaluatedItems",
                "contentSchema"):
        if key in schema:
            yield from _schema_nodes(schema[key])


def validate_json_schema(schema: Any, *, runtime: bool = False) -> None:
    """Check known schema structure even when some leaf values are deferred."""
    if runtime or not has_template(schema):
        json_schema_validator(schema)
        return
    deferred = object()

    def static_part(value):
        if isinstance(value, str) and has_template(value):
            return deferred
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                resolved = static_part(child)
                if resolved is not deferred:
                    result[key] = resolved
            return result
        if isinstance(value, list):
            result = [static_part(child) for child in value]
            result = [child for child in result if child is not deferred]
            return deferred if value and not result else result
        return value

    known = static_part(schema)
    if known is not deferred:
        json_schema_validator(known)


def json_schema_validator(schema: Any) -> Draft202012Validator:
    """Fixed Draft 2020-12, resolvable document-local references, no retrieval."""
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError(f"schema 非法: {exc.message}") from exc
    for node in _schema_nodes(schema):
        if "$schema" in node and node["$schema"].rstrip("#") != "https://json-schema.org/draft/2020-12/schema":
            raise ValueError("只支持 JSON Schema Draft 2020-12")
    def deny_retrieval(uri: str):
        raise ValueError("schema 外部资源加载被禁止")

    root_uri = "https://atp.invalid/schema/root"
    resource = Resource.from_contents(schema, default_specification=DRAFT202012)
    registry = Registry(retrieve=deny_retrieval).with_resource(root_uri, resource).crawl()

    def check_references(current, resolver):
        node = current.contents
        if isinstance(node, dict):
            if "$schema" in node and node["$schema"].rstrip("#") != "https://json-schema.org/draft/2020-12/schema":
                raise ValueError("只支持 JSON Schema Draft 2020-12")
            for key in ("$ref", "$dynamicRef"):
                if key not in node:
                    continue
                ref = node[key]
                if not ref.startswith("#"):
                    raise ValueError("schema 只允许文档内 # 引用，不允许远程/文件引用")
                try:
                    value = resolver.lookup(ref).contents
                except (Unresolvable, ValueError) as exc:
                    raise ValueError(f"schema 引用不存在: {ref}") from exc
                if not isinstance(value, (dict, bool)):
                    raise ValueError(f"schema 引用不是 schema: {ref}")
        for child in current.subresources():
            check_references(child, resolver.in_subresource(child))

    check_references(resource, registry.resolver(root_uri).in_subresource(resource))
    return Draft202012Validator(schema, registry=registry)
