"""Real root/file/console integration in isolated processes, with temporary sinks."""
from app.tests.test_async_logging import run_probe


PRELUDE = '''
import importlib, io, json, logging, sys, threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from app.utils.async_logging import get_async_logging_stats, shutdown_async_logging

output = sys.stdout
console = io.StringIO()
sys.stdout = console
log_path = Path(sys.argv[1])
created, emit_threads = [], []
entered, release = threading.Event(), threading.Event()
block_sink = False
OriginalFileHandler = logging.FileHandler

class TemporaryFileHandler(OriginalFileHandler):
    def __init__(self, filename, *args, **kwargs):
        super().__init__(log_path, *args, **kwargs)
        created.append(self)

    def emit(self, record):
        emit_threads.append(threading.current_thread().name)
        if block_sink:
            entered.set()
            assert release.wait(5), "Test must release the file sink"
        super().emit(record)

logging.FileHandler = TemporaryFileHandler
from app.utils import logger_config as config
root = logging.getLogger()
'''


def test_root_and_console_reporter_share_background_file_and_stdout(tmp_path):
    result = run_probe(tmp_path, PRELUDE + '''
from types import SimpleNamespace
from app.engine.api_engine.reporters.console_reporter import ConsoleReporter

assert not log_path.exists(), "File must open lazily in the consumer"
block_sink = True
logger = logging.getLogger('integration')
logger.info('root %s', 'message')
assert entered.wait(2)
# The sink remains blocked while both logging APIs return to the caller.
ConsoleReporter().on_collection_started(
    SimpleNamespace(name='synthetic', requests=[], fail_strategy='continue',
                    project_id=1, environment_id=2),
    SimpleNamespace(run_id='test-run'))
try:
    raise ValueError('synthetic exception')
except ValueError:
    logger.exception('exception evidence')
logger.debug('filtered debug message')
release.set()
assert shutdown_async_logging(timeout=2)
text = log_path.read_text()
assert text == console.getvalue()
assert text.count('root message') == 1
assert text.count('开始执行') == 1
assert 'integration - ERROR - exception evidence' in text
assert 'Traceback (most recent call last)' in text
assert 'ValueError: synthetic exception' in text
assert 'filtered debug message' not in text
assert all(name.startswith('atp-log-writer-') for name in emit_threads)
assert len(created) == 1
assert get_async_logging_stats()['errors'] == 0
output.write(json.dumps({'records': len(emit_threads), 'drained': True}))
''', tmp_path / 'integration.log')
    assert result == {'records': 3, 'drained': True}


def test_concurrent_setup_reload_and_restart_do_not_duplicate_logs(tmp_path):
    result = run_probe(tmp_path, PRELUDE + '''
# Exercise first root-handler installation concurrently, while retaining the
# already-created dispatcher. No producer is active during handler removal.
for handler in root.handlers[:]:
    root.removeHandler(handler)
    handler.close()
gate = threading.Barrier(8)
def setup(index):
    gate.wait(timeout=3)
    for _ in range(20):
        config.setup_logging()
    logging.getLogger('setup').info('producer-%s', index)

with ThreadPoolExecutor(max_workers=8) as pool:
    list(pool.map(setup, range(8)))
thread = next(t for t in threading.enumerate() if t.name.startswith('atp-log-writer-'))
for _ in range(3):
    config = importlib.reload(config)
    config.setup_logging()
assert len(created) == 1
assert [t for t in threading.enumerate() if t.name.startswith('atp-log-writer-')] == [thread]
assert len(root.handlers) == 1
assert shutdown_async_logging(timeout=2)
text = log_path.read_text()
for index in range(8):
    assert text.count('producer-%s' % index) == 1

logging.getLogger('setup').info('rejected-after-stop')
config.setup_logging()
logging.getLogger('setup').info('accepted-after-restart')
assert shutdown_async_logging(timeout=2)
text = log_path.read_text()
assert 'rejected-after-stop' not in text
assert text.count('accepted-after-restart') == 1
assert len(created) == 2 and len(root.handlers) == 1
assert not any(t.name.startswith('atp-log-writer-') for t in threading.enumerate())
assert all(sink.stream is None for sink in created)
output.write(json.dumps({'producers': 8, 'restarted': True}))
''', tmp_path / 'lifecycle.log')
    assert result == {'producers': 8, 'restarted': True}
