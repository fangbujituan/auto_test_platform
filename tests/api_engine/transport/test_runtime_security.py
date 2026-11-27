from __future__ import annotations

from dataclasses import dataclass
import base64
import json
from pathlib import Path
import time
from urllib.parse import quote

import pytest

from app.engine.api_engine.runtime import RunControl, RunCancelled, RunDeadlineExceeded, OwnershipLost, IsolatedCallError
from app.engine.api_engine.security import MASK, Redactor, normalize_origin, ensure_allowed_origin


def delayed_effect(started, effect, seconds):
    Path(started).write_text('started')
    time.sleep(seconds)
    Path(effect).write_text('completed')
    return 'done'


def identity(value):
    return value


def test_spawn_call_result_and_unpicklable_are_explicit():
    assert RunControl(timeout=5).call(identity, {'ok': True}) == {'ok': True}
    with pytest.raises(IsolatedCallError, match='picklable'):
        RunControl(timeout=5).call(lambda: None)


@pytest.mark.parametrize('mode,expected', [('cancel', RunCancelled), ('ownership', OwnershipLost)])
def test_cancel_and_lost_owner_kill_running_worker(tmp_path, mode, expected):
    started, effect = tmp_path / 'started', tmp_path / 'effect'
    control = RunControl(timeout=5,
        cancel_check=(lambda: started.exists()) if mode == 'cancel' else None,
        probe=(lambda: not started.exists()) if mode == 'ownership' else None)
    with pytest.raises(expected):
        control.call(delayed_effect, str(started), str(effect), .4)
    assert started.exists()
    time.sleep(.5)
    assert not effect.exists(), 'The worker must not continue after cancellation/ownership loss'


def test_blocking_call_deadline_terminates_worker(tmp_path):
    started, effect = tmp_path / 'started', tmp_path / 'effect'
    begin = time.monotonic()
    with pytest.raises(RunDeadlineExceeded):
        RunControl(timeout=8).call(delayed_effect, str(started), str(effect), 1.5, timeout=.8)
    assert time.monotonic() - begin < 1.3
    time.sleep(1.6)
    assert not effect.exists()


def test_cleanup_ignores_cancel_but_never_ownership_or_hard_deadline():
    control = RunControl(timeout=5)
    control.cancel()
    control.check(cleanup=True)
    with pytest.raises(RunCancelled): control.check()
    control.probe = lambda: False
    with pytest.raises(OwnershipLost): control.check(cleanup=True)


def test_redaction_covers_structured_encoded_errors_bytes_and_explicit_paths():
    secret = 'a+b /密码'
    redactor = Redactor([secret], paths=['payload.private', '/rows/*/value'])
    raw = {'Authorization': 'Bearer unknown', 'payload': {'private': 'sensitive', 'public': secret},
           'rows': [{'value': 42}], 'url': 'https://example.test/?x=' + quote(secret, safe=''),
           'encoded': base64.b64encode(secret.encode()).decode(), 'escaped': json.dumps(secret)[1:-1],
           'error': ValueError('password=other-secret&token=another'), 'bytes': secret.encode()}
    result = redactor.sanitize(raw)
    text = json.dumps(result, ensure_ascii=False)
    assert secret not in text and 'other-secret' not in text and 'another' not in text
    assert result['Authorization'] == MASK and result['payload']['private'] == MASK
    assert result['rows'][0]['value'] == MASK and result['bytes'] == MASK
    assert raw['payload']['private'] == 'sensitive', 'Redaction must not mutate raw execution inputs'


def test_redaction_shared_dataclasses_are_not_misreported_as_cycles():
    @dataclass
    class Value:
        public: str
    item = Value('ok')
    assert Redactor().sanitize([item, item]) == [{'public': 'ok'}, {'public': 'ok'}]
    circular = []
    circular.append(circular)
    assert Redactor().sanitize(circular) == ['<circular>']


def test_origin_normalization_is_scheme_host_and_port_exact():
    assert normalize_origin('https://EXAMPLE.test./a') == ('https', 'example.test', 443)
    ensure_allowed_origin('https://example.test:443/b', ['https://example.test'])
    with pytest.raises(PermissionError): ensure_allowed_origin('http://example.test', ['https://example.test'])
    with pytest.raises(ValueError): normalize_origin('https://user:pass@example.test')


def test_collect_input_paths_masks_derived_output_in_other_shapes():
    redactor = Redactor(paths=['requests.*.body.sensitive'])
    redactor.collect({'requests': [{'body': {'sensitive': 'input-private-value'}}]})
    result = redactor.sanitize({'steps': [{'response': {'body': 'echo: input-private-value'}}],
                              'events': ['input-private-value']})
    assert 'input-private-value' not in json.dumps(result)


def test_collect_sensitive_fields_masks_echoes_and_keeps_credential_refs():
    redactor = Redactor()
    redactor.collect({'headers': {'Authorization': 'Bearer raw-token',
                                  'Cookie': 'sid=session-private; Path=/'},
                      'credentials': {'service': 'credential-private'}, 'credential_ref': 'service'})
    result = redactor.sanitize({'echo': 'raw-token session-private credential-private', 'credential_ref': 'service'})
    assert result['echo'] == '<redacted> <redacted> <redacted>'
    assert result['credential_ref'] == 'service'


def test_secret_discovery_happens_before_earlier_sibling_output():
    result = Redactor().sanitize({'echo': 'same-private-value', 'password': 'same-private-value'})
    assert result['echo'] == MASK and result['password'] == MASK


def test_posix_worker_exits_when_host_is_sigkilled(tmp_path):
    import os
    import signal
    import subprocess
    import sys
    if os.name != 'posix':
        pytest.skip('This acceptance covers the POSIX parent-death contract')
    script, marker, late = tmp_path / 'host.py', tmp_path / 'worker.pid', tmp_path / 'late'
    script.write_text('''from pathlib import Path
import os
import time
from app.engine.api_engine.runtime import RunControl

def blocked(marker, late):
    Path(marker).write_text(str(os.getpid()))
    time.sleep(5)
    Path(late).write_text('orphan continued')

if __name__ == '__main__':
    import sys
    RunControl(timeout=60).call(blocked, sys.argv[1], sys.argv[2])
''')
    root = Path(__file__).resolve().parents[3]
    host = subprocess.Popen([sys.executable, str(script), str(marker), str(late)],
        cwd=root, env={'PATH': os.environ.get('PATH', ''), 'PYTHONPATH': str(root), 'PYTHONNOUSERSITE': '1'},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    worker_pid = None
    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if marker.exists() and marker.read_text().strip():
                worker_pid = int(marker.read_text())
                break
            if host.poll() is not None:
                stdout, stderr = host.communicate(timeout=1)
                pytest.fail('Temporary host exited before the blocking call: ' + stdout + stderr)
            time.sleep(.02)
        assert worker_pid is not None, 'The test must kill a host with a running worker'
        host.kill()
        host.wait(timeout=3)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                os.kill(worker_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.02)
        else:
            pytest.fail('Worker remained alive after its host was SIGKILLed')
        assert not late.exists()
    finally:
        if host.poll() is None:
            host.kill()
        host.wait(timeout=3)
        if worker_pid is not None:
            try:
                os.kill(worker_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        host.communicate(timeout=3)


@pytest.mark.parametrize('worker_success', [True, False])
def test_worker_result_arriving_between_poll_and_exit_check_is_not_lost(monkeypatch, worker_success):
    """Deterministic schedule for the poll(false) -> send -> exit race."""
    from app.engine.api_engine import runtime

    class Receiver:
        frame = None
        reads = 0
        def poll(self, timeout=0):
            return self.frame is not None
        def recv(self):
            self.reads += 1
            assert self.frame is not None
            return self.frame
        def close(self): pass

    class Sender:
        def close(self): pass

    receiver = Receiver()
    expected = {'close': 'completed'} if worker_success else ValueError('original worker error')

    class Process:
        pid = None
        exitcode = 0
        finished = False
        def start(self): self.pid = 123
        def is_alive(self):
            if not self.finished:
                # The first timed poll has observed no data. The child now
                # sends its envelope and exits before the parent's liveness
                # result, reproducing the interleaving without timing luck.
                receiver.frame = (worker_success, expected)
                self.finished = True
            return False
        def join(self, timeout=None): pass
        def close(self): pass

    process = Process()

    class Context:
        def Pipe(self, duplex=False): return receiver, Sender()
        def Process(self, **kwargs): return process

    monkeypatch.setattr(runtime.multiprocessing, 'get_context', lambda method: Context())
    if worker_success:
        assert RunControl(timeout=5).call(identity, None) == expected
    else:
        with pytest.raises(ValueError, match='original worker error'):
            RunControl(timeout=5).call(identity, None)
    assert receiver.reads == 1
