"""End-to-end request rendering uses one context after the pre-script."""
import json

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.contracts import request_from_dict
from app.engine.api_engine.exceptions import InvalidRequestSpecError
from app.models.base import db
from app.models.env_variable import Environment, EnvironmentVariable, GlobalVariable, PrefixUrl
from app.services import api_engine_host as host
from app.services.request_factory import RequestFactory
from app.tests.test_api_cases import app as platform_app
from tests.api_engine.unit.test_core_execution import FakeTransport, request
from tests.api_engine.unit.test_python_scripts import script


def run_requests(requests, *, context=None, **options):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    result = engine.run({'requests': requests, **options}, context=context)
    return result, transport


def wire_request(spec):
    factory = RequestFactory()
    try:
        return factory.prepare(spec.method, spec.url, headers=spec.headers,
                               params=spec.params, body=spec.body, body_type=spec.body_type,
                               body_provided=spec.body_provided)
    finally:
        factory.close()


def test_prescript_overrides_environment_initial_and_row_values_in_current_request():
    context = ExecutionContext(project_variables={'order_id': 'environment', 'environment': 'test'})
    result, transport = run_requests([request(
        url='https://example.test/orders/{{ order_id }}',
        headers={'X-Order': '{{order_id}}', 'X-Environment': '{{environment}}'},
        params={'id': '{{ order_id }}'},
        body={'order': {'id': '{{order_id}}', 'active': '{{active}}'}, 'tags': ['{{order_id}}']},
        pre_script=script('ctx.variables.set("order_id", 42)\nctx.variables.set("active", True)')),
        request(headers={'X-Order': '{{order_id}}'})], context=context,
        initial_variables={'order_id': 'initial'}, data_rows=[{'id': 'row', 'values': {'order_id': 'row'}}])
    assert result.gate == 'passed'
    first, second = transport.sent
    assert first.url == 'https://example.test/orders/42'
    assert first.headers == {'X-Order': '42', 'X-Environment': 'test'}
    assert first.params == {'id': 42}
    assert first.body == {'order': {'id': 42, 'active': True}, 'tags': [42]}
    assert second.headers == {'X-Order': '42'}


def test_initial_and_row_values_override_environment_without_script():
    result, transport = run_requests([request(body={'value': '{{value}}', 'initial': '{{initial}}'})],
        context=ExecutionContext(project_variables={'value': 'environment', 'initial': 'environment'}),
        initial_variables={'value': 'initial', 'initial': 'initial'},
        data_rows=[{'id': 'a', 'values': {'value': 0}}, {'id': 'b', 'values': {'value': False}}])
    assert result.gate == 'passed'
    assert [sent.body for sent in transport.sent] == [
        {'value': 0, 'initial': 'initial'}, {'value': False, 'initial': 'initial'}]


def test_headers_are_wire_text_and_json_values_keep_their_original_types():
    values = {'integer': 12, 'false': False, 'null': None, 'object': {'a': 1}, 'list': [1, True], 'string': '001'}
    references = {name: '{{' + name + '}}' for name in values}
    result, transport = run_requests([request(headers=references, body=references)],
                                     initial_variables=values)
    assert result.gate == 'passed'
    spec = transport.sent[0]
    expected_headers = {name: value if isinstance(value, str) else json.dumps(value)
                        for name, value in values.items()}
    assert spec.headers == expected_headers
    assert spec.body == values
    prepared = wire_request(spec)
    assert all(prepared.headers[name] == value for name, value in expected_headers.items())
    assert json.loads(prepared.body_bytes) == values


@pytest.mark.parametrize('body_type,body,expected', [
    ('form', {'ids': '{{ids}}', 'name': '{{name}}'}, b'ids=1&ids=2&name=A+B'),
    ('raw', 'name={{name}}; active={{active}}', b'name=A B; active=false'),
    ('json', '{{nothing}}', b'null'),
])
def test_body_rendering_preserves_form_raw_and_explicit_json_null(body_type, body, expected):
    result, transport = run_requests([request(body_type=body_type, body=body)],
        initial_variables={'ids': [1, 2], 'name': 'A B', 'active': False, 'nothing': None})
    assert result.gate == 'passed'
    assert wire_request(transport.sent[0]).body_bytes == expected


def test_global_headers_render_after_script_and_script_can_remove_them():
    context = ExecutionContext(global_headers={'X-Count': '{{count}}', 'X-Remove': 'global'},
                               project_variables={'count': 1})
    result, transport = run_requests([
        request(pre_script=script('ctx.variables.set("count", 2)')),
        request(pre_script=script('ctx.request["headers"] = {"X-Keep": "only"}'))], context=context)
    assert result.gate == 'passed'
    assert transport.sent[0].headers == {'X-Count': '2', 'X-Remove': 'global'}
    assert transport.sent[1].headers == {'X-Keep': 'only'}


@pytest.mark.parametrize('base_fields,prefixes,expected', [
    ({'base_url': '{{host}}/explicit'}, {'default': 'https://unused.test'}, '/explicit/items/9'),
    ({'prefix_url_id': 7}, {'7': '{{host}}/selected', 'default': 'https://unused.test'}, '/selected/items/9'),
    ({'module': 'orders', 'service': 'api'}, {'orders:api': '{{host}}/matched'}, '/matched/items/9'),
    ({}, {'default': '{{host}}/fallback'}, '/fallback/items/9'),
])
def test_prescript_values_render_explicit_base_and_selected_context_prefix(base_fields, prefixes, expected):
    context = ExecutionContext(prefix_urls=prefixes, project_variables={'host': 'https://old.test'},
                               policy={'allowed_origins': ['https://example.test']})
    result, transport = run_requests([request(url='/items/{{item}}', **base_fields,
        pre_script=script('ctx.variables.set("host", "https://example.test")\nctx.variables.set("item", 9)'))],
        context=context)
    assert result.gate == 'passed'
    assert transport.sent[0].url == 'https://example.test' + expected


def test_context_prefix_uses_each_data_rows_values():
    context = ExecutionContext(prefix_urls={'default': 'https://{{host}}/v1'},
        project_variables={'host': 'environment.test'},
        policy={'allowed_origins': ['https://a.test', 'https://b.test']})
    result, transport = run_requests([request(url='/items')], context=context,
        data_rows=[{'id': 'a', 'values': {'host': 'a.test'}}, {'id': 'b', 'values': {'host': 'b.test'}}])
    assert result.gate == 'passed'
    assert [sent.url for sent in transport.sent] == ['https://a.test/v1/items', 'https://b.test/v1/items']


def test_explicit_base_is_not_rendered_twice():
    context = ExecutionContext(initial_variables={'base': 'https://example.test/{{nested}}', 'nested': 'expanded'})
    rendered = context.render_request(request_from_dict(request(url='/items', base_url='{{base}}')))
    assert context.resolve_full_url(rendered) == 'https://example.test/{{nested}}/items'


@pytest.mark.parametrize('changes,context_options', [
    ({'url': 'https://example.test/{{missing}}'}, {}),
    ({'headers': {'X-Missing': '{{missing}}'}}, {}),
    ({'params': {'id': '{{missing}}'}}, {}),
    ({'body': {'id': '{{missing}}'}}, {}),
    ({'url': '/items', 'base_url': '{{missing}}'}, {}),
    ({'url': '/items'}, {'prefix_urls': {'default': '{{missing}}'}}),
    ({'extracts': [{'name': 'fallback', 'type': 'json_path', 'expression': '$.absent',
                   'required': False, 'default': '{{missing}}'}]}, {}),
    ({'retry': {'idempotency_key': '{{missing}}'}}, {}),
])
def test_missing_request_variables_prevent_all_http(changes, context_options):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    with pytest.raises(InvalidRequestSpecError, match='Missing variables: missing'):
        engine.run({'requests': [request(), request(**changes)]}, context=ExecutionContext(**context_options))
    assert transport.sent == []


@pytest.mark.parametrize('use_prefix', [False, True])
def test_declared_but_unset_script_value_prevents_current_request(use_prefix):
    context = ExecutionContext(prefix_urls={'default': '{{target}}'} if use_prefix else {})
    result, transport = run_requests([request(url='/items' if use_prefix else '{{target}}/items',
        pre_script=script('if False:\n    ctx.variables.set("target", "https://example.test")'))], context=context)
    assert result.steps[0].status == 'error'
    assert 'Missing variables: target' in result.steps[0].error
    assert transport.sent == []


def test_dynamic_prefix_still_enforces_origin_policy():
    context = ExecutionContext(prefix_urls={'default': '{{host}}'},
                               policy={'allowed_origins': ['https://example.test']})
    result, transport = run_requests([request(url='/items',
        pre_script=script('ctx.variables.set("host", "https://outside.test")'))], context=context)
    assert result.steps[0].status == 'error'
    assert transport.sent == []


def test_extractor_default_and_retry_key_use_current_prescript_values():
    result, transport = run_requests([
        request(pre_script=script('ctx.variables.set("fallback", {"ids": [0, False]})\nctx.variables.set("request_id", 42)'),
            extracts=[{'name': 'selected', 'type': 'json_path', 'expression': '$.absent',
                       'required': False, 'default': '{{fallback}}'}],
            retry={'idempotency_key': '{{request_id}}'}),
        request(body='{{selected}}')])
    assert result.gate == 'passed'
    assert transport.sent[0].headers['Idempotency-Key'] == '42'
    assert transport.sent[0].extracts[0].default == {'ids': [0, False]}
    assert transport.sent[1].body == {'ids': [0, False]}


@pytest.mark.parametrize('rows,fields,expected', [
    ([('默认模块', '默认服务', 'https://named.test')], {}, 'https://named.test'),
    ([('默认模块', '默认服务', 'https://named.test'), ('', '', 'https://blank.test')], {}, 'https://blank.test'),
    ([('默认模块', '默认服务', 'https://named.test'), ('orders', 'api', 'https://exact.test')],
     {'module': 'orders', 'service': 'api'}, 'https://exact.test'),
])
def test_platform_prefix_defaults_preserve_legacy_compatibility(platform_app, rows, fields, expected):
    with platform_app.app_context():
        env = Environment(project_id=1, name='Test')
        db.session.add(env)
        db.session.flush()
        db.session.add_all([PrefixUrl(environment_id=env.id, module=module, service=service, url=url)
                            for module, service, url in rows])
        db.session.commit()
        envelope = host.prepare({'requests': [request(url='/items', **fields)]}, 1, env.id)
        assert envelope['payload']['requests'][0]['base_url'] == expected


def test_platform_environment_values_override_globals_and_prescript_can_override_both(platform_app):
    with platform_app.app_context():
        env = Environment(project_id=1, name='Test')
        db.session.add(env)
        db.session.flush()
        db.session.add_all([GlobalVariable(project_id=1, name='order_id', value='global'),
                           GlobalVariable(project_id=1, name='shared', value='kept'),
                           EnvironmentVariable(project_id=1, environment_id=env.id, name='order_id', value='environment')])
        db.session.commit()
        payload = {'requests': [request(body={'id': '{{order_id}}', 'shared': '{{shared}}'}),
            request(body={'id': '{{order_id}}'}, pre_script=script('ctx.variables.set("order_id", 42)'))]}
        envelope = host.prepare(payload, 1, env.id)
        assert envelope['project_variables'] == {'order_id': 'environment', 'shared': 'kept'}
        transport = FakeTransport()
        result = ApiEngine(http_client=transport, default_reporters=[]).run(
            envelope['payload'], context=host.context_for(envelope))
        assert result.gate == 'passed'
        assert transport.sent[0].body == {'id': 'environment', 'shared': 'kept'}
        assert transport.sent[1].body == {'id': 42}
