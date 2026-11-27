"""Bounded observation using complete predicates and a read-only SQL reference.

conditions is a nonempty array of {type, config, name?} assertion rules. Every
condition must match the same observation. absence_window requires the complete
predicate to remain true for the configured window; an intervening false result
resets that window. A successful one-off observation does not prove absence.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
import json
import math
import re
import time
from types import SimpleNamespace

from app.engine.api_engine.checks import has_template, validate_assertion
from app.engine.api_engine.results import ResponseRecord, AssertionOutcome
from app.engine.api_engine.runtime import RunControl, RunCancelled, RunDeadlineExceeded, OwnershipLost
from app.engine.api_engine.specs import AssertionRule
from app.engine.api_engine.http.headers import merge_headers


@dataclass
class PollResult:
    success: bool
    status: str
    observations: list[dict] = field(default_factory=list)
    last: object = None
    error: str | None = None
    reason: str | None = None

    def to_dict(self):
        return asdict(self)


def _rules(conditions):
    rules = []
    for item in conditions:
        if isinstance(item, AssertionRule):
            rules.append(item)
        elif isinstance(item, dict) and not item.keys() - {'type', 'config', 'name', 'version'}:
            rules.append(AssertionRule(**item))
        else:
            raise ValueError('poll.conditions must contain assertion rules')
    return rules


def validate_poll(config, ctx=None, *, runtime=False, request=None):
    if not isinstance(config, dict):
        raise ValueError('poll must be an object')
    if not config:
        return
    unknown = config.keys() - {'observer', 'conditions', 'timeout', 'interval', 'initial_delay',
                                'absence_window', 'max_observations'}
    if unknown:
        raise ValueError('Unknown poll fields: ' + ', '.join(sorted(unknown)))
    observer = config.get('observer', 'http')
    if observer != 'http' and (ctx is None or observer not in ctx.observers):
        raise ValueError('Observer capability is unavailable')
    if observer == 'http' and request is not None and request.method.upper() not in ('GET', 'HEAD', 'OPTIONS'):
        raise ValueError('HTTP observation requires a read method; business writes are never replayed by polling')
    conditions = config.get('conditions')
    if not isinstance(conditions, list) or not conditions:
        raise ValueError('poll.conditions must be a nonempty array')
    registry = getattr(ctx, 'assertions', None) or None
    for rule in _rules(conditions):
        validate_assertion(rule, runtime=runtime, registry=registry)
        allowed = getattr(ctx, 'policy', {}).get('allowed_plugins') if ctx is not None else None
        if allowed is not None and rule.type not in allowed:
            raise PermissionError('Poll assertion plugin is not authorised')
    for key, default, positive in [('timeout', 30, True), ('interval', 1, True),
                                    ('initial_delay', 0, False), ('absence_window', 0, False)]:
        value = config.get(key, default)
        if not runtime and has_template(value):
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or (positive and value == 0):
            raise ValueError(f'poll.{key} must be finite and ' + ('positive' if positive else 'nonnegative'))
    maximum = config.get('max_observations', 1000)
    if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 10000:
        raise ValueError('poll.max_observations must be an integer between 1 and 10000')
    if runtime and config.get('absence_window', 0) >= config.get('timeout', 30):
        raise ValueError('absence_window must be shorter than poll timeout')


def _response(value):
    if isinstance(value, ResponseRecord):
        return value
    return ResponseRecord(status_code=200, status_text='Observation', headers={}, body=value,
                          body_raw=json.dumps(value, ensure_ascii=False, default=str),
                          size=0, encoding='utf-8', elapsed_ms=0)


def _evaluate(rules, response, context, registry):
    from app.engine.api_engine.assertions import AssertionRegistry
    outcomes = []
    for rule in rules:
        plugin = registry[rule.type] if registry else AssertionRegistry.get(rule.type)
        outcome = plugin.check(response, rule.config, context)
        if not isinstance(outcome, AssertionOutcome) or type(outcome.passed) is not bool:
            raise TypeError('Observer assertion must return AssertionOutcome with a boolean passed field')
        outcomes.append(outcome.to_dict())
    return outcomes


def run_poll(config, ctx, request=None, client=None, *, cleanup=False):
    validate_poll(config, ctx, runtime=True, request=request)
    if not config:
        raise ValueError('Polling requires configuration')
    # The observation deadline is independent from the optional outer run.
    # A tiny shutdown allowance keeps an owned control's hard deadline from
    # replacing the more precise poll_timeout result at the same instant.
    control = getattr(ctx, 'control', None) or RunControl(timeout=config.get('timeout', 30) + 1)
    until = control.clock() + config.get('timeout', 30)
    rules = _rules(config['conditions'])
    snapshot = SimpleNamespace(variables=deepcopy(ctx.variables), responses=deepcopy(ctx.responses))
    registry = dict(getattr(ctx, 'assertions', {}) or {})
    history, last, stable_since = [], None, None
    observer_name = config.get('observer', 'http')

    def remaining():
        return min(until - control.clock(), control.remaining(cleanup=cleanup))

    def timeout_result(reason='poll_timeout'):
        return PollResult(False, 'failed', history, last, reason=reason)

    control.check(cleanup=cleanup)
    delay = config.get('initial_delay', 0)
    if delay:
        control.wait(min(delay, max(0, remaining())), cleanup=cleanup)
    while remaining() > 0:
        control.check(cleanup=cleanup)
        metadata = {'run_id': getattr(ctx, 'run_id', None), 'step_id': getattr(request, 'step_id', None),
                    'target_id': getattr(ctx, 'target_id', None), 'observer': observer_name,
                    'observation_index': len(history) + 1, 'data_row_id': getattr(ctx, 'data_row_id', None),
                    'iteration_index': getattr(ctx, 'iteration_index', None)}
        emit = getattr(ctx, 'emit', None)
        if emit:
            emit({'type': 'observer_started', **metadata})
        observed_at, observation_error, response, record, outcomes = time.monotonic(), None, None, None, []
        observation_phase = 'observe'
        try:
            if observer_name == 'http':
                if request is None or client is None:
                    raise ValueError('HTTP observer requires a request and client')
                observation_request = replace(request, timeout=min(request.timeout, remaining()))
                if observation_request.auth:
                    from .auth import prepare_auth
                    material = prepare_auth(observation_request.auth, ctx, request=observation_request,
                                            client=client, cleanup=cleanup)
                    observation_request = replace(observation_request, headers=merge_headers(observation_request.headers, material))
                from app.engine.api_engine.http.client import HttpClient
                if type(client) is HttpClient:
                    record, response, error, error_type = client.send(observation_request, control=control,
                                                                 cleanup=cleanup, target_policy=ctx.policy)
                else:
                    from ..runner.step_executor import _send_custom
                    from ..http.custom import transport_state, apply_transport_state
                    data, state = control.call(_send_custom, type(client), transport_state(client),
                                               observation_request, timeout=remaining(), cleanup=cleanup)
                    apply_transport_state(client, state)
                    record, response, error, error_type = data
                if error or response is None:
                    raise RuntimeError(f'{error_type or "ObserverError"}: {error or "No response"}')
            else:
                observer = ctx.observers[observer_name]
                fn = getattr(observer, 'observe', observer)
                response = _response(control.call(fn, snapshot, timeout=remaining(), cleanup=cleanup))
            last = response
            if remaining() <= 0:
                observation_error = 'PollTimeout'
                return timeout_result()
            observation_phase = 'conditions'
            outcomes = control.call(_evaluate, rules, response, snapshot, registry,
                                    timeout=remaining(), cleanup=cleanup)
            matched = bool(outcomes) and all(item['passed'] and not item.get('error') for item in outcomes)
            history.append({'index': len(history) + 1, 'at': control.clock(), 'matched': matched,
                            'assertions': outcomes})
            errors = [item['error'] for item in outcomes if item.get('error')]
            if errors:
                observation_error = 'ConditionError'
                return PollResult(False, 'error', history, last, '; '.join(errors), 'condition_error')
            if matched:
                if stable_since is None:
                    stable_since = control.clock()
                if control.clock() - stable_since >= config.get('absence_window', 0):
                    return PollResult(True, 'passed', history, last)
            else:
                stable_since = None
        except (OwnershipLost, RunCancelled) as exc:
            observation_error = type(exc).__name__
            raise
        except RunDeadlineExceeded:
            observation_error = 'RunDeadlineExceeded'
            # An exhausted run is a run-control failure; a local observation
            # budget is a polling timeout and must not masquerade as absence.
            control.check(cleanup=cleanup)
            return timeout_result()
        except Exception as exc:
            observation_error = type(exc).__name__
            reason = 'condition_error' if observation_phase == 'conditions' else 'observer_error'
            return PollResult(False, 'error', history, last, f'{type(exc).__name__}: {exc}', reason)
        finally:
            if emit:
                event = {'type': 'observer_finished', **metadata,
                         'elapsed_ms': (time.monotonic() - observed_at) * 1000,
                         'error': observation_error, 'status': 'error' if observation_error else 'finished',
                         'request': record.to_dict() if record else None,
                         'response': response.to_dict() if response else None, 'assertions': outcomes}
                redactor = getattr(ctx, 'redactor', None)
                emit(redactor.sanitize(event) if redactor else event)
        if len(history) >= config.get('max_observations', 1000):
            return timeout_result('observation_limit')
        if remaining() <= 0:
            return timeout_result()
        control.wait(min(config.get('interval', 1), remaining()), cleanup=cleanup)
    return timeout_result()


_IDENTIFIER = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


class MySQLReadOnlyObserver:
    """Host-registered, bounded SELECT templates with parameter-only case input.

    The host supplies a connection factory and explicit table/column allowlists;
    use an account with SELECT privileges only. A read-only transaction adds a
    server-enforced boundary. This deliberately does not accept arbitrary SQL,
    stored procedures, user-defined functions, joins or shell/database config.
    """
    name, version = 'mysql_readonly', '1.0'
    required_capabilities = ('mysql_readonly_connection',)

    def __init__(self, connection_factory, *, templates, query, parameters=None,
                 allowed_tables, allowed_columns, max_rows=1000):
        if query not in templates:
            raise ValueError('Query template is not allowlisted')
        template = deepcopy(templates[query])
        if not isinstance(template, dict) or template.keys() - {'table', 'columns', 'where', 'order_by'}:
            raise ValueError('Unsupported SELECT template')
        table, columns = template.get('table'), template.get('columns')
        where, order = template.get('where', []), template.get('order_by', [])
        if not isinstance(columns, list) or not columns or not isinstance(where, list) or not isinstance(order, list):
            raise ValueError('Template columns/where/order_by must be arrays')
        if table not in allowed_tables or table not in allowed_columns:
            raise ValueError('Table is not allowlisted')
        for identifier in [table, *columns, *where, *order]:
            if not isinstance(identifier, str) or not _IDENTIFIER.fullmatch(identifier):
                raise ValueError('Invalid SQL identifier')
        if not set(columns + where + order) <= set(allowed_columns[table]):
            raise ValueError('Column is not allowlisted')
        if isinstance(max_rows, bool) or not isinstance(max_rows, int) or not 1 <= max_rows <= 10000:
            raise ValueError('max_rows must be an integer between 1 and 10000')
        if set(parameters or {}) != set(where):
            raise ValueError('Parameters must exactly match template filters')
        self.connection_factory, self.parameters = connection_factory, deepcopy(parameters or {})
        self.columns, self.where, self.max_rows = columns, where, max_rows
        quote = lambda value: '`' + value + '`'
        self.sql = 'SELECT ' + ', '.join(map(quote, columns)) + ' FROM ' + quote(table)
        if where:
            # MySQL null-safe equality prevents a None binding from silently
            # turning an intended NULL lookup into a permanently empty result.
            self.sql += ' WHERE ' + ' AND '.join(quote(column) + ' <=> %s' for column in where)
        if order:
            self.sql += ' ORDER BY ' + ', '.join(map(quote, order))
        self.sql += ' LIMIT ' + str(max_rows + 1)

    def observe(self, ctx):
        values = []
        for column in self.where:
            value = self.parameters[column]
            if isinstance(value, dict):
                if set(value) != {'variable'} or value['variable'] not in ctx.variables:
                    raise ValueError('Missing or invalid observation variable')
                value = ctx.variables[value['variable']]
            if isinstance(value, (dict, list, tuple, set)):
                raise ValueError('SQL filter parameters must be scalar values')
            values.append(value)
        connection = self.connection_factory()
        cursor = None
        try:
            cursor = connection.cursor()
            cursor.execute('START TRANSACTION READ ONLY')
            cursor.execute(self.sql, tuple(values))
            rows = cursor.fetchmany(self.max_rows + 1)
            if len(rows) > self.max_rows:
                raise ValueError('Observation row limit exceeded; incomplete data cannot pass')
            result = [dict(row) if isinstance(row, dict) else dict(zip(self.columns, row)) for row in rows]
            return {'rows': result, 'row_count': len(result)}
        finally:
            try:
                if cursor is not None:
                    cursor.close()
            finally:
                try:
                    connection.rollback()
                finally:
                    connection.close()
