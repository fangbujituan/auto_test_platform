"""Bounded run control and spawned, killable calls for blocking trusted IO.

Callables/arguments must be picklable and return all changed state explicitly.
A timeout never merely abandons a background thread.  Killing the worker cannot
undo external side effects which already happened.
"""
from __future__ import annotations

import math
import multiprocessing
import os
import threading
import time


class RunCancelled(RuntimeError):
    pass


class RunDeadlineExceeded(TimeoutError):
    pass


class OwnershipLost(RunCancelled):
    pass


class IsolatedCallError(RuntimeError):
    pass


def _watch_parent(parent_pid, stop):
    # POSIX immediately reparents an orphan even when its former parent's PID
    # could later be reused. Exit without Python finalizers to close worker FDs.
    # Trusted native extensions that hold the GIL indefinitely are outside this
    # lightweight monitor's guarantee; normal Python/HTTP/DB waits release it.
    while not stop.wait(0.05):
        if os.getppid() != parent_pid:
            os._exit(125)


def _worker(connection, fn, args, kwargs, parent_pid=None):
    stop = threading.Event()
    parent_pid = os.getppid() if parent_pid is None else parent_pid
    if os.name == 'posix':
        if os.getppid() != parent_pid:
            os._exit(125)
        threading.Thread(target=_watch_parent, args=(parent_pid, stop),
                         name='api-engine-parent-watchdog', daemon=True).start()
    try:
        try:
            connection.send((True, fn(*args, **kwargs)))
        except BaseException as exc:
            try:
                connection.send((False, exc))
            except Exception:
                connection.send((False, IsolatedCallError(type(exc).__name__)))
    finally:
        # Keep the daemon monitor alive through interpreter finalization too;
        # a plugin-created non-daemon thread must not outlive a killed host.
        connection.close()


class RunControl:
    def __init__(self, timeout=300.0, cancel_check=None, *, probe=None,
                 clock=time.monotonic, sleep=time.sleep, main_timeout=None,
                 run_id=None, poll_interval=0.05):
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Run timeout must be finite and positive")
        if main_timeout is not None and (not math.isfinite(main_timeout) or not 0 < main_timeout <= timeout):
            raise ValueError("main_timeout must be positive and within hard timeout")
        self.clock, self.sleep = clock, sleep
        self.started = clock()
        self.deadline = self.started + timeout
        self.main_deadline = self.started + (timeout if main_timeout is None else main_timeout)
        self.cancel_check, self.probe = cancel_check, probe
        self.run_id = run_id
        self.poll_interval = min(0.25, max(0.005, float(poll_interval)))
        self._cancelled = threading.Event()
        self.deadline_exceeded = False

    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def cancel(self):
        self._cancelled.set()

    def remaining(self, *, cleanup=False):
        end = self.deadline if cleanup else min(self.deadline, self.main_deadline)
        return max(0.0, end - self.clock())

    def check(self, *, cleanup=False):
        if self.probe is not None and self.probe() is False:
            raise OwnershipLost("Execution ownership was lost")
        if self.cancel_check is not None and self.cancel_check():
            self.cancel()
        if self.cancelled and not cleanup:
            raise RunCancelled("Run was cancelled")
        if self.remaining(cleanup=cleanup) <= 0:
            self.deadline_exceeded = True
            raise RunDeadlineExceeded("Run deadline was reached")

    def wait(self, seconds, *, cleanup=False):
        if isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Wait must be finite and nonnegative")
        until = self.clock() + seconds
        while True:
            self.check(cleanup=cleanup)
            left = until - self.clock()
            if left <= 0:
                return
            self.sleep(min(left, self.poll_interval, self.remaining(cleanup=cleanup)))

    def call(self, fn, *args, timeout=None, cleanup=False, **kwargs):
        self.check(cleanup=cleanup)
        if timeout is not None and (isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("Call timeout must be finite and positive")
        budget = min(self.remaining(cleanup=cleanup), timeout if timeout is not None else float("inf"))
        wall_deadline = time.monotonic() + budget
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=False)
        process = context.Process(target=_worker, args=(child, fn, args, kwargs, os.getpid()), daemon=True)
        try:
            try:
                process.start()
            except Exception as exc:
                raise IsolatedCallError("Blocking call must be spawn-picklable") from exc
            child.close()
            while True:
                self.check(cleanup=cleanup)
                left = wall_deadline - time.monotonic()
                if left <= 0:
                    raise RunDeadlineExceeded("Isolated call deadline was reached")
                if parent.poll(min(left, self.poll_interval)):
                    try:
                        ok, result = parent.recv()
                    except EOFError as exc:
                        raise IsolatedCallError("Isolated worker exited without a result") from exc
                    self.check(cleanup=cleanup)
                    if not ok:
                        raise result
                    return result
                # The child can finish between the timed poll and this liveness
                # check. Its result may now be queued; drain it on the next turn.
                if not process.is_alive() and not parent.poll():
                    raise IsolatedCallError(f"Isolated worker exited: {process.exitcode}")
        finally:
            child.close()
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join(0.2)
                if process.is_alive():
                    process.kill()
                    process.join()
                process.close()
            parent.close()
