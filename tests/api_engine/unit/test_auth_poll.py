from __future__ import annotations

from types import SimpleNamespace
import pytest

from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.extensions.auth import prepare_auth, refresh_auth, validate_auth
from app.engine.api_engine.extensions.poll import MySQLReadOnlyObserver, run_poll, validate_poll
from app.engine.api_engine.runtime import RunControl, RunCancelled
from app.engine.api_engine.security import Redactor
from app.engine.api_engine.specs import RequestSpec


class FakeClock:
    now = 0.0
    def clock(self): return self.now
    def sleep(self, seconds): self.now += seconds


class InlineControl(RunControl):
    """Pure deterministic test double; killable boundaries have separate real tests."""
    def call(self, fn, *args, timeout=None, cleanup=False, **kwargs):
        self.check(cleanup=cleanup)
        return fn(*args, **kwargs)


class Provider:
    def __init__(self): self.refreshes = 0
    def authenticate(self, config, credential): return {'X-Session': credential}
    def refresh(self, config, credential):
        self.refreshes += 1
        return 'new-private-session'


class SequenceObserver:
    def __init__(self, values): self.values, self.calls = values, 0
    def observe(self, ctx):
        value = self.values[min(self.calls, len(self.values) - 1)]
        self.calls += 1
        if isinstance(value, Exception): raise value
        return value


def context(observer=None):
    clock = FakeClock()
    ctx = ExecutionContext(policy={'credentials': {'service': 'old-private-session'}, 'credential_refs': ['service']})
    ctx.control = InlineControl(timeout=100, clock=clock.clock, sleep=clock.sleep)
    ctx.redactor = Redactor()
    if observer: ctx.observers['db'] = observer
    return ctx, clock


def test_bearer_and_header_credentials_register_secrets_without_mutating_policy():
    ctx, _ = context()
    assert prepare_auth({'type': 'bearer', 'credential_ref': 'service'}, ctx) == {'Authorization': 'Bearer old-private-session'}
    assert prepare_auth({'type': 'header', 'name': 'X-Key', 'credential_ref': 'service'}, ctx) == {'X-Key': 'old-private-session'}
    assert 'old-private-session' not in str(ctx.redactor.sanitize({'body': 'echo old-private-session'}))
    assert ctx.policy['credentials']['service'] == 'old-private-session'


def test_refresh_is_explicit_bounded_and_403_is_not_a_refresh_trigger():
    ctx, _ = context()
    provider = Provider()
    ctx.providers['sso'] = provider
    config = {'provider': 'sso', 'credential_ref': 'service', 'refresh': True, 'max_refreshes': 1}
    assert not refresh_auth({**config, 'refresh': False}, ctx, 401)
    assert not refresh_auth(config, ctx, 403)
    assert provider.refreshes == 0
    assert refresh_auth(config, ctx, 401)
    assert provider.refreshes == 1
    assert prepare_auth(config, ctx) == {'X-Session': 'new-private-session'}
    assert not refresh_auth(config, ctx, 401)
    assert ctx.policy['credentials']['service'] == 'old-private-session'
    assert 'new-private-session' not in str(ctx.redactor.sanitize({'echo': 'new-private-session'}))


def test_auth_provider_runs_through_spawn_boundary_and_returns_material():
    ctx, _ = context()
    ctx.control = RunControl(timeout=10)
    ctx.providers['custom'] = Provider()
    headers = prepare_auth({'provider': 'custom', 'credential_ref': 'service'}, ctx)
    assert headers == {'X-Session': 'old-private-session'}


@pytest.mark.parametrize('config', [
    {'type': 'bearer', 'credential_ref': 'missing'},
    {'type': 'unknown', 'credential_ref': 'service'},
    {'type': 'bearer', 'credential_ref': 'service', 'refresh': True},
    {'type': 'header', 'credential_ref': 'service', 'name': 'X-Key\r\nBad'},
    {'type': 'bearer', 'credential_ref': 'service', 'max_refreshes': 1000},
])
def test_invalid_auth_is_preflight_error(config):
    ctx, _ = context()
    with pytest.raises((ValueError, PermissionError)): validate_auth(config, ctx)


def check(path, value):
    return {'type': 'json_path', 'config': {'path': path, 'value': value}}


def test_poll_requires_all_predicates_on_same_observation():
    observer = SequenceObserver([{'ready': True, 'status': 'waiting'},
                                 {'ready': False, 'status': 'done'}, {'ready': True, 'status': 'done'}])
    ctx, clock = context(observer)
    result = run_poll({'observer': 'db', 'conditions': [check('$.ready', True), check('$.status', 'done')],
                       'initial_delay': 2, 'interval': 1, 'timeout': 10}, ctx)
    assert result.success and observer.calls == 3 and clock.now == 4
    assert [observation['matched'] for observation in result.observations] == [False, False, True]
    assert len(result.to_dict()['observations']) == 3


def test_absence_requires_persistent_window_and_resets_when_observed():
    observer = SequenceObserver([{'row_count': 0}, {'row_count': 1}, {'row_count': 0}])
    ctx, clock = context(observer)
    result = run_poll({'observer': 'db', 'conditions': [check('$.row_count', 0)],
                       'absence_window': 2, 'interval': 1, 'timeout': 8}, ctx)
    assert result.success and observer.calls == 5 and clock.now == 4


def test_poll_timeout_and_observer_error_are_not_confused_with_absence():
    observer = SequenceObserver([{'row_count': 1}])
    ctx, _ = context(observer)
    config = {'observer': 'db', 'conditions': [check('$.row_count', 0)], 'timeout': 3}
    result = run_poll(config, ctx)
    assert not result.success and result.status == 'failed' and result.reason == 'poll_timeout'
    ctx.observers['db'] = SequenceObserver([ConnectionError('database unavailable')])
    result = run_poll(config, ctx)
    assert result.status == 'error' and result.reason == 'observer_error'


def test_poll_unknown_condition_is_rejected_before_observation():
    observer = SequenceObserver([{}])
    ctx, _ = context(observer)
    with pytest.raises(ValueError):
        run_poll({'observer': 'db', 'conditions': [check('$.count', 1), {'type': 'not_registered'}]}, ctx)
    assert observer.calls == 0


def test_poll_write_replay_is_rejected_and_wait_cancellation_propagates():
    ctx, _ = context()
    with pytest.raises(ValueError, match='read method'):
        validate_poll({'conditions': [check('$.ok', True)]}, ctx, request=RequestSpec('write', 'POST', 'https://example.test'))
    ctx.observers['db'] = SequenceObserver([{'ok': False}])
    ctx.control.cancel_check = lambda: ctx.control.clock() >= .5
    with pytest.raises(RunCancelled):
        run_poll({'observer': 'db', 'conditions': [check('$.ok', True)], 'initial_delay': 2}, ctx)
    assert ctx.observers['db'].calls == 0


class FakeCursor:
    def __init__(self, connection): self.connection = connection
    def execute(self, sql, params=None): self.connection.executed.append((sql, params))
    def fetchmany(self, limit): return self.connection.rows[:limit]
    def close(self): self.connection.cursor_closed = True


class FakeConnection:
    def __init__(self, rows):
        self.rows, self.executed = rows, []
        self.closed = self.rolled_back = self.cursor_closed = False
    def cursor(self): return FakeCursor(self)
    def rollback(self): self.rolled_back = True
    def close(self): self.closed = True


def mysql_observer(connection, **kwargs):
    return MySQLReadOnlyObserver(lambda: connection,
        templates={'lookup': {'table': 'jobs', 'columns': ['id', 'state'], 'where': ['id']}},
        query='lookup', parameters={'id': {'variable': 'job_id'}},
        allowed_tables=['jobs'], allowed_columns={'jobs': ['id', 'state']}, **kwargs)


def test_mysql_observer_uses_server_readonly_and_parameters_and_closes():
    connection = FakeConnection([(3, 'ready')])
    observer = mysql_observer(connection)
    injection = "x' OR 1=1; DROP TABLE jobs; --"
    result = observer.observe(SimpleNamespace(variables={'job_id': injection}))
    assert result == {'rows': [{'id': 3, 'state': 'ready'}], 'row_count': 1}
    assert connection.executed[0] == ('START TRANSACTION READ ONLY', None)
    sql, params = connection.executed[1]
    assert injection not in sql and '%s' in sql and params == (injection,)
    assert connection.closed and connection.rolled_back and connection.cursor_closed


def test_mysql_observer_rejects_partial_rows_and_unallowlisted_identifiers():
    connection = FakeConnection([(1, 'ready'), (2, 'ready')])
    with pytest.raises(ValueError, match='row limit'):
        mysql_observer(connection, max_rows=1).observe(SimpleNamespace(variables={'job_id': 1}))
    assert connection.closed
    with pytest.raises(ValueError, match='allowlisted'):
        MySQLReadOnlyObserver(lambda: connection,
            templates={'bad': {'table': 'secrets', 'columns': ['value']}}, query='bad',
            allowed_tables=['jobs'], allowed_columns={'jobs': ['id']})


class BrokenAuthProvider:
    def authenticate(self, config, credential):
        raise ValueError('Failed with private credential: ' + credential)


def test_auth_auxiliary_events_are_incremental_and_never_include_credentials():
    ctx, _ = context()
    events = []
    ctx.emit = events.append
    ctx.providers['sso'] = Provider()
    config = {'provider': 'sso', 'credential_ref': 'service', 'refresh': True}
    prepare_auth(config, ctx)
    refresh_auth(config, ctx, 401)
    assert [event['type'] for event in events] == ['auth_started', 'auth_finished', 'auth_started', 'auth_finished']
    assert [event['phase'] for event in events] == ['prepare', 'prepare', 'refresh', 'refresh']
    assert 'old-private-session' not in str(events) and 'new-private-session' not in str(events)
    ctx.providers['broken'] = BrokenAuthProvider()
    with pytest.raises(ValueError): prepare_auth({'provider': 'broken', 'credential_ref': 'service'}, ctx)
    assert events[-1]['error'] == 'ValueError' and 'old-private-session' not in str(events[-1])


def test_each_poll_observation_emits_evidence_before_final_summary():
    observer = SequenceObserver([{'ready': False}, {'ready': True}])
    ctx, _ = context(observer)
    events = []
    ctx.emit = events.append
    result = run_poll({'observer': 'db', 'conditions': [check('$.ready', True)]}, ctx)
    assert result.success
    assert [event['type'] for event in events] == ['observer_started', 'observer_finished'] * 2
    assert events[1]['response']['body'] == {'ready': False}
    assert events[3]['response']['body'] == {'ready': True}
    assert not events[1]['assertions'][0]['passed'] and events[3]['assertions'][0]['passed']


def test_observer_error_still_emits_finished_evidence():
    ctx, _ = context(SequenceObserver([ConnectionError('disconnected')]))
    events = []
    ctx.emit = events.append
    result = run_poll({'observer': 'db', 'conditions': [check('$.ready', True)]}, ctx)
    assert result.status == 'error'
    assert events[-1]['type'] == 'observer_finished' and events[-1]['error'] == 'ConnectionError'


def test_poll_condition_version_is_preserved_and_checked_before_observation():
    ctx, _ = context(SequenceObserver([{'ready': True}]))
    condition = {**check('$.ready', True), 'version': '1.0'}
    validate_poll({'observer': 'db', 'conditions': [condition]}, ctx)
    with pytest.raises(ValueError, match='版本不兼容'):
        validate_poll({'observer': 'db', 'conditions': [{**condition, 'version': '999.0'}]}, ctx)
    assert ctx.observers['db'].calls == 0


class StringBooleanAssertion:
    type_name, version = 'string_boolean', '1.0'
    parameter_schema = {'type': 'object'}
    required_capabilities = ()
    def validate_config(self, config, *, runtime=False): pass
    def check(self, response, config, ctx):
        from app.engine.api_engine.results import AssertionOutcome
        return AssertionOutcome(self.type_name, 'invalid boolean', 'false', 'malformed result')


def test_poll_rejects_non_boolean_plugin_outcome_instead_of_passing():
    ctx, _ = context(SequenceObserver([{}]))
    ctx.assertions = {'string_boolean': StringBooleanAssertion()}
    result = run_poll({'observer': 'db', 'conditions': [{'type': 'string_boolean'}]}, ctx)
    assert not result.success and result.status == 'error' and result.reason == 'condition_error'
