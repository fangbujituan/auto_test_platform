"""Real spawned reporter calls, synthetic HTTP and disposable SQLite only."""
from copy import deepcopy
import logging
import os
from pathlib import Path
import threading
import time

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.reporters import console_reporter
from app.engine.api_engine.reporters.console_reporter import ConsoleReporter
from app.engine.api_engine.reporters.test_result_db_reporter import TestResultDbReporter as CaseReporter
from app.engine.api_engine.results import RequestRecord, ResponseRecord
from app.engine.api_engine.runner.sequence_runner import _invoke_reporter
from app.engine.api_engine.runtime import RunControl


class MemoryTransport:
    def __init__(self):
        self.sent = []

    def send(self, spec):
        self.sent.append(deepcopy(spec))
        return (RequestRecord(spec.method, spec.url, {}, {}, None, 'json'),
                ResponseRecord(200, 'OK', {}, {'value': 7}, '{"value":7}', 11, 'utf-8', 1),
                None, None)


class RecordingControl(RunControl):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.reporter_calls = []

    def call(self, fn, *args, **kwargs):
        if fn is _invoke_reporter:
            reporter, hook, _, _, config = args
            self.reporter_calls.append((type(reporter).__name__, hook, config is not None))
        return super().call(fn, *args, **kwargs)


class ShortReporterBudgetControl(RecordingControl):
    def call(self, fn, *args, **kwargs):
        if fn is _invoke_reporter:
            # Limit the callback acknowledgement itself, without including
            # unrelated HTTP/assertion worker startup in this regression.
            kwargs['timeout'] = 1.9
        return super().call(fn, *args, **kwargs)


class ExtendedCaseReporter(CaseReporter):
    def __init__(self):
        super().__init__()
        self.phases = []

    def record(self, phase):
        from flask import has_app_context
        self.phases.append((phase, has_app_context(), os.getpid()))

    def on_collection_started(self, spec, ctx):
        self.record('started')

    def on_step_completed(self, step, ctx):
        super().on_step_completed(step, ctx)
        self.record('step')

    def on_collection_finished(self, result, ctx):
        self.record('finished')


class BlockingReporter:
    required = True

    def __init__(self, started, late):
        self.started, self.late = str(started), str(late)

    def on_collection_started(self, spec, ctx):
        Path(self.started).write_text(str(os.getpid()))
        time.sleep(2)
        Path(self.late).write_text('worker continued after deadline')


class CustomConsoleReporter(ConsoleReporter):
    def __init__(self):
        self.phases = []

    def on_collection_started(self, spec, ctx):
        self.phases.append(('started', os.getpid()))

    def on_step_completed(self, step, ctx):
        self.phases.append(('step', os.getpid()))

    def on_collection_finished(self, result, ctx):
        self.phases.append(('finished', os.getpid()))


class InheritedConsoleReporter(ConsoleReporter):
    pass


class BlockingLogSink(logging.Handler):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker

    def emit(self, record):
        Path(self.marker).write_text(str(os.getpid()))
        time.sleep(2)
        Path(self.marker + '.late').write_text('blocked log sink continued after deadline')


class SpawnQueueReporter(ConsoleReporter):
    def __init__(self, output, *, blocking=False):
        self.output, self.blocking = str(output), blocking

    def on_collection_started(self, spec, ctx):
        from app.utils.async_logging import configure_async_logging
        sink = BlockingLogSink(self.output) if self.blocking else logging.FileHandler(self.output)
        configure_async_logging([sink])
        super().on_collection_started(spec, ctx)

    def on_step_completed(self, step, ctx):
        pass

    def on_collection_finished(self, result, ctx):
        pass


class AcknowledgedBlockingLogSink(BlockingLogSink):
    def __init__(self, marker):
        super().__init__(marker)
        self.entered = threading.Event()

    def emit(self, record):
        Path(self.marker).write_text(str(os.getpid()))
        self.entered.set()
        time.sleep(2)
        Path(self.marker + '.late').write_text('required reporter log sink outlived its worker')


class RequiredLoggingCaseReporter(CaseReporter):
    def __init__(self, marker):
        super().__init__()
        self.marker = str(marker)

    def on_step_completed(self, step, ctx):
        from app.utils.async_logging import configure_async_logging, enqueue_log
        super().on_step_completed(step, ctx)
        sink = AcknowledgedBlockingLogSink(self.marker)
        configure_async_logging([sink])
        if not enqueue_log(__name__, logging.INFO, 'Saved result %s', self.last_result_id):
            raise AssertionError('The synthetic ordinary log must be accepted')
        if not sink.entered.wait(timeout=0.5):
            raise AssertionError('The test sink must block before the database callback returns')


def replaced_class_console_start(self, spec, ctx):
    self.replaced_pid = os.getpid()


def overridden_console_start(spec, ctx):
    Path(spec.name).write_text(str(os.getpid()))


def blocked_console_start(spec, ctx):
    Path(spec.name).write_text(str(os.getpid()))
    time.sleep(2)
    Path(spec.name + '.late').write_text('replaced console callback was not terminated')


@pytest.fixture
def accepted_logs(monkeypatch):
    records = []

    def enqueue(logger_name, level, message, *args):
        records.append((logger_name, level, message, args, os.getpid()))
        return True

    monkeypatch.setattr(console_reporter, 'enqueue_log', enqueue)
    return records


@pytest.fixture
def database(tmp_path):
    from flask import Flask
    from app.models.base import db
    from app.models.case import TestCase
    from app.models.project import Project
    from app.models.result import TestResult

    app = Flask('reporter-dispatch-test')
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'reporters.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        # Create only the three tables used in this isolated persistence test.
        for model in (Project, TestCase, TestResult):
            model.__table__.create(db.engine)
        db.session.add(Project(id=1, name='Reporter test'))
        db.session.add(TestCase(id=1, name='Synthetic case', project_id=1,
                                url='https://example.test/reporters'))
        db.session.commit()
        try:
            yield db, TestResult
        finally:
            db.session.remove()
            db.engine.dispose()


def payload(count=1):
    return {'mode': 'debug', 'project_id': 1, 'requests': [
        {'name': f'case-{index}', 'case_id': 1, 'method': 'GET',
         'url': 'https://example.test/reporters', 'assertions': []}
        for index in range(count)
    ]}


def test_only_real_case_write_spawns_with_flask(database, accepted_logs):
    _, results = database
    reporter, control, transport = CaseReporter(), RecordingControl(), MemoryTransport()
    result = ApiEngine(http_client=transport, default_reporters=[ConsoleReporter()]).run(
        payload(), reporters=[reporter], control=control)

    assert result.report_status == 'complete', result.to_dict()
    assert control.reporter_calls == [
        ('TestResultDbReporter', 'on_step_completed', True),
    ]
    assert len(accepted_logs) == 3
    assert all(record[-1] == os.getpid() for record in accepted_logs)
    stored = results.query.one()
    assert reporter.result_ids == [stored.id]
    assert stored.case_id == 1 and stored.actual_status == 200
    assert stored.actual_response == {'value': 7}
    assert len(transport.sent) == 1


def test_full_console_queue_degrades_without_blocking_http_or_result_storage(database, monkeypatch):
    _, results = database
    monkeypatch.setattr(console_reporter, 'enqueue_log', lambda *args: False)
    reporter, control, transport = CaseReporter(), RecordingControl(), MemoryTransport()
    spec = payload(2)
    spec['mode'] = 'verify'
    for request in spec['requests']:
        request['assertions'] = [{'type': 'status_code', 'config': {'expected': 200}}]
    result = ApiEngine(http_client=transport).run(spec, reporters=[reporter], control=control)

    assert len(transport.sent) == 2 and results.query.count() == 2
    assert len(reporter.result_ids) == 2
    assert result.report_status == 'degraded' and result.gate == 'passed', result.to_dict()
    assert control.reporter_calls == [('TestResultDbReporter', 'on_step_completed', True)] * 2
    failures = next(event['errors'] for event in result.events if event['type'] == 'report_failures')
    assert {failure['reporter'] for failure in failures} == {'ConsoleReporter'}
    assert all('queue is full or closed' in failure['error'] for failure in failures)


def test_builtin_console_enqueues_only_redacted_payloads(accepted_logs):
    secret = 'synthetic-console-private-value'
    spec = payload()
    spec['name'] = 'run ' + secret
    spec['requests'][0]['url'] += '/' + secret
    transport, control = MemoryTransport(), RecordingControl()
    result = ApiEngine(http_client=transport).run(spec,
        context=ExecutionContext(project_id=1, secrets=[secret]), control=control)

    assert result.report_status == 'complete', result.to_dict()
    assert control.reporter_calls == []
    rendered = '\n'.join(message % args for _, _, message, args, _ in accepted_logs)
    assert secret not in rendered and '<redacted>' in rendered
    assert transport.sent[0].url.endswith(secret)


def test_builtin_console_never_calls_logging_handlers_inline(accepted_logs, monkeypatch):
    class RejectInlineHandler(logging.Handler):
        def emit(self, record):
            raise AssertionError('Request execution must only enqueue console output')

    monkeypatch.setattr(console_reporter.logger, 'handlers', [RejectInlineHandler()])
    monkeypatch.setattr(console_reporter.logger, 'propagate', False)
    monkeypatch.setattr(console_reporter.logger, 'level', logging.DEBUG)
    result = ApiEngine(http_client=MemoryTransport()).run(payload())

    assert result.report_status == 'complete', result.to_dict()
    assert len(accepted_logs) == 3


def test_real_async_console_sink_cannot_hold_up_request_execution(monkeypatch):
    from app.utils.async_logging import AsyncLogDispatcher
    entered, release = threading.Event(), threading.Event()

    class SlowSink(logging.Handler):
        def emit(self, record):
            entered.set()
            release.wait(10)

    dispatcher = AsyncLogDispatcher([SlowSink()], capacity=8)

    def enqueue(name, level, message, *args):
        return dispatcher.enqueue(logging.LogRecord(name, level, '', 0, message, args, None))

    monkeypatch.setattr(console_reporter, 'enqueue_log', enqueue)
    transport, control = MemoryTransport(), RecordingControl(timeout=3)
    try:
        result = ApiEngine(http_client=transport).run(payload(), control=control)
        assert entered.is_set(), 'A real log handler must be blocked while the request completes'
        assert result.report_status == 'complete', result.to_dict()
        assert len(transport.sent) == 1 and result.steps[0].response.status_code == 200
        assert control.reporter_calls == [] and not control.deadline_exceeded
        assert not release.is_set()
    finally:
        release.set()
        assert dispatcher.stop(timeout=2), 'The isolated test logger must be cleaned up'


def test_console_subclass_keeps_process_isolation():
    reporter, control = CustomConsoleReporter(), RecordingControl()
    result = ApiEngine(http_client=MemoryTransport(), default_reporters=[reporter]).run(
        payload(), control=control)

    assert result.report_status == 'complete', result.to_dict()
    assert [phase for phase, _ in reporter.phases] == ['started', 'step', 'finished']
    assert all(pid != os.getpid() for _, pid in reporter.phases)
    assert len(control.reporter_calls) == 3
    assert all(not with_flask for _, _, with_flask in control.reporter_calls)


def test_inherited_console_hooks_do_not_inherit_inline_privilege():
    control = RecordingControl()
    ApiEngine(http_client=MemoryTransport(), default_reporters=[InheritedConsoleReporter()]).run(
        payload(), control=control)

    assert control.reporter_calls == [
        ('InheritedConsoleReporter', 'on_collection_started', False),
        ('InheritedConsoleReporter', 'on_step_completed', False),
        ('InheritedConsoleReporter', 'on_collection_finished', False),
    ]


def test_replaced_console_class_hook_has_no_inline_shortcut(accepted_logs, monkeypatch):
    monkeypatch.setattr(ConsoleReporter, 'on_collection_started', replaced_class_console_start)
    reporter, control = ConsoleReporter(), RecordingControl()
    ApiEngine(http_client=MemoryTransport(), default_reporters=[reporter]).run(payload(), control=control)

    assert control.reporter_calls == [('ConsoleReporter', 'on_collection_started', False)]
    assert getattr(reporter, 'replaced_pid', None) != os.getpid()
    assert len(accepted_logs) == 2


def test_spawned_console_queue_drains_before_worker_returns(tmp_path):
    output = tmp_path / 'spawned-console.log'
    result = ApiEngine(http_client=MemoryTransport(),
                       default_reporters=[SpawnQueueReporter(output)]).run(payload())

    assert result.report_status == 'complete', result.events
    assert '开始执行' in output.read_text()


def test_spawned_blocking_log_sink_is_terminated_at_hard_deadline(tmp_path):
    marker = tmp_path / 'blocked-log-sink'
    transport = MemoryTransport()
    result = ApiEngine(http_client=transport,
        default_reporters=[SpawnQueueReporter(marker, blocking=True)]).run(
            payload(), control=RunControl(timeout=1.5))

    assert marker.exists(), ('The test must interrupt a running background log sink', result.events)
    assert int(marker.read_text()) != os.getpid()
    assert transport.sent == [] and result.gate == 'blocked'
    assert result.report_status == 'degraded'
    time.sleep(2.1)
    assert not Path(str(marker) + '.late').exists()


def test_required_result_ack_does_not_wait_for_blocked_ordinary_logs(database, tmp_path, accepted_logs):
    _, results = database
    marker = tmp_path / 'required-reporter-log-sink'
    reporter = RequiredLoggingCaseReporter(marker)
    transport, control = MemoryTransport(), ShortReporterBudgetControl()
    spec = payload()
    spec['mode'] = 'verify'
    spec['requests'][0]['assertions'] = [{'type': 'status_code', 'config': {'expected': 200}}]

    result = ApiEngine(http_client=transport).run(spec, reporters=[reporter], control=control)

    assert marker.exists(), ('The database callback must return while its log sink is blocked', result.events)
    assert result.report_status == 'complete' and result.gate == 'passed', result.to_dict()
    assert not control.deadline_exceeded and len(transport.sent) == 1
    stored = results.query.one()
    assert stored.status == 'passed' and stored.actual_response == {'value': 7}
    assert reporter.result_ids == [stored.id]
    assert control.reporter_calls == [('RequiredLoggingCaseReporter', 'on_step_completed', True)]
    worker_pid = int(marker.read_text())
    assert worker_pid != os.getpid()
    if os.name == 'posix':
        with pytest.raises(ProcessLookupError):
            os.kill(worker_pid, 0)
    time.sleep(2.1)
    assert not Path(str(marker) + '.late').exists(), 'The acknowledged worker must still be terminated'


def test_instance_console_override_keeps_process_isolation(tmp_path, accepted_logs):
    marker = tmp_path / 'console-override'
    spec = payload()
    spec['name'] = str(marker)
    reporter, control = ConsoleReporter(), RecordingControl()
    reporter.on_collection_started = overridden_console_start
    result = ApiEngine(http_client=MemoryTransport(), default_reporters=[reporter]).run(
        spec, control=control)

    assert result.report_status == 'complete', result.to_dict()
    assert int(marker.read_text()) != os.getpid()
    assert control.reporter_calls == [('ConsoleReporter', 'on_collection_started', False)]
    assert len(accepted_logs) == 2


def test_blocked_console_override_still_obeys_hard_deadline(tmp_path, accepted_logs):
    marker = tmp_path / 'blocked-console'
    spec = payload()
    spec['name'] = str(marker)
    reporter = ConsoleReporter()
    reporter.on_collection_started = blocked_console_start
    transport = MemoryTransport()
    result = ApiEngine(http_client=transport, default_reporters=[reporter]).run(
        spec, control=RunControl(timeout=1.5))

    assert marker.exists(), 'The overridden callback must execute in the isolated worker'
    assert int(marker.read_text()) != os.getpid()
    assert transport.sent == [] and result.gate == 'blocked'
    assert result.report_status == 'degraded'
    assert accepted_logs == [], 'Built-in callbacks must not enqueue after the hard deadline'
    time.sleep(2.1)
    assert not Path(str(marker) + '.late').exists()


def test_cancelled_run_still_enqueues_terminal_console_logs(accepted_logs):
    transport = MemoryTransport()
    control = RunControl(cancel_check=lambda: True)
    result = ApiEngine(http_client=transport).run(payload(), control=control)

    assert result.lifecycle == 'cancelled' and transport.sent == []
    assert result.report_status == 'complete', result.to_dict()
    assert len(accepted_logs) == 3, 'Console reporting retains cleanup=True cancellation semantics'


def test_overridden_noop_hooks_still_run_in_order_and_app_context(database):
    _, results = database
    reporter, control = ExtendedCaseReporter(), RecordingControl()
    result = ApiEngine(http_client=MemoryTransport(), default_reporters=[]).run(
        payload(), reporters=[reporter], control=control)

    assert result.report_status == 'complete', result.to_dict()
    assert [(phase, has_app) for phase, has_app, _ in reporter.phases] == [
        ('started', True), ('step', True), ('finished', True),
    ]
    assert all(pid != os.getpid() for _, _, pid in reporter.phases)
    assert len(control.reporter_calls) == 3
    assert reporter.result_ids == [results.query.one().id]


def test_required_case_write_failure_stops_later_requests(database):
    db, results = database
    results.__table__.drop(db.engine)
    transport = MemoryTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).run(
        payload(2), reporters=[CaseReporter()])

    assert len(transport.sent) == 1
    assert result.report_status == 'failed' and result.gate == 'blocked'
    assert result.steps[1].status == 'skipped'
    failures = [event for event in result.events if event['type'] == 'report_failures']
    assert failures and failures[0]['errors'][0]['phase'] == 'on_step_completed'


def test_custom_reporter_hard_deadline_terminates_worker(tmp_path):
    started, late = tmp_path / 'started', tmp_path / 'late'
    transport = MemoryTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).run(
        payload(), reporters=[BlockingReporter(started, late)],
        control=RunControl(timeout=1.5))

    assert started.exists(), 'The deadline must interrupt an executing reporter'
    assert int(started.read_text()) != os.getpid()
    assert transport.sent == []
    assert result.report_status == 'failed' and result.gate == 'blocked'
    time.sleep(2.1)
    assert not late.exists(), 'The isolated reporter must not outlive its hard deadline'
