"""Reporter startup must not load the HTTP engine just to emit a log."""
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize('module', [
    'app.engine.api_engine.runtime',
    'app.engine.api_engine.reporters._worker',
])
def test_worker_import_does_not_load_http_validation_or_database(module):
    probe = subprocess.run([sys.executable, '-c', '''
import importlib, json, sys
importlib.import_module(sys.argv[1])
print(json.dumps([name for name in ('app.engine.api_engine.engine', 'requests',
                                  'jsonschema', 'flask', 'sqlalchemy') if name in sys.modules]))
''', module], cwd=ROOT, check=True, capture_output=True, text=True, timeout=10)
    assert json.loads(probe.stdout) == []


def test_public_facade_exports_still_register_builtins_and_share_the_singleton():
    probe = subprocess.run([sys.executable, '-c', '''
import app.engine.api_engine as package
from app.engine.api_engine import ApiEngine, get_api_engine, reset_api_engine
from app.engine.api_engine.assertions.base import AssertionRegistry
from app.engine.api_engine.extractors.base import ExtractorRegistry
assert 'ApiEngine' in dir(package)
assert package.ApiEngine is ApiEngine
assert isinstance(get_api_engine(), ApiEngine)
assert get_api_engine() is get_api_engine()
original = get_api_engine()
reset_api_engine()
assert get_api_engine() is not original
assert AssertionRegistry.get('status_code') is not None
assert ExtractorRegistry.get('json_path') is not None
try:
    package.not_an_engine_export
except AttributeError:
    pass
else:
    raise AssertionError('Unknown exports must raise AttributeError')
'''], cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert probe.returncode == 0, probe.stderr


def test_spawned_logging_callback_stays_lightweight(tmp_path):
    probe_file = tmp_path / 'probe.py'
    probe_file.write_text('''
class InspectReporter:
    def on_collection_started(self, payload, context):
        import sys
        self.loaded = [name for name in ('app.engine.api_engine.engine', 'requests',
                       'jsonschema', 'flask', 'sqlalchemy') if name in sys.modules]

if __name__ == '__main__':
    import json
    import multiprocessing
    from types import SimpleNamespace
    from app.engine.api_engine.runtime import RunControl
    from app.engine.api_engine.reporters._worker import _invoke_reporter
    from app.engine.api_engine.specs import CollectionSpec
    state = RunControl(timeout=10).call(_invoke_reporter, InspectReporter(),
        'on_collection_started', CollectionSpec(name='probe', project_id=0, environment_id=None, requests=[]),
        SimpleNamespace(), None)
    print(json.dumps({'loaded': state['loaded'], 'children': len(multiprocessing.active_children())}))
''')
    import os
    environment = dict(os.environ, PYTHONPATH=str(ROOT))
    probe = subprocess.run([sys.executable, str(probe_file)], cwd=ROOT, env=environment,
                           capture_output=True, text=True, timeout=15)
    assert probe.returncode == 0, probe.stderr
    assert json.loads(probe.stdout) == {'loaded': [], 'children': 0}
