"""Script execution, isolation boundaries and shared assertion semantics."""
import pytest
from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.scripts import run_script, validate_script
from app.config.api_scripts import script_limits
from tests.api_engine.unit.test_core_execution import FakeTransport, request, execute


def script(code, **kwargs): return {'language': 'python', 'enabled': True, 'code': code, **kwargs}


def test_prepares_request_and_commits_post_variable_for_next_step():
    result, transport = execute([
        request(pre_script=script('ctx.variables.set("count", 2)\nctx.request.headers["X-Count"] = str(ctx.variables.get("count"))'),
                body={'count': '{{count}}'}, post_script=script('body = ctx.response.json()\nctx.variables.set("ok", body["ok"])\nctx.assert_equal(body["ok"], True, "业务成功")\nctx.log("done")')),
        request(body='{{ok}}')])
    assert result.gate == 'passed'
    assert transport.sent[0].headers['X-Count'] == '2'
    assert transport.sent[0].body == {'count': 2}
    assert transport.sent[1].body is True
    assert result.steps[0].scripts[1]['logs'][0]['message'] == 'done'
    assert result.steps[0].assertions[0].name == '业务成功'


def test_pre_error_does_not_send_and_post_is_skipped():
    result, transport = execute([request(pre_script=script('x = 1 / 0'), post_script=script('ctx.log("no")'))])
    assert transport.sent == []
    assert result.steps[0].status == 'error'
    assert '第 1 行' in result.steps[0].error
    assert result.steps[0].scripts[-1]['status'] == 'skipped'


def test_post_error_preserves_response_and_runs_independent_assertions():
    result, transport = execute([request(post_script=script('ctx.log("before")\nx = 1 / 0'))])
    step = result.steps[0]
    assert len(transport.sent) == 1
    assert step.response.status_code == 200
    assert step.status == 'error'
    assert step.assertions[-1].passed
    assert step.scripts[0]['logs'][0]['message'] == 'before'


def test_failure_invalidates_script_variable():
    result, transport = execute([request(post_script=script('ctx.variables.set("ok", True)\nassert False, "fail"')),
                                 request(body='{{ok}}')])
    assert result.steps[0].status == 'failed'
    assert len(transport.sent) == 1
    assert result.steps[1].status == 'error'


def test_disabled_assertion_is_not_executed_and_no_checks_is_unverified():
    result, _ = execute([request(assertions=[{'type': 'status_code', 'config': {'expected': 500}, 'enabled': False}],
                                post_script=script('ctx.log("ok")'))], mode='debug')
    assert result.steps[0].status == 'unverified'
    assert result.steps[0].assertions == []


def test_post_only_python_assert_can_verify():
    result, _ = execute([request(assertions=[], post_script=script('assert ctx.response.status_code == 200, "状态码"'))])
    assert result.gate == 'passed'


@pytest.mark.parametrize('code', ['import os', 'x = ctx.__class__', 'while True:\n    pass', 'def f():\n    pass'])
def test_unsupported_syntax_rejected_before_transport(code):
    transport = FakeTransport()
    with pytest.raises(Exception): execute([request(pre_script=script(code))], transport)
    assert transport.sent == []


@pytest.mark.parametrize('code', ['open("/etc/passwd")', 'getattr(ctx, "request")', 'eval("1+1")'])
def test_host_functions_not_exposed(code):
    output = run_script(script(code), {}, None, {}, script_limits())
    assert output['error']


def test_loop_budget_is_enforced():
    limits = {**script_limits(), 'max_steps': 20}
    output = run_script(script('for i in range(10):\n    ctx.log(i)'), {}, None, {}, limits)
    assert '步数' in output['error']


def test_script_logs_mask_credentials():
    result, _ = execute([request(headers={'Authorization': 'Bearer test-secret-value'},
        pre_script=script('ctx.log(ctx.request.headers["Authorization"])'))])
    assert 'test-secret-value' not in str(result.to_dict())


def test_disabled_script_preserves_source_without_execution():
    result, _ = execute([request(pre_script=script('import os', enabled=False))])
    assert result.gate == 'passed'
    assert result.steps[0].scripts == []


def test_repeated_large_values_are_bounded_before_json_serialization():
    output = run_script(script('x = "a" * 10000\ny = [x] * 10000'), {}, None, {}, script_limits())
    assert '大小上限' in output['error']


def test_nested_request_subscripts_and_typed_json_values():
    output = run_script(script('ctx.request["headers"]["X-Test"] = "ok"\nctx.request.body["enabled"] = False'),
                        {'headers': {}, 'params': {}, 'body': {}}, None, {}, script_limits())
    assert output['error'] is None
    assert output['request']['headers']['X-Test'] == 'ok'
    assert output['request']['body']['enabled'] is False


def test_response_cannot_be_modified():
    output = run_script(script('ctx.response.headers["X-Test"] = "bad"'), {}, {'headers': {}}, {}, script_limits())
    assert output['error']


def test_script_exceeding_local_deadline_is_killed_without_sending():
    ctx = ExecutionContext(policy={'script_limits': {**script_limits(), 'timeout': 0.001}})
    transport = FakeTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).run(
        {'requests': [request(pre_script=script('for i in range(10000):\n    x = i + 1'))]}, context=ctx)
    assert result.steps[0].status == 'error'
    assert not transport.sent


def test_script_generated_target_still_obeys_origin_policy():
    transport = FakeTransport()
    ctx = ExecutionContext(policy={'allowed_origins': ['https://example.test']})
    result = ApiEngine(http_client=transport, default_reporters=[]).run({'requests': [request(
        url='{{target}}/item', pre_script=script('ctx.variables.set("target", "https://outside.test")'))]}, context=ctx)
    assert result.steps[0].status == 'error'
    assert not transport.sent


def test_logging_without_checks_never_passes_verify():
    result, _ = execute([request(assertions=[], post_script=script('ctx.log("done")'))])
    assert result.steps[0].status == 'unverified'
    assert result.gate != 'passed'


def test_pre_assertion_failure_is_not_a_successful_http_execution():
    from app.routes.api import _step_to_legacy_response
    result, transport = execute([request(pre_script=script('assert False, "前置条件"'))])
    value = _step_to_legacy_response(result.steps[0])
    assert value['success'] is False
    assert value['verdict'] == 'failed'
    assert value['response'] is None
    assert not value['assertions'][0]['passed']
    assert not transport.sent


def test_pre_script_does_not_drop_an_implicit_request_body():
    result, transport = execute([request(body={'quantity': 2}, body_provided=None,
                                        pre_script=script('ctx.log("ready")'))])
    assert result.gate == 'passed'
    assert transport.sent[0].body == {'quantity': 2}
    assert transport.sent[0].body_provided is None
