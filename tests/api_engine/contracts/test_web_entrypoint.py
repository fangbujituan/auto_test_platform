"""Real run.py/spawn startup with a fake web host and no deployment database."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture
def entrypoint_environment(tmp_path):
    project = Path(__file__).resolve().parents[3]
    events = tmp_path / 'startup.jsonl'
    # Intercept only the two web entrypoint imports. The engine/runtime, Python
    # multiprocessing implementation and actual run.py remain unmodified.
    (tmp_path / 'sitecustomize.py').write_text('''
import importlib.abc
import importlib.util
from pathlib import Path
import socket
import sys

class FakeWebHost(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        replacements = {'app.flask_app': 'fake_flask_app.py',
                        'app.utils.http_logging': 'fake_http_logging.py'}
        if fullname in replacements:
            return importlib.util.spec_from_file_location(fullname, Path(__file__).with_name(replacements[fullname]))
        if fullname.split('.')[0] in {'flask', 'sqlalchemy', 'flask_sqlalchemy', 'pymysql', 'sqlite3', 'dotenv'}:
            raise AssertionError('The startup fixture must not load the real web/database host')

def no_network(*args, **kwargs):
    raise AssertionError('The startup fixture must not access the network')

sys.meta_path.insert(0, FakeWebHost())
socket.socket.connect = no_network
socket.socket.connect_ex = no_network
''')
    (tmp_path / 'fake_flask_app.py').write_text('''
import json
import os

def record(kind, **values):
    with open(os.environ['ATP_ENTRYPOINT_EVENTS'], 'a', encoding='utf-8') as stream:
        stream.write(json.dumps({'kind': kind, 'pid': os.getpid(), **values}) + '\\n')

record('web_import')

class FakeFlask:
    def __call__(self, environ, start_response):
        start_response('200 OK', [('Content-Type', 'text/plain')])
        return [b'fake-web-host']

    def run(self, *, host, port, debug, request_handler):
        record('web_run', host=host, port=port, debug=debug, handler=request_handler.__name__)
        from app.engine.api_engine.runtime import RunControl
        import multiprocessing
        children = [RunControl(timeout=8).call(os.getpid) for _ in range(2)]
        assert all(pid != os.getpid() for pid in children)
        assert not multiprocessing.active_children()
        record('isolated_calls_finished', children=children)

def create_app():
    record('create_app')
    record('start_services')
    return FakeFlask()
''')
    (tmp_path / 'fake_http_logging.py').write_text('class SafeRequestHandler: pass\n')
    environment = {
        'PATH': os.environ.get('PATH', ''),
        'PYTHONPATH': os.pathsep.join([str(tmp_path), str(project)]),
        'PYTHONNOUSERSITE': '1',
        'PYTHONDONTWRITEBYTECODE': '1',
        'FLASK_ENV': 'production',
        'ATP_ENTRYPOINT_EVENTS': str(events),
    }
    return project, events, environment


def test_python_run_initializes_web_once_and_spawn_does_not(entrypoint_environment, tmp_path):
    project, events, environment = entrypoint_environment
    completed = subprocess.run([sys.executable, str(project / 'run.py')], cwd=tmp_path,
                               env=environment, capture_output=True, text=True, timeout=25)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    records = [json.loads(line) for line in events.read_text().splitlines()]
    assert [record['kind'] for record in records] == [
        'web_import', 'create_app', 'start_services', 'web_run', 'isolated_calls_finished']
    assert len({record['pid'] for record in records}) == 1
    served = next(record for record in records if record['kind'] == 'web_run')
    assert (served['host'], served['port'], served['debug'], served['handler']) == (
        '0.0.0.0', 12048, False, 'SafeRequestHandler')
    isolated = records[-1]
    assert len(isolated['children']) == 2
    assert all(pid != isolated['pid'] for pid in isolated['children'])


def test_wsgi_run_app_import_still_initializes_application(entrypoint_environment, tmp_path):
    _, events, environment = entrypoint_environment
    completed = subprocess.run([sys.executable, '-c', '''
import run
assert callable(run.app)
statuses = []
assert run.app({}, lambda status, headers: statuses.append(status)) == [b'fake-web-host']
assert statuses == ['200 OK']
'''], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=10)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    records = [json.loads(line) for line in events.read_text().splitlines()]
    assert [record['kind'] for record in records] == ['web_import', 'create_app', 'start_services']
    assert len({record['pid'] for record in records}) == 1
