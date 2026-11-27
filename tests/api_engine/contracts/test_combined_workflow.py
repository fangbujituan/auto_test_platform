"""Combined P1 acceptance through the public runner, with no business IO."""
from copy import deepcopy
import json

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.results import RequestRecord, ResponseRecord
from tests.api_engine.unit.test_extensions_execution import Refresh


class WorkflowTransport:
    def __init__(self):
        self.sent = []

    def send(self, spec):
        self.sent.append(deepcopy(spec))
        status = 401 if spec.headers.get('Authorization') == 'Bearer old-token' else 200
        body = {'value': spec.params.get('n'), 'ready': True}
        return (RequestRecord(spec.method, spec.url, spec.headers, spec.params, spec.body, spec.body_type),
                ResponseRecord(status, 'OK', {}, body, json.dumps(body), 30, 'utf-8', 1), None, None)

    def close(self):
        pass


class ReadyObserver:
    def observe(self, ctx):
        return {'ready': True}


class CancelBeforeLastCleanup:
    bounded_host = True
    required = True

    def on_step_completed(self, step, ctx):
        if step.step_id == 'negative' and step.data_row_id == 'second' and step.target_id == 'candidate':
            ctx.control.cancel()


def test_rows_targets_refresh_retry_poll_failure_and_cancel_cleanup_share_one_contract():
    transport = WorkflowTransport()
    context = ExecutionContext(policy={'credentials': {'test': 'old-token'}, 'credential_refs': ['test']},
        providers={'fake': Refresh()}, observers={'ready': ReadyObserver()})
    payload = {
        'data_rows': [{'id': 'first', 'values': {'n': 0}}, {'id': 'second', 'values': {'n': False}}],
        'targets': [{'id': 'base', 'base_url': 'https://base.invalid'},
                    {'id': 'candidate', 'base_url': 'https://candidate.invalid'}],
        'requests': [
            {'step_id': 'read', 'method': 'GET', 'url': '/read', 'params': {'n': '{{n}}'},
             'auth': {'provider': 'fake', 'credential_ref': 'test', 'refresh': True},
             'retry': {'max_attempts': 2, 'authorized': True, 'idempotent': True, 'idempotency_key': 'stable'},
             'assertions': [{'type': 'status_code', 'config': {'expected': 200}},
                            {'type': 'response_compare', 'config': {'response_id': 'read', 'target_id': 'base', 'path': '$.value', 'other_path': '$.value'}}],
             'poll': {'observer': 'ready', 'timeout': 10, 'interval': 0.01,
                      'conditions': [{'type': 'json_path', 'config': {'path': '$.ready', 'op': 'equals', 'value': True}}]}},
            {'step_id': 'negative', 'role': 'check', 'method': 'GET', 'url': '/negative',
             'assertions': [{'type': 'status_code', 'config': {'expected': 201}}]},
            {'step_id': 'cleanup', 'role': 'cleanup', 'method': 'DELETE', 'url': '/resource/{{n}}',
             'action_statuses': [200], 'cleanup_on_cancel': True},
        ],
    }
    result = ApiEngine(http_client=transport, default_reporters=[]).run(
        payload, context=context, reporters=[CancelBeforeLastCleanup()])
    assert result.lifecycle == 'cancelled' and result.gate == 'blocked', result.to_dict()
    assert result.total == 12 and len({step.instance_id for step in result.steps}) == 12
    assert result.stats['test_total'] == 8 and result.stats['test_passed'] == 4 and result.stats['test_failed'] == 4
    assert result.stats['attempts'] == 16 == len(transport.sent)
    assert all(step.status == 'passed' for step in result.steps if step.role == 'cleanup')
    assert sum(event['type'] == 'observer_finished' for event in result.events) == 4
    assert sum(event['type'] == 'auth_finished' and event.get('phase') == 'refresh' for event in result.events) == 4
    assert result.report_status == 'complete'
    output = json.dumps(result.to_dict())
    assert 'old-token' not in output and 'new-token' not in output
