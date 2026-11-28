"""Process-local, bounded, best-effort delivery of ordinary application logs.

Importing this module neither changes root logging nor starts a thread. Sinks
belong to the dispatcher once configured; only its consumer may flush/close
them. Required execution evidence continues through the engine's DB reporters.
"""
from __future__ import annotations

import atexit
import copy
import logging
import os
import queue
import threading
from types import SimpleNamespace


DEFAULT_CAPACITY = 2048
DEFAULT_SHUTDOWN_TIMEOUT = 2.0
_STATE_ATTRIBUTE = '_atp_async_logging_state'


def _own_handlers(handlers):
    # logging.shutdown acquires every registered handler lock, without a timeout.
    # Our sinks may be blocked in emit; give their cleanup solely to the daemon
    # consumer so the process's ordinary atexit cannot undo bounded shutdown.
    with logging._lock:
        owned = {id(handler) for handler in handlers}
        logging._handlerList[:] = [ref for ref in logging._handlerList
                                  if id(ref()) not in owned]


def _prepare(record):
    value = copy.copy(record)
    value.message = record.getMessage()
    value.msg, value.args = value.message, None
    if value.exc_info and not value.exc_text:
        value.exc_text = logging.Formatter().formatException(value.exc_info)
    value.exc_info = None  # Never retain application traceback frames in the queue.
    return value


class AsyncLogDispatcher:
    """One bounded queue and one daemon consumer; enqueue never calls a sink."""

    def __init__(self, handlers, *, capacity=DEFAULT_CAPACITY):
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError('Log queue capacity must be a positive integer')
        self.pid = os.getpid()
        self.capacity = capacity
        self._queue = queue.Queue(maxsize=capacity)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._accepting = True
        self._dropped = self._pending_drops = self._errors = 0
        self._handlers = tuple(handlers)
        self._retired = []
        _own_handlers(self._handlers)
        self._thread = threading.Thread(target=self._consume, name=f'atp-log-writer-{self.pid}', daemon=True)
        self._thread.start()

    def enqueue(self, record):
        if self.pid != os.getpid():
            return False  # An inherited dispatcher never owns the child's queue.
        try:
            value = _prepare(record)
        except Exception:
            with self._lock:
                self._errors += 1
            return False
        with self._lock:
            if not self._accepting:
                self._dropped += 1
                return False
            try:
                self._queue.put_nowait(value)
            except queue.Full:
                self._dropped += 1
                self._pending_drops += 1
                return False
        return True

    def replace_handlers(self, handlers):
        """Upgrade the lazy console sink without starting a second consumer."""
        handlers = tuple(handlers)
        _own_handlers(handlers)
        with self._lock:
            retained = {id(handler) for handler in handlers}
            self._retired.extend(handler for handler in self._handlers if id(handler) not in retained)
            self._handlers = handlers

    def _deliver(self, record):
        with self._lock:
            handlers = self._handlers
        for handler in handlers:
            try:
                if record.levelno >= handler.level:
                    handler.handle(record)
            except Exception:
                # Do not recursively log a broken sink or expose its raw error.
                with self._lock:
                    self._errors += 1

    def _report_drops(self):
        with self._lock:
            count, total = self._pending_drops, self._dropped
            self._pending_drops = 0
        if count:
            record = logging.LogRecord('app.async_logging', logging.WARNING, __file__, 0,
                'Async log queue full: dropped %d ordinary log records (total %d)', (count, total), None)
            record.dropped_count, record.dropped_total = count, total
            self._deliver(record)

    def _close_handlers(self, handlers):
        for handler in handlers:
            for operation in (handler.flush, handler.close):
                try:
                    operation()
                except Exception:
                    with self._lock:
                        self._errors += 1

    def _close_retired(self):
        with self._lock:
            retired, self._retired = self._retired, []
        self._close_handlers(retired)

    def _consume(self):
        try:
            while not (self._stop.is_set() and self._queue.empty()):
                try:
                    record = self._queue.get(timeout=0.05)
                except queue.Empty:
                    self._close_retired()
                    continue
                try:
                    self._deliver(record)
                    self._report_drops()
                    self._close_retired()
                finally:
                    self._queue.task_done()
            self._report_drops()
        finally:
            with self._lock:
                self._accepting = False
            self._close_retired()
            self._close_handlers(self._handlers)

    def stop(self, timeout=DEFAULT_SHUTDOWN_TIMEOUT):
        if self.pid != os.getpid():
            return True
        with self._lock:
            self._accepting = False
        self._stop.set()  # Works even with a full queue; no blocking sentinel put.
        if threading.current_thread() is not self._thread:
            self._thread.join(max(0.0, timeout))
        return not self._thread.is_alive()

    def stats(self):
        with self._lock:
            return {'pid': self.pid, 'alive': self._thread.is_alive(),
                    'accepting': self._accepting, 'capacity': self.capacity,
                    'queued': self._queue.qsize(), 'dropped': self._dropped, 'errors': self._errors}


def _state():
    # Store state outside this module so importlib.reload cannot duplicate a
    # consumer. Check PID before taking any lock inherited from a fork.
    current = getattr(logging, _STATE_ATTRIBUTE, None)
    if current is None or current.pid != os.getpid():
        # logging itself resets this lock after fork. Double-check under it so
        # simultaneous first producers cannot create competing state/consumers.
        with logging._lock:
            current = getattr(logging, _STATE_ATTRIBUTE, None)
            if current is None or current.pid != os.getpid():
                current = SimpleNamespace(pid=os.getpid(), lock=threading.RLock(), dispatcher=None,
                                          explicit=False, closed=False,
                                          factory=getattr(current, 'factory', None),
                                          capacity=getattr(current, 'capacity', DEFAULT_CAPACITY))
                setattr(logging, _STATE_ATTRIBUTE, current)
                if not getattr(logging, '_atp_async_logging_exit_registered', False):
                    atexit.register(shutdown_async_logging)
                    logging._atp_async_logging_exit_registered = True
    return current


def _default_handlers():
    # Pure engine/CLI callers get a console sink without importing web config.
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    return [handler]


def configure_async_logging(handlers=None, *, capacity=DEFAULT_CAPACITY, handler_factory=None):
    """Configure once per process; explicit reconfiguration may reopen a stopped queue.

    A factory is retained across fork so WSGI children open their own file sinks.
    When already configured, no factory is called and no new consumer is started.
    """
    state = _state()
    with state.lock:
        existing = state.dispatcher
        if existing is not None and existing.stats()['alive']:
            if not existing.stats()['accepting']:
                raise RuntimeError('Previous log consumer is still draining; cannot start another')
            if not state.explicit:
                existing.replace_handlers(handlers if handlers is not None else (handler_factory or _default_handlers)())
                state.explicit, state.factory = True, handler_factory
            return existing
        sinks = handlers if handlers is not None else (handler_factory or _default_handlers)()
        state.dispatcher = AsyncLogDispatcher(sinks, capacity=capacity)
        state.explicit, state.closed = True, False
        state.factory, state.capacity = handler_factory, capacity
        return state.dispatcher


def enqueue_record(record):
    state = _state()
    with state.lock:
        if state.closed:
            return False
        if state.dispatcher is None:
            state.dispatcher = AsyncLogDispatcher((state.factory or _default_handlers)(), capacity=state.capacity)
            state.explicit = state.factory is not None
        dispatcher = state.dispatcher
    return dispatcher.enqueue(record)


def enqueue_log(name, level, message, *args):
    return enqueue_record(logging.LogRecord(name, level, '', 0, message, args, None))


class AsyncQueueHandler(logging.Handler):
    """Root logging adapter; unlike sinks, safe for logging.shutdown to close."""

    _atp_async_queue_handler = True

    def emit(self, record):
        enqueue_record(record)


def shutdown_async_logging(timeout=DEFAULT_SHUTDOWN_TIMEOUT):
    state = getattr(logging, _STATE_ATTRIBUTE, None)
    if state is None or state.pid != os.getpid():
        return True
    with state.lock:
        state.closed = True
        dispatcher = state.dispatcher
    return dispatcher.stop(timeout) if dispatcher is not None else True


def get_async_logging_stats():
    state = getattr(logging, _STATE_ATTRIBUTE, None)
    if state is None or state.pid != os.getpid() or state.dispatcher is None:
        return {'pid': os.getpid(), 'alive': False, 'accepting': False,
                'capacity': DEFAULT_CAPACITY, 'queued': 0, 'dropped': 0, 'errors': 0}
    return state.dispatcher.stats()
