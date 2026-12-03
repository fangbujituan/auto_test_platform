"""Script execution, isolation boundaries and shared assertion semantics."""
import json
from pathlib import Path
import sqlite3
import time

import pytest
from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.scripts import PythonScript, run_script, validate_script
from app.engine.api_engine.runtime import RunControl
from app.config.api_scripts import script_limits
from tests.api_engine.unit.test_core_execution import FakeTransport, request, execute


def script(code, **kwargs): return {'language': 'python', 'enabled': True, 'code': code, **kwargs}


def _run_script_signalling_wait(marker, *args):
    """Signal from the child only when the real script reaches ctx.wait."""
    original = PythonScript.wait
    def wait(runtime, milliseconds):
        Path(marker).write_text(str(time.monotonic()))
        return original(runtime, milliseconds)
    PythonScript.wait = wait
    try:
        return run_script(*args)
    finally:
        PythonScript.wait = original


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


@pytest.fixture
def script_database(tmp_path):
    path = tmp_path / 'script-data.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE orders (id INTEGER, name TEXT)')
        connection.executemany('INSERT INTO orders VALUES (?, ?)', [(1, 'first'), (2, 'second')])
    return path, {'orders': {'url': f'sqlite:///{path}', 'read_only': False}}


def test_script_database_query_prepares_request_and_commits_typed_variable(script_database):
    path, connections = script_database
    transport = FakeTransport()
    context = ExecutionContext(policy={'database_connections': connections}, initial_variables={'wanted': 2})
    result = ApiEngine(http_client=transport, default_reporters=[]).run({'requests': [
        request(pre_script=script('result = ctx.db.query("orders", "SELECT id, name FROM orders WHERE id = :id", {"id": ctx.variables.get("wanted")})\nctx.variables.set("order_id", result["rows"][0]["id"])\nctx.request.headers["X-Order-Name"] = result["rows"][0]["name"]'), body={'id': '{{order_id}}'}),
        request(body={'id': '{{order_id}}'}),
    ]}, context=context)
    assert result.gate == 'passed'
    assert transport.sent[0].headers['X-Order-Name'] == 'second'
    assert [item.body for item in transport.sent] == [{'id': 2}, {'id': 2}]
    assert str(path) not in json.dumps(result.to_dict())


def test_script_database_parameters_remain_data_and_default_params_work(script_database):
    _, connections = script_database
    output = run_script(script('result = ctx.db.query("orders", "SELECT id FROM orders WHERE name = :name", {"name": "first\' OR 1=1 --"})\nctx.assert_equal(result["rows"], [])\nctx.variables.set("result", ctx.db.query("orders", "SELECT 1 AS value"))'), {}, None, {}, script_limits(), connections)
    assert output['error'] is None
    assert output['assertions'][0]['passed']
    assert output['variables']['result'] == {'rows': [{'value': 1}], 'row_count': 1, 'affected_rows': 0}


@pytest.mark.parametrize('sql', [
    'INSERT INTO orders VALUES (3, :name)', 'UPDATE orders SET name = :name',
    'DELETE FROM orders', 'DROP TABLE orders', 'SELECT 1; DELETE FROM orders',
    'SELECT {{name}}', 'SELECT 1 -- comment',
])
def test_script_database_cannot_write_even_with_writable_connection(script_database, sql):
    path, connections = script_database
    output = run_script(script('ctx.db.query("orders", ctx.variables.get("sql"), {"name": "changed"})'), {}, None, {'sql': sql}, script_limits(), connections)
    assert output['error']
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT id, name FROM orders ORDER BY id').fetchall() == [(1, 'first'), (2, 'second')]


@pytest.mark.parametrize('connections', [None, {}, {'foreign': {'url': 'sqlite:///other-project.sqlite'}}, {'orders': {}}, {'orders': {'url': ''}}])
def test_script_database_rejects_unavailable_connections(connections):
    output = run_script(script('ctx.db.query("orders", "SELECT 1")'), {}, None, {}, script_limits(), connections)
    assert '当前项目没有可用的该数据库连接' in output['error']


def test_script_database_errors_hide_credentials_and_block_http():
    connections = {'orders': {'url': 'unknown://username:private-password@private-host/db'}}
    transport = FakeTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).run({'requests': [
        request(pre_script=script('ctx.db.query("orders", "SELECT 1")')),
    ]}, context=ExecutionContext(policy={'database_connections': connections}))
    assert result.steps[0].status == 'error'
    assert not transport.sent
    public = json.dumps(result.to_dict())
    assert 'Database operation failed' in public
    assert 'private-password' not in public and 'private-host' not in public


@pytest.mark.parametrize('params', ['[]', '"bad"', '{1: "bad"}'])
def test_script_database_requires_named_parameter_object(script_database, params):
    _, connections = script_database
    output = run_script(script(f'ctx.db.query("orders", "SELECT :id", {params})'), {}, None, {}, script_limits(), connections)
    assert 'SQL 参数必须是具名参数对象' in output['error']


@pytest.mark.parametrize('code', ['ctx.log(ctx.db)', 'ctx.log(ctx.database_connections)', 'ctx.log(ctx.db.query.__globals__)'])
def test_script_database_policy_is_not_visible_to_user_code(code):
    output = run_script(script(code), {}, None, {}, script_limits(), {'secret': {'url': 'private-secret-url'}})
    assert output['error']
    assert 'private-secret-url' not in str(output)


def test_script_wait_uses_milliseconds_and_continues(monkeypatch):
    sleeps = []
    monkeypatch.setattr('app.engine.api_engine.scripts.time.sleep', sleeps.append)
    output = run_script(script('ctx.wait(500)\nctx.wait(0)\nctx.wait(1.5)\nctx.variables.set("ready", True)'), {}, None, {}, script_limits())
    assert output['error'] is None
    assert sleeps == [0.5, 0, 0.0015]
    assert output['variables']['ready'] is True


@pytest.mark.parametrize('value', ['-1', 'True', '"500"', 'None', '[]', '1e309', '3000', '3001'])
def test_script_wait_rejects_invalid_or_over_budget_values(monkeypatch, value):
    sleeps = []
    monkeypatch.setattr('app.engine.api_engine.scripts.time.sleep', sleeps.append)
    output = run_script(script(f'ctx.wait({value})'), {}, None, {}, script_limits())
    assert output['error']
    assert not sleeps


def test_cumulative_script_waits_obey_script_timeout_and_never_send_http():
    transport = FakeTransport()
    started = time.monotonic()
    result = ApiEngine(http_client=transport, default_reporters=[]).run({'requests': [
        request(pre_script=script('ctx.wait(700)\nctx.wait(700)\nctx.wait(700)\nctx.wait(700)')),
    ]}, context=ExecutionContext(policy={'script_limits': {**script_limits(), 'timeout': 2}}))
    assert time.monotonic() - started < 3.5
    assert result.steps[0].status == 'error'
    assert 'deadline' in result.steps[0].error
    assert not transport.sent


def test_script_wait_cancellation_never_sends_request(tmp_path):
    transport = FakeTransport()
    marker = tmp_path / 'script-wait-started'
    class CancelDuringScriptWait(RunControl):
        def call(self, fn, *args, **kwargs):
            if fn is not run_script:
                return super().call(fn, *args, **kwargs)
            try:
                return super().call(_run_script_signalling_wait, str(marker), *args, **kwargs)
            finally:
                self.script_finished_at = time.monotonic()
    control = CancelDuringScriptWait(timeout=10, cancel_check=marker.exists)
    result = ApiEngine(http_client=transport, default_reporters=[]).run({'requests': [
        request(pre_script=script('ctx.wait(2000)')),
    ]}, control=control)
    assert marker.exists()
    assert control.script_finished_at - float(marker.read_text()) < 1.5
    assert result.lifecycle == 'cancelled'
    assert result.steps[0].status == 'cancelled'
    assert not transport.sent
