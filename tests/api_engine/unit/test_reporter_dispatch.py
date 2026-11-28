"""Real spawned reporter calls, synthetic HTTP and disposable SQLite only."""
from copy import deepcopy
import os
from pathlib import Path
import time

import pytest

from app.engine.api_engine import ApiEngine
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


def test_only_real_case_write_spawns_with_flask(database):
    _, results = database
    reporter, control, transport = CaseReporter(), RecordingControl(), MemoryTransport()
    result = ApiEngine(http_client=transport, default_reporters=[ConsoleReporter()]).run(
        payload(), reporters=[reporter], control=control)

    assert result.report_status == 'complete', result.to_dict()
    assert control.reporter_calls == [
        ('ConsoleReporter', 'on_collection_started', False),
        ('ConsoleReporter', 'on_step_completed', False),
        ('TestResultDbReporter', 'on_step_completed', True),
        ('ConsoleReporter', 'on_collection_finished', False),
    ]
    stored = results.query.one()
    assert reporter.result_ids == [stored.id]
    assert stored.case_id == 1 and stored.actual_status == 200
    assert stored.actual_response == {'value': 7}
    assert len(transport.sent) == 1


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
