"""Offline engine overhead comparison using an unmodified Git baseline.

Uses fake transport only; never creates a Flask application or sends HTTP/SQL.
Results measure orchestration and reporting, not business service throughput.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import tracemalloc


class BenchmarkTransport:
    def send(self, spec):
        from app.engine.api_engine.results import RequestRecord, ResponseRecord
        return (RequestRecord(spec.method, spec.url, {}, {}, None, 'json'),
                ResponseRecord(200, 'OK', {}, {'value': 1}, '{"value":1}', 11, 'utf-8', 0), None, None)

    def close(self):
        pass


class BenchmarkReporter:
    required = True

    def on_collection_started(self, spec, ctx):
        pass

    def on_step_completed(self, result, ctx):
        pass

    def on_collection_finished(self, result, ctx):
        pass


def measure(version, samples, with_reporter):
    import logging
    logging.disable(logging.CRITICAL)
    from app.engine.api_engine import ApiEngine
    from app.engine.api_engine.context import ExecutionContext
    from app.engine.api_engine.runner.sequence_runner import SequenceRunner
    from app.engine.api_engine.specs import AssertionRule, CollectionSpec, RequestSpec

    reporters = [BenchmarkReporter()] if with_reporter else []
    engine = ApiEngine(http_client=BenchmarkTransport(), default_reporters=reporters)
    requests = [{'method': 'GET', 'url': 'https://offline.invalid/value',
                 'assertions': [{'type': 'status_code', 'config': {'expected': 200}}]} for _ in range(3)]

    def execute():
        if version == 'current':
            result = engine.run({'requests': requests})
            assert result.gate == 'passed', result.to_dict()
        else:
            spec = CollectionSpec(name='benchmark', project_id=0, environment_id=None,
                requests=[RequestSpec(name=f'step-{i}', method='GET', url=item['url'],
                    assertions=[AssertionRule(type='status_code', config={'expected': 200})])
                    for i, item in enumerate(requests)])
            result = SequenceRunner(http_client=BenchmarkTransport(), reporters=reporters).run(
                spec, ExecutionContext(project_id=0))
            assert result.passed == 3, result.to_dict()
        return result

    execute()  # Warm imports before measuring execution overhead.
    timings, sizes = [], []
    tracemalloc.start()
    for _ in range(samples):
        started = time.perf_counter()
        result = execute()
        timings.append(time.perf_counter() - started)
        sizes.append(len(json.dumps(result.to_dict(), default=str).encode()))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(timings)
    rss_divisor = 1024 * 1024 if sys.platform == 'darwin' else 1024
    return {'version': version, 'reporter': with_reporter, 'samples': samples, 'steps_per_run': 3,
            'p50_ms': round(statistics.median(timings) * 1000, 3),
            'p95_ms': round(ordered[math.ceil(samples * 0.95)-1] * 1000, 3),
            'logical_steps_per_second': round(samples * 3 / sum(timings), 3),
            'parent_tracemalloc_peak_mib': round(peak / 1024 / 1024, 3),
            'parent_peak_rss_mib': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / rss_divisor, 3),
            'child_peak_rss_mib': round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / rss_divisor, 3),
            'mean_result_json_bytes': round(statistics.mean(sizes)), 'raw_seconds': timings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-ref', default='8ce22aa')
    parser.add_argument('--samples', type=int, default=10)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', choices=['baseline', 'current'])
    parser.add_argument('--reporter', action='store_true')
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('samples must be positive')
    if args.child:
        print(json.dumps(measure(args.child, args.samples, args.reporter)))
        return
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='atp-engine-baseline-') as directory:
        baseline = Path(directory)
        archive = subprocess.check_output(['git', 'archive', '--format=tar', args.baseline_ref], cwd=root)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(baseline, filter='data')
        # Prevent the old eager dotenv loader from reading any ancestor .env.
        (baseline / '.env').write_text('')
        results = []
        for version, source in [('baseline', baseline), ('current', root)]:
            for reporter in [False, True]:
                environment = {'PATH': os.environ.get('PATH', ''), 'PYTHONPATH': str(source),
                               'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
                command = [sys.executable, str(Path(__file__).resolve()), '--child', version,
                           '--samples', str(args.samples)] + (['--reporter'] if reporter else [])
                completed = subprocess.run(command, cwd=source, env=environment, text=True,
                                           capture_output=True, timeout=300)
                if completed.returncode:
                    raise RuntimeError(f'{version} benchmark failed: {completed.stderr[-2000:]}')
                results.append(json.loads(completed.stdout.strip().splitlines()[-1]))
                print(json.dumps(results[-1]), flush=True)
        report = {'baseline_ref': args.baseline_ref, 'python': platform.python_version(),
                  'platform': platform.platform(), 'scope': 'offline fake transport, sequential three-step runs',
                  'results': results}
        if args.output:
            args.output.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
