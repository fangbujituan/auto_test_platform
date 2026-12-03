"""Structured automation uses real runtime boundaries without business network IO."""
import json
import sqlite3

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.runtime import RunControl
from app.engine.api_engine.workflow import validate_sql
from tests.api_engine.unit.test_core_execution import FakeTransport, request


def node(identity, kind, config=None, children=None, otherwise=None):
    return {'id': identity, 'type': kind, 'name': identity, 'config': config or {},
            'children': children or [], 'else_children': otherwise or []}


def http(identity):
    return node(identity, 'request', {'request_id': identity})


def script(identity, code):
    return node(identity, 'script', {'script': {'language': 'python', 'code': code}})


def execute(workflow, requests=None, *, context=None, control=None, **kwargs):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    result = engine.run({'workflow': workflow, 'requests': requests or [], **kwargs}, context=context, control=control)
    return result, transport


def test_branch_uses_extracted_value_and_nonselected_request_does_not_reduce_completeness():
    result, transport = execute([
        http('login'), node('choice', 'if', {'left': '{{ok}}', 'operator': 'eq', 'right': True}, [http('yes')], [http('no')])
    ], [request(step_id='login', extracts=[{'name': 'ok', 'type': 'json_path', 'expression': '$.ok'}]),
        request(step_id='yes', url='https://example.test/yes'), request(step_id='no', url='https://example.test/no')])
    assert [item.url for item in transport.sent] == ['https://example.test/item', 'https://example.test/yes']
    assert result.gate == 'passed'
    assert result.stats['test_total'] == 2
    assert result.stats['completeness'] == 1
    assert result.steps[-1].status == 'skipped' and result.steps[-1].reason == 'condition_not_met'


def test_nested_loops_have_unique_instances_and_restore_loop_variables():
    result, transport = execute([
        script('prepare', 'ctx.variables.set("items", ["one", "two"])'),
        node('group', 'group', children=[node('loop', 'for', {'count': 2, 'index_variable': 'outer'}, [
            node('each', 'foreach', {'items': '{{items}}', 'item_variable': 'value', 'index_variable': 'index'}, [http('read')])])]),
        script('after', 'ctx.assert_equal(ctx.variables.get("index"), 99)')
    ], [request(step_id='read', body={'outer': '{{outer}}', 'value': '{{value}}'})], initial_variables={'index': 99})
    assert [item.body for item in transport.sent] == [
        {'outer': 0, 'value': 'one'}, {'outer': 0, 'value': 'two'},
        {'outer': 1, 'value': 'one'}, {'outer': 1, 'value': 'two'}]
    leaves = [step for step in result.steps if step.step_type == 'request']
    assert len({step.instance_id for step in leaves}) == 4
    assert {step.step_id for step in leaves} == {'read'}
    assert leaves[0].workflow_path == ['group', 'loop[0]', 'each[0]']
    assert len({attempt['attempt_id'] for step in leaves for attempt in step.attempts}) == 4
    assert result.gate == 'passed'


def test_scripts_share_outputs_and_provide_real_assertion_evidence():
    result, _ = execute([script('set', 'ctx.variables.set("n", 2)\nctx.log("configured")'),
                          script('check', 'ctx.assert_equal(ctx.variables.get("n"), 2, "count")')])
    assert result.gate == 'passed'
    assert result.stats['test_total'] == 1
    assert result.steps[1].assertions[0].name == 'count'
    assert result.steps[0].scripts[0]['logs'][0]['message'] == 'configured'


def test_control_only_runs_without_claiming_verified_pass():
    result, transport = execute([node('group', 'group', children=[node('wait', 'wait', {'seconds': 0})])])
    assert not transport.sent
    assert result.verdict == 'unverified' and result.gate == 'blocked'
    assert all(step.status == 'passed' for step in result.steps)


def test_empty_loop_is_not_incomplete_and_does_not_send_http():
    result, transport = execute([node('empty', 'foreach', {'items': []}, [http('never')]),
                                  script('check', 'assert True')], [request(step_id='never')])
    assert not transport.sent
    assert result.gate == 'passed'
    assert next(step for step in result.steps if step.step_id == 'never').reason == 'empty_loop'


def test_exists_handles_unset_variable_without_executing_unselected_branch():
    result, _ = execute([node('if', 'if', {'left': '{{missing}}', 'operator': 'exists'},
                           [script('not_run', 'assert False')], [script('run', 'assert True')])])
    assert result.gate == 'passed'
    assert next(step for step in result.steps if step.step_id == 'run').status == 'passed'


def test_script_failure_stops_subsequent_steps_and_invalidates_outputs():
    result, transport = execute([script('bad', 'ctx.variables.set("token", "bad")\nassert False'), http('later')],
                                  [request(step_id='later', body='{{token}}')], fail_strategy='fail_fast')
    assert not transport.sent
    assert result.steps[0].status == 'failed'
    assert result.steps[1].status == 'skipped'
    assert result.gate == 'blocked'


def test_failed_continue_request_does_not_override_its_failure_policy():
    result, transport = execute([http('bad'), http('later')],
        [request(step_id='bad', on_failure='continue', assertions=[{'type': 'status_code', 'config': {'expected': 500}}]),
         request(step_id='later')], fail_strategy='fail_fast')
    assert len(transport.sent) == 2
    assert result.verdict == 'failed'


def test_cancellation_during_wait_is_prompt_and_blocks_later_requests():
    now = [0.0]
    control = RunControl(timeout=10, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
                         cancel_check=lambda: now[0] >= .1)
    result, transport = execute([node('wait', 'wait', {'seconds': 5}), http('later')], [request(step_id='later')], control=control)
    assert now[0] < .3
    assert not transport.sent
    assert result.lifecycle == 'cancelled'
    assert result.steps[0].status == 'cancelled'


def test_dynamic_loop_cannot_exceed_global_instance_budget():
    result, _ = execute([script('count', 'ctx.variables.set("count", 10)'),
                           node('loop', 'for', {'count': '{{count}}'}, [node('wait', 'wait', {'seconds': 0})])],
                          limits={'max_instances': 4})
    assert len(result.steps) == 4
    assert 'instance limit' in result.error_message
    assert result.gate == 'blocked'


@pytest.mark.parametrize('workflow,requests', [
    ([node('a', 'shell')], []),
    ([node('a', 'group'), node('a', 'wait')], []),
    ([http('missing')], []),
    ([node('a', 'group')], [request(step_id='unused')]),
    ([node('loop', 'for', {'count': True})], []),
    ([node('loop', 'foreach', {'items': {}, 'item_variable': 'item'})], []),
    ([node('wait', 'wait', {'seconds': float('inf')})], []),
    ([script('script', 'import os')], []),
])
def test_invalid_workflows_are_rejected_before_any_transport(workflow, requests):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    assert engine.validate({'workflow': workflow, 'requests': requests})['valid'] is False
    assert not transport.sent


def test_nesting_limit_and_sql_restrictions():
    nested = node('leaf', 'wait')
    for index in range(17): nested = node(str(index), 'group', children=[nested])
    assert ApiEngine().validate({'workflow': [nested], 'requests': []})['valid'] is False
    for sql in ['DROP TABLE users', 'SELECT 1; DELETE FROM users', 'SELECT 1 INTO OUTFILE "/tmp/x"', 'SELECT {{raw}}', 'SELECT 1 -- comment']:
        with pytest.raises(ValueError): validate_sql(sql)
    assert validate_sql("SELECT ';' as value;") == 'SELECT'


def database_context(path, *, read_only=True):
    return ExecutionContext(policy={'database_connections': {'test': {'url': f'sqlite:///{path}', 'read_only': read_only}}})


def database_node(sql, **params):
    return node('db', 'database', {'connection_id': 'test', 'sql': sql, 'params': params, 'output_variable': 'db_result'})


def test_database_query_uses_parameters_and_exposes_rows_to_following_script(tmp_path):
    path = tmp_path / 'sample.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE sample (id INTEGER, name TEXT)')
        connection.execute('INSERT INTO sample VALUES (1, ?)', ('Alice',))
    result, _ = execute([database_node('SELECT name FROM sample WHERE id = :id', id='{{wanted}}'),
        script('check', 'ctx.assert_equal(ctx.variables.get("db_result")["rows"][0]["name"], "Alice")')],
        context=database_context(path), initial_variables={'wanted': 1})
    assert result.gate == 'passed'
    assert result.steps[0].output['row_count'] == 1
    assert str(path) not in json.dumps(result.to_dict())


def test_workflow_script_receives_project_database_policy(tmp_path):
    path = tmp_path / 'script-query.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE sample (id INTEGER)')
        connection.execute('INSERT INTO sample VALUES (7)')
    result, transport = execute([
        script('prepare', 'result = ctx.db.query("test", "SELECT id FROM sample")\nctx.variables.set("id", result["rows"][0]["id"])\nctx.wait(1)'),
        http('next'),
    ], [request(step_id='next', body={'id': '{{id}}'})], context=database_context(path))
    assert result.gate == 'passed'
    assert transport.sent[0].body == {'id': 7}
    assert str(path) not in json.dumps(result.to_dict())


def test_database_write_requires_explicit_connection_permission_and_commits_atomically(tmp_path):
    path = tmp_path / 'sample.sqlite'
    with sqlite3.connect(path) as connection: connection.execute('CREATE TABLE sample (id INTEGER UNIQUE)')
    workflow = [database_node('INSERT INTO sample (id) VALUES (:id)', id=1)]
    engine = ApiEngine(default_reporters=[])
    assert engine.validate({'workflow': workflow}, context=database_context(path))['valid'] is False
    result, _ = execute(workflow, context=database_context(path, read_only=False))
    assert result.steps[0].status == 'passed'
    again, _ = execute(workflow, context=database_context(path, read_only=False))
    assert again.steps[0].status == 'error'
    with sqlite3.connect(path) as connection: assert connection.execute('SELECT COUNT(*) FROM sample').fetchone()[0] == 1


def test_database_errors_do_not_disclose_connection_url_or_password():
    context = ExecutionContext(policy={'database_connections': {'test': {'url': 'bad://user:super-secret@example.invalid/db', 'read_only': True}}})
    result, _ = execute([database_node('SELECT 1')], context=context)
    public = json.dumps(result.to_dict())
    assert result.steps[0].status == 'error'
    assert 'super-secret' not in public and 'example.invalid' not in public


def test_skipped_dependency_does_not_reuse_success_from_an_earlier_loop_iteration():
    result, transport = execute([
        node('loop', 'for', {'count': 2, 'index_variable': 'i'}, [
            node('if', 'if', {'left': '{{i}}', 'operator': 'eq', 'right': 0}, [http('producer')]),
            http('dependent')])
    ], [request(step_id='producer'), request(step_id='dependent', depends_on=['producer'])])
    assert len(transport.sent) == 2
    dependent = [step for step in result.steps if step.step_id == 'dependent']
    assert [step.status for step in dependent] == ['passed', 'skipped']
    assert dependent[1].reason == 'dependency_failed'


def test_failed_database_iteration_invalidates_previous_output(tmp_path):
    path = tmp_path / 'sample.sqlite'
    with sqlite3.connect(path) as connection: connection.execute('CREATE TABLE sample (id INTEGER UNIQUE)')
    result, _ = execute([
        node('loop', 'for', {'count': 2}, [database_node('INSERT INTO sample (id) VALUES (:id)', id=1),
            script('check', 'ctx.assert_equal(ctx.variables.get("db_result") is None, ctx.variables.get("index") == 1)')])
    ], context=database_context(path, read_only=False))
    databases = [step for step in result.steps if step.step_type == 'database']
    checks = [step for step in result.steps if step.step_type == 'script']
    assert [step.status for step in databases] == ['passed', 'error']
    assert [step.status for step in checks] == ['passed', 'passed']


def test_deep_workflow_instance_and_attempt_keys_fit_durable_columns():
    from app.engine.api_engine.results import step_instance_id
    path = [('task-' + '1' * 20) + '[999]' for _ in range(16)]
    identity = step_instance_id('/'.join(path), 'r' * 200, 999, 't' * 200, path)
    alternate = step_instance_id('/'.join(path), 'r' * 200, 999, 't' * 200, [*path[:-1], 'different'])
    assert len(identity) < 240
    assert len(identity + '/1000') <= 250
    assert identity != alternate


def test_database_can_read_previous_output_before_overwriting_it(tmp_path):
    database = node('db', 'database', {'connection_id': 'test', 'sql': 'SELECT :n AS value',
        'params': {'n': '{{n}}'}, 'output_variable': 'n'})
    result, _ = execute([database, script('check', 'ctx.assert_equal(ctx.variables.get("n")["rows"][0]["value"], 1)')],
        context=database_context(tmp_path / 'sample.sqlite'), initial_variables={'n': 1})
    assert result.gate == 'passed'


def test_stopped_loop_records_unstarted_iterations_without_claiming_full_completeness():
    result, transport = execute([node('loop', 'for', {'count': 10}, [http('bad')])],
        [request(step_id='bad', assertions=[{'type': 'status_code', 'config': {'expected': 500}}])], fail_strategy='fail_fast')
    assert len(transport.sent) == 1
    remaining = [step for step in result.steps if step.reason == 'loop_aborted']
    assert len(remaining) == 1
    assert remaining[0].output == {'remaining_iterations': 9}
    assert result.stats['completeness'] is None
    assert 'incomplete_execution' in result.reasons
    assert result.gate == 'blocked'
