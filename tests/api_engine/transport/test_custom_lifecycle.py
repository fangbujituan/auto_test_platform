"""Injected transport lifecycle is isolated and cannot discard completed facts."""
from pathlib import Path
import multiprocessing
import time

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.extensions.poll import run_poll
from app.engine.api_engine.runtime import RunControl
from app.engine.api_engine.specs import RequestSpec
from tests.api_engine.unit.test_core_execution import FakeTransport, request


class BrokenClose(FakeTransport):
    def close(self):
        self.closed = True
        raise RuntimeError('close exploded')


class SlowClose(FakeTransport):
    def __init__(self, marker, late):
        super().__init__()
        self.marker, self.late = marker, late
    def close(self):
        Path(self.marker).write_text('closing')
        time.sleep(5)
        Path(self.late).write_text('continued')


class SlowClone(FakeTransport):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker
    def clone(self):
        Path(self.marker).write_text('cloning')
        time.sleep(5)
        return FakeTransport()


class TrappedPickle(FakeTransport):
    def __getstate__(self):
        raise AssertionError('Parent custom pickle methods must not execute')


class CloseMarker(FakeTransport):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker
    def close(self):
        Path(self.marker).write_text('closing')
        super().close()


class Clock:
    def __init__(self): self.now = 0
    def __call__(self): return self.now
    def advance(self, seconds): self.now += seconds


class ExpireAfterStep:
    bounded_host = True
    required = True
    def on_step_completed(self, step, ctx): ctx.control.clock.advance(20)


class MalformedTransport(FakeTransport):
    def send(self, request): return ({'request': 'not-a-record'}, {'response': 'not-a-record'}, None, None)


class BlockingObservation(FakeTransport):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker
    def send(self, request):
        Path(self.marker).write_text('observing')
        time.sleep(5)
        return super().send(request)


def run(client, *, control=None, reporters=None):
    return ApiEngine(http_client=client, default_reporters=[]).run(
        {'requests': [request()], 'limits': {'timeout': 20}}, control=control, reporters=reporters)


def test_close_error_returns_blocked_collection_and_preserves_verified_step():
    client = BrokenClose()
    result = run(client)
    assert result.steps[0].status == 'passed' and len(client.sent) == 1
    assert result.verdict == 'error' and result.gate == 'blocked'
    assert 'close exploded' in result.error_message and client.closed
    assert any(event['type'] == 'transport_lifecycle_error' for event in result.events)


def test_blocking_close_is_terminated_under_separate_cleanup_budget(tmp_path):
    marker, late = tmp_path / 'started', tmp_path / 'late'
    started = time.monotonic()
    result = run(SlowClose(str(marker), str(late)))
    assert time.monotonic() - started < 4
    assert marker.exists() and not late.exists() and not multiprocessing.active_children()
    assert result.steps[0].status == 'passed' and result.gate == 'blocked'
    assert 'Transport close' in result.error_message


def test_blocking_clone_is_terminated_and_planned_step_is_retained(tmp_path):
    marker = tmp_path / 'clone'
    client = SlowClone(str(marker))
    started = time.monotonic()
    result = run(client)
    assert time.monotonic() - started < 4
    assert marker.exists() and not client.sent and not multiprocessing.active_children()
    assert len(result.steps) == 1 and result.steps[0].status == 'skipped'
    assert result.gate == 'blocked' and 'Transport clone' in result.error_message


def test_expired_hard_deadline_does_not_launch_new_close_worker(tmp_path):
    marker, clock = tmp_path / 'close', Clock()
    control = RunControl(timeout=10, clock=clock, sleep=clock.advance)
    result = run(CloseMarker(str(marker)), control=control, reporters=[ExpireAfterStep()])
    assert result.steps[0].status == 'passed'
    assert not marker.exists() and result.gate == 'blocked'
    assert 'transport_lifecycle_error' in result.reasons


def test_parent_live_resources_rejected_without_invoking_transport(tmp_path):
    client = FakeTransport()
    with (tmp_path / 'open').open('w') as resource:
        client.live_file = resource
        result = run(client)
        assert not resource.closed, 'Engine must not pretend to close a parent-owned unsupported resource'
        assert not client.sent and result.gate == 'blocked'
        assert 'pure state' in result.error_message


def test_transport_instance_pickle_callbacks_are_not_executed():
    client = TrappedPickle()
    result = run(client)
    assert result.gate == 'passed' and client.closed and len(client.sent) == 1


def test_malformed_transport_response_becomes_error_result():
    result = run(MalformedTransport())
    assert result.steps[0].status == 'error' and result.gate == 'blocked'
    assert result.steps[0].error_type == 'CustomTransportError'


def test_http_poll_custom_transport_is_also_isolated(tmp_path):
    marker = tmp_path / 'observation'
    ctx = ExecutionContext()
    ctx.control = RunControl(timeout=10)
    result = run_poll({'conditions': [{'type': 'status_code', 'config': {'expected': 200}}],
                       'timeout': 1, 'interval': .1}, ctx,
                      request=RequestSpec('poll', 'GET', 'https://unit.invalid'),
                      client=BlockingObservation(str(marker)))
    assert marker.exists() and not multiprocessing.active_children()
    assert result.status == 'failed' and result.reason == 'poll_timeout'
