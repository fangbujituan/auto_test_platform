"""Bounded logging with real consumers and isolated process lifecycle probes."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import multiprocessing
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest


ROOT = Path(__file__).resolve().parents[2]
STAT_FIELDS = {"pid", "alive", "accepting", "queued", "dropped", "errors"}


def record(message, *args, name="async-test"):
    return logging.LogRecord(name, logging.INFO, __file__, 0, message, args, None)


class CaptureHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, value):
        self.records.append(value)

    @property
    def messages(self):
        return [value.getMessage() for value in self.records]


class BlockingHandler(CaptureHandler):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def emit(self, value):
        self.entered.set()
        # A failed assertion must never leave an indefinitely blocked test sink.
        if not self.release.wait(5):
            raise TimeoutError("The test must release its blocking log handler")
        super().emit(value)


class FailingHandler(logging.Handler):
    def emit(self, value):
        raise ValueError("synthetic sink failure")


def run_probe(tmp_path, source, *arguments, timeout=15):
    """Kill the complete probe process group if a lifecycle regression hangs."""
    script = tmp_path / "probe.py"
    script.write_text(source)
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    process = subprocess.Popen(
        [sys.executable, str(script), *map(str, arguments)],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        stdout, stderr = process.communicate(timeout=5)
        pytest.fail(f"Async logging probe timed out:\n{stdout}\n{stderr}")
    assert process.returncode == 0, stdout + stderr
    return json.loads(stdout)


def _check_fifo_preserves_logger_level_and_message_arguments(dispatchers):
    sink = CaptureHandler()
    dispatcher = dispatchers([sink], capacity=64)
    values = [record("request %s", index) for index in range(40)]
    values[-1].levelno = logging.WARNING
    values[-1].levelname = "WARNING"

    assert all(dispatcher.enqueue(value) for value in values)
    assert dispatcher.stop(timeout=2)
    assert sink.messages == [f"request {index}" for index in range(40)]
    assert all(value.name == "async-test" for value in sink.records)
    assert sink.records[-1].levelno == logging.WARNING
    stats = dispatcher.stats()
    assert STAT_FIELDS <= stats.keys()
    assert stats["pid"] == os.getpid()
    assert stats["queued"] == stats["dropped"] == stats["errors"] == 0
    assert stats["alive"] is False and stats["accepting"] is False


def _check_concurrent_producers_deliver_once_in_each_producers_order(dispatchers):
    sink = CaptureHandler()
    dispatcher = dispatchers([sink], capacity=256)
    producers, per_producer = 4, 40
    gate = threading.Barrier(producers)

    def produce(producer):
        gate.wait(timeout=3)
        return [dispatcher.enqueue(record("%d:%d", producer, index)) for index in range(per_producer)]

    with ThreadPoolExecutor(max_workers=producers) as executor:
        results = list(executor.map(produce, range(producers)))
    assert all(all(accepted) for accepted in results)
    assert dispatcher.stop(timeout=2)
    expected = [f"{producer}:{index}" for producer in range(producers) for index in range(per_producer)]
    assert Counter(sink.messages) == Counter(expected)
    for producer in range(producers):
        assert [message for message in sink.messages if message.startswith(f"{producer}:")] == [
            f"{producer}:{index}" for index in range(per_producer)
        ]


def _check_full_queue_drops_without_waiting_for_blocked_sink(dispatchers):
    sink = BlockingHandler()
    dispatcher = dispatchers([sink], capacity=2)
    assert dispatcher.enqueue(record("in-flight"))
    assert sink.entered.wait(2)
    assert dispatcher.enqueue(record("queued-1"))
    assert dispatcher.enqueue(record("queued-2"))
    answers, errors = [], []
    finished = threading.Event()

    def overflow():
        try:
            answers.extend(dispatcher.enqueue(record("overflow-%d", index)) for index in range(64))
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()

    producer = threading.Thread(target=overflow, daemon=True)
    producer.start()
    try:
        assert finished.wait(1), "A full queue blocked the logging caller"
        assert errors == [] and answers == [False] * 64
        stats = dispatcher.stats()
        assert stats["queued"] == 2 and stats["dropped"] == 64
        assert stats["alive"] is True
    finally:
        sink.release.set()
        producer.join(timeout=3)
    assert not producer.is_alive()
    assert dispatcher.stop(timeout=2)
    delivered = [value.getMessage() for value in sink.records if value.name == "async-test"]
    assert delivered == ["in-flight", "queued-1", "queued-2"]
    assert dispatcher.stats()["dropped"] == 64
    summaries = [value for value in sink.records if value.name == "app.async_logging"]
    assert len(summaries) == 1
    assert summaries[0].levelno == logging.WARNING
    assert summaries[0].dropped_count == summaries[0].dropped_total == 64


def _check_sink_exception_does_not_kill_consumer_or_skip_other_sinks(dispatchers):
    sink = CaptureHandler()
    dispatcher = dispatchers([FailingHandler(), sink], capacity=16)
    assert dispatcher.enqueue(record("first"))
    assert dispatcher.enqueue(record("second"))
    assert dispatcher.stop(timeout=2)
    assert sink.messages == ["first", "second"]
    assert dispatcher.stats()["errors"] >= 2


def _check_flush_failure_does_not_skip_handler_close(dispatchers):
    class FlushFailureHandler(CaptureHandler):
        closed_by_consumer = False

        def flush(self):
            raise ValueError("synthetic flush failure")

        def close(self):
            self.closed_by_consumer = True
            super().close()

    sink = FlushFailureHandler()
    dispatcher = dispatchers([sink])
    assert dispatcher.enqueue(record("before-close"))
    assert dispatcher.stop(timeout=2)
    assert sink.messages == ["before-close"]
    assert sink.closed_by_consumer is True
    assert dispatcher.stats()["errors"] >= 1


def _check_stop_drains_accepted_records_and_rejects_later_records(dispatchers):
    sink = CaptureHandler()
    dispatcher = dispatchers([sink], capacity=64)
    assert all(dispatcher.enqueue(record("%d", index)) for index in range(50))
    assert dispatcher.stop(timeout=2)
    assert sink.messages == [str(index) for index in range(50)]
    assert dispatcher.enqueue(record("after-stop")) is False
    assert dispatcher.stop(timeout=0.01) is True
    assert "after-stop" not in sink.messages


def _check_stop_has_deadline_even_with_blocked_sink_and_full_queue(dispatchers):
    sink = BlockingHandler()
    dispatcher = dispatchers([sink], capacity=1)
    assert dispatcher.enqueue(record("blocked"))
    assert sink.entered.wait(2)
    assert dispatcher.enqueue(record("pending"))
    outcome = []
    finished = threading.Event()

    def stop():
        try:
            started = time.monotonic()
            outcome.append((dispatcher.stop(timeout=0.05), time.monotonic() - started))
        finally:
            finished.set()

    stopper = threading.Thread(target=stop, daemon=True)
    stopper.start()
    try:
        assert finished.wait(1), "Shutdown waited for a blocked handler beyond its budget"
        assert outcome[0][0] is False and outcome[0][1] < 1
        assert dispatcher.stats()["accepting"] is False
        assert dispatcher.enqueue(record("too-late")) is False
    finally:
        sink.release.set()
        stopper.join(timeout=3)
    assert not stopper.is_alive()
    assert dispatcher.stop(timeout=2)
    assert [value.getMessage() for value in sink.records if value.name == "async-test"] == ["blocked", "pending"]


@pytest.mark.parametrize("scenario", [
    "fifo_preserves_logger_level_and_message_arguments",
    "concurrent_producers_deliver_once_in_each_producers_order",
    "full_queue_drops_without_waiting_for_blocked_sink",
    "sink_exception_does_not_kill_consumer_or_skip_other_sinks",
    "flush_failure_does_not_skip_handler_close",
    "stop_drains_accepted_records_and_rejects_later_records",
    "stop_has_deadline_even_with_blocked_sink_and_full_queue",
])
def test_dispatcher_lifecycle(tmp_path, scenario):
    # Producer/consumer deadlock regressions must fail within a bounded external
    # timeout, including failures in ThreadPoolExecutor or dispatcher teardown.
    output = run_probe(tmp_path, '''
import json, sys
from app.tests import test_async_logging as scenarios
from app.utils.async_logging import AsyncLogDispatcher
opened = []
def create(handlers, *, capacity=2048):
    dispatcher = AsyncLogDispatcher(handlers, capacity=capacity)
    opened.append((dispatcher, handlers))
    return dispatcher
try:
    getattr(scenarios, '_check_' + sys.argv[1])(create)
finally:
    for dispatcher, handlers in reversed(opened):
        for handler in handlers:
            if isinstance(handler, scenarios.BlockingHandler):
                handler.release.set()
        assert dispatcher.stop(timeout=3), 'Test consumer did not stop after its sink was released'
print(json.dumps({'checked': sys.argv[1]}))
''', scenario)
    assert output == {"checked": scenario}


def test_public_configuration_is_idempotent_and_shutdown_stays_closed(tmp_path):
    output = run_probe(tmp_path, '''
import io, json, logging, os
from app.utils.async_logging import configure_async_logging, enqueue_log, shutdown_async_logging, get_async_logging_stats
stream = io.StringIO()
sink = logging.StreamHandler(stream)
sink.setFormatter(logging.Formatter('%(name)s|%(levelname)s|%(message)s'))
dispatcher = configure_async_logging([sink], capacity=8)
try:
    assert configure_async_logging([sink], capacity=16) is dispatcher
    assert enqueue_log('public-test', logging.WARNING, 'value=%s', 7) is True
    assert shutdown_async_logging(timeout=2) is True
    assert enqueue_log('public-test', logging.INFO, 'after-shutdown') is False
    assert stream.getvalue().splitlines() == ['public-test|WARNING|value=7']
    stats = get_async_logging_stats()
    assert stats['pid'] == os.getpid() and not stats['alive'] and not stats['accepting']
    assert shutdown_async_logging(timeout=0.01) is True
    renewed = configure_async_logging([sink], capacity=8)
    assert renewed is not dispatcher
    assert enqueue_log('public-test', logging.INFO, 'reconfigured') is True
    assert shutdown_async_logging(timeout=2) is True
    print(json.dumps({'lines': stream.getvalue().splitlines(), 'alive': get_async_logging_stats()['alive']}))
finally:
    shutdown_async_logging(timeout=2)
''')
    assert output == {"lines": ["public-test|WARNING|value=7", "public-test|INFO|reconfigured"], "alive": False}


def test_concurrent_first_configuration_creates_one_dispatcher(tmp_path):
    output = run_probe(tmp_path, '''
import io, json, logging, threading
from app.utils import async_logging as module
stream = io.StringIO()
sink = logging.StreamHandler(stream)
first_constructing, second_constructing, release = threading.Event(), threading.Event(), threading.Event()
counter_lock = threading.Lock()
original_rlock = threading.RLock
calls = 0
def delayed_rlock(*args, **kwargs):
    global calls
    with counter_lock:
        calls += 1
        index = calls
    if index == 1:
        first_constructing.set()
        assert release.wait(3)
    elif index == 2:
        second_constructing.set()
    return original_rlock(*args, **kwargs)
dispatchers, failures = [], []
def configure():
    try:
        dispatchers.append(module.configure_async_logging([sink], capacity=8))
    except BaseException as error:
        failures.append(error)
first, second = threading.Thread(target=configure), threading.Thread(target=configure)
try:
    # Widen the first-state construction window; a serialized implementation
    # prevents the second constructor from entering until release is set.
    threading.RLock = delayed_rlock
    first.start()
    assert first_constructing.wait(2)
    second.start()
    second_constructing.wait(0.1)
    release.set()
    first.join(timeout=3)
    second.join(timeout=3)
    assert not first.is_alive() and not second.is_alive()
    assert not failures, failures
    assert len(dispatchers) == 2 and dispatchers[0] is dispatchers[1]
    assert module.enqueue_log('race-test', logging.INFO, 'one-delivery') is True
    assert module.shutdown_async_logging(timeout=2) is True
    assert stream.getvalue().splitlines() == ['one-delivery']
    print(json.dumps({'singleton': True, 'delivered_once': True}))
finally:
    release.set()
    threading.RLock = original_rlock
    for worker in (first, second):
        if worker.ident is not None:
            worker.join(timeout=3)
    for dispatcher in dispatchers:
        dispatcher.stop(timeout=2)
    module.shutdown_async_logging(timeout=2)
''')
    assert output == {"singleton": True, "delivered_once": True}


def test_module_reload_reuses_consumer_and_handler_factory(tmp_path):
    output = run_probe(tmp_path, '''
import importlib, io, json, logging, threading
from app.utils import async_logging as module
stream = io.StringIO()
factory_calls = []
def factory():
    factory_calls.append(True)
    return [logging.StreamHandler(stream)]
dispatcher = module.configure_async_logging(handler_factory=factory)
try:
    assert module.enqueue_log('reload-test', logging.INFO, 'before-reload') is True
    threads = {thread.ident for thread in threading.enumerate()}
    root_handlers = list(logging.getLogger().handlers)
    module = importlib.reload(module)
    assert module.configure_async_logging(handler_factory=factory) is dispatcher
    assert factory_calls == [True]
    assert {thread.ident for thread in threading.enumerate()} == threads
    assert logging.getLogger().handlers == root_handlers
    assert module.enqueue_log('reload-test', logging.INFO, 'after-reload') is True
    assert module.shutdown_async_logging(timeout=2) is True
    assert stream.getvalue().splitlines() == ['before-reload', 'after-reload']
    print(json.dumps({'same_consumer': True, 'factory_calls': len(factory_calls)}))
finally:
    module.shutdown_async_logging(timeout=2)
''')
    assert output == {"same_consumer": True, "factory_calls": 1}


def test_public_shutdown_budget_does_not_wait_for_a_blocked_handler(tmp_path):
    output = run_probe(tmp_path, '''
import json, logging, threading, time
from app.utils.async_logging import configure_async_logging, enqueue_log, shutdown_async_logging
class BlockingHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.entered, self.release = threading.Event(), threading.Event()
        self.messages = []
    def emit(self, record):
        self.entered.set()
        if not self.release.wait(5):
            raise TimeoutError('Test handler was not released')
        self.messages.append(record.getMessage())
sink = BlockingHandler()
dispatcher = configure_async_logging([sink], capacity=1)
try:
    assert enqueue_log('public-test', logging.INFO, 'blocked') is True
    assert sink.entered.wait(2)
    assert enqueue_log('public-test', logging.INFO, 'pending') is True
    started = time.monotonic()
    assert shutdown_async_logging(timeout=0.05) is False
    assert time.monotonic() - started < 1
    assert dispatcher.stats()['accepting'] is False
    assert enqueue_log('public-test', logging.INFO, 'too-late') is False
    replacement = logging.NullHandler()
    try:
        configure_async_logging([replacement], capacity=1)
    except RuntimeError:
        pass
    else:
        raise AssertionError('Reconfiguration started another consumer while the old sink was blocked')
    finally:
        replacement.close()
finally:
    sink.release.set()
    assert shutdown_async_logging(timeout=2) is True
    assert dispatcher.stop(timeout=2) is True
assert dispatcher.stats()['alive'] is False
assert sink.messages == ['blocked', 'pending']
print(json.dumps({'drained': sink.messages, 'alive': dispatcher.stats()['alive']}))
''')
    assert output == {"drained": ["blocked", "pending"], "alive": False}


def test_process_exit_drains_accepted_records(tmp_path):
    target = tmp_path / "drained.log"
    output = run_probe(tmp_path, '''
import json, logging, sys
from app.utils.async_logging import configure_async_logging, enqueue_log
sink = logging.FileHandler(sys.argv[1], encoding='utf-8')
configure_async_logging([sink], capacity=256)
assert all(enqueue_log('exit-test', logging.INFO, 'record-%d', index) for index in range(150))
# No explicit shutdown: exercise the real process exit hook.
print(json.dumps({'accepted': 150}))
''', target, timeout=6)
    assert output == {"accepted": 150}
    assert target.read_text().splitlines() == [f"record-{index}" for index in range(150)]


def test_process_exit_is_bounded_when_sink_never_returns(tmp_path):
    started = time.monotonic()
    output = run_probe(tmp_path, '''
import json, logging, threading
from app.utils.async_logging import configure_async_logging, enqueue_log
class PermanentlyBlockedHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
    def emit(self, record):
        self.entered.set()
        threading.Event().wait()
sink = PermanentlyBlockedHandler()
configure_async_logging([sink], capacity=1)
assert enqueue_log('exit-test', logging.INFO, 'blocked') is True
assert sink.entered.wait(2)
print(json.dumps({'handler_entered': True}), flush=True)
# This consumer intentionally never releases: process exit must still succeed.
# The outer probe owns and forcibly cleans the whole process group on failure.
''', timeout=6)
    assert output == {"handler_entered": True}
    assert time.monotonic() - started < 6


def test_cold_runtime_import_does_not_configure_logging_or_start_threads(tmp_path):
    output = run_probe(tmp_path, '''
import importlib, importlib.abc, json, logging, sys, threading
class NoHost(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'flask', 'flask_sqlalchemy', 'sqlalchemy', 'dotenv', 'requests', 'jsonschema'}:
            raise AssertionError('Unexpected dependency on pure import: ' + fullname)
sys.meta_path.insert(0, NoHost())
sentinel = logging.NullHandler()
root = logging.getLogger()
root.addHandler(sentinel)
handlers, level = list(root.handlers), root.level
threads = list(threading.enumerate())
def unexpected_start(*args, **kwargs):
    raise AssertionError('A pure runtime import started a background thread')
threading.Thread.start = unexpected_start
for module in ('app.utils.async_logging', 'app.engine.api_engine.runtime', 'app.engine.api_engine.reporters._worker'):
    importlib.import_module(module)
assert root.handlers == handlers and root.level == level
assert threading.enumerate() == threads
assert 'app.flask_app' not in sys.modules and 'app.models.base' not in sys.modules
assert 'app.utils.logger_config' not in sys.modules
print(json.dumps({'root_unchanged': True, 'threads_unchanged': True}))
''')
    assert output == {"root_unchanged": True, "threads_unchanged": True}


@pytest.mark.parametrize("start_method", ["spawn", "fork"])
def test_child_configures_its_own_dispatcher_and_parent_survives(tmp_path, start_method):
    if start_method not in multiprocessing.get_all_start_methods():
        pytest.skip(f"{start_method} is unavailable on this platform")
    output = run_probe(tmp_path, '''
import io, json, logging, multiprocessing, os, sys
from app.utils.async_logging import configure_async_logging, enqueue_log, shutdown_async_logging, get_async_logging_stats

def child(sender):
    stream = io.StringIO()
    try:
        sink = logging.StreamHandler(stream)
        dispatcher = configure_async_logging([sink], capacity=8)
        assert configure_async_logging([sink]) is dispatcher
        assert dispatcher.stats()['pid'] == os.getpid()
        assert dispatcher.stats()['alive'] is True
        assert enqueue_log('child', logging.INFO, 'child-only') is True
        assert shutdown_async_logging(timeout=2) is True
        assert stream.getvalue().splitlines() == ['child-only']
        sender.send({'pid': os.getpid(), 'alive': get_async_logging_stats()['alive'], 'messages': stream.getvalue().splitlines()})
    finally:
        shutdown_async_logging(timeout=2)
        sender.close()

if __name__ == '__main__':
    stream = io.StringIO()
    parent = configure_async_logging([logging.StreamHandler(stream)], capacity=8)
    context = multiprocessing.get_context(sys.argv[1])
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=child, args=(sender,))
    try:
        assert enqueue_log('parent', logging.INFO, 'before-child') is True
        process.start()
        sender.close()
        assert receiver.poll(6), 'Child could not configure/stop its own consumer'
        result = receiver.recv()
        process.join(timeout=3)
        assert process.exitcode == 0
        assert result['pid'] != os.getpid() and result['alive'] is False
        assert parent.stats()['pid'] == os.getpid() and parent.stats()['alive'] is True
        assert enqueue_log('parent', logging.INFO, 'after-child') is True
        assert shutdown_async_logging(timeout=2) is True
        assert stream.getvalue().splitlines() == ['before-child', 'after-child']
        assert not multiprocessing.active_children()
        print(json.dumps({'parent': stream.getvalue().splitlines(), 'child': result['messages'], 'parent_alive': parent.stats()['alive']}))
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
        receiver.close()
        sender.close()
        shutdown_async_logging(timeout=2)
''', start_method)
    assert output == {"parent": ["before-child", "after-child"], "child": ["child-only"], "parent_alive": False}


def test_fork_first_root_log_recreates_sinks_from_inherited_factory(tmp_path):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("fork is unavailable on this platform")
    output = run_probe(tmp_path, '''
import json, logging, multiprocessing, os, sys
from pathlib import Path
from app.utils import async_logging as module

def log_path():
    return Path(sys.argv[1]) / (str(os.getpid()) + '.log')

def factory():
    handler = logging.FileHandler(log_path(), encoding='utf-8', delay=True)
    handler.setFormatter(logging.Formatter('%(message)s'))
    return [handler]

def child(sender):
    try:
        assert module.get_async_logging_stats()['alive'] is False
        # The inherited root adapter must recreate process-local sinks lazily,
        # without requiring a repeated setup/configure call in the child.
        logging.getLogger('fork-child').info('child-only')
        assert module.get_async_logging_stats()['pid'] == os.getpid()
        assert module.shutdown_async_logging(timeout=2) is True
        assert log_path().read_text().splitlines() == ['child-only']
        sender.send({'pid': os.getpid(), 'messages': log_path().read_text().splitlines()})
    finally:
        module.shutdown_async_logging(timeout=2)
        sender.close()

if __name__ == '__main__':
    parent = module.configure_async_logging(handler_factory=factory)
    root = logging.getLogger()
    root.handlers[:] = [module.AsyncQueueHandler()]
    root.setLevel(logging.INFO)
    context = multiprocessing.get_context('fork')
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=child, args=(sender,))
    try:
        root.info('parent-before')
        process.start()
        sender.close()
        assert receiver.poll(6), 'First child root log did not create a working consumer'
        child_result = receiver.recv()
        process.join(timeout=3)
        assert process.exitcode == 0
        assert child_result['pid'] != os.getpid()
        assert parent.stats()['alive'] is True
        root.info('parent-after')
        assert module.shutdown_async_logging(timeout=2) is True
        assert log_path().read_text().splitlines() == ['parent-before', 'parent-after']
        print(json.dumps({'parent': log_path().read_text().splitlines(), 'child': child_result['messages']}))
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
        receiver.close()
        sender.close()
        module.shutdown_async_logging(timeout=2)
''', tmp_path)
    assert output == {"parent": ["parent-before", "parent-after"], "child": ["child-only"]}
