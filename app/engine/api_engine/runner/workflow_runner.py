"""Execute structured automation nodes within the existing run/report lifecycle."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import datetime
import json
import math
from urllib.parse import quote, urlsplit

from app.config.api_scripts import script_limits
from ..results import StepResult, AssertionOutcome, ExtractOutcome, step_instance_id
from ..runtime import RunCancelled, RunDeadlineExceeded, OwnershipLost
from ..scripts import run_script, script_outputs
from ..workflow import condition, validate_sql


def _database_call(connection_config, sql, params, max_bytes):
    """A spawned, killable transaction; no live engine or connection crosses IPC."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    engine = None
    try:
        operation = validate_sql(sql)
        read_only = connection_config.get('read_only', True)
        if read_only and operation != 'SELECT': raise ValueError('Database connection is read-only')
        url = make_url(connection_config['url'])
        backend = url.get_backend_name()
        if backend not in {'sqlite', 'mysql', 'postgresql'}:
            raise ValueError('Database dialect must be sqlite, mysql or postgresql')
        connect_args = {'timeout': 5} if backend == 'sqlite' else {'connect_timeout': 5}
        if backend == 'mysql': connect_args.update(read_timeout=10, write_timeout=10)
        engine = create_engine(url, connect_args=connect_args, pool_pre_ping=False)
        with engine.connect() as connection:
            if backend == 'sqlite' and read_only:
                connection.exec_driver_sql('PRAGMA query_only = ON')
                connection.commit()
            if backend == 'mysql' and read_only:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                connection.commit()
            with connection.begin():
                if backend == 'postgresql':
                    connection.exec_driver_sql("SET LOCAL statement_timeout = '10000ms'")
                    if read_only: connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                result = connection.execute(text(sql), params)
                output = {'rows': [], 'row_count': 0, 'affected_rows': result.rowcount if not result.returns_rows else 0}
                if result.returns_rows:
                    values = result.mappings().fetchmany(501)
                    if len(values) > 500: raise ValueError('Database result exceeds 500 rows; add a SQL LIMIT')
                    output['rows'] = [dict(value) for value in values]
                    output['row_count'] = len(values)
                encoded = json.dumps(output, ensure_ascii=False, default=str, allow_nan=False)
                if len(encoded.encode()) > max_bytes: raise ValueError('Database result exceeds evidence size limit')
                return json.loads(encoded)
    except Exception as exc:
        # Driver errors can include connection strings, SQL parameters and credentials.
        # Return the error category only; secrets stay in the execution policy.
        raise RuntimeError('Database operation failed (' + type(exc).__name__ + '); check SQL, connection and result limits') from None
    finally:
        if engine is not None: engine.dispose()


class WorkflowRunner:
    def __init__(self, spec, ctx, executor, result, record, *, initial_abort=False, unavailable=False):
        self.spec, self.ctx, self.executor, self.result, self.record = spec, ctx, executor, result, record
        self.abort, self.unavailable = initial_abort, unavailable
        self.requests = {request.step_id: request for request in spec.requests}
        self.completed = {}

    def identity(self, identity, path):
        return step_instance_id(identity, self.ctx.data_row_id, self.ctx.iteration_index, self.ctx.target_id, path)

    def base_result(self, node, path):
        now = datetime.now()
        result = StepResult(name=node.get('name') or node['id'], api_id=None,
            step_index=len(self.result.steps), passed=False, request=None, response=None,
            assertions=[], extracts=[], duration=0, started_at=now, finished_at=now,
            status='passed', step_id=node['id'], instance_id=self.identity(node['id'], path),
            data_row_id=self.ctx.data_row_id, iteration_index=self.ctx.iteration_index,
            target_id=self.ctx.target_id, role='setup', step_type=node['type'], workflow_path=list(path))
        result._redactor = self.ctx.redactor
        return result

    def admit(self):
        if len(self.result.steps) >= self.spec.limits['max_instances']:
            raise ValueError('Workflow instance limit exceeded')

    def finish(self, result):
        result.finished_at = datetime.now()
        result.duration = (result.finished_at - result.started_at).total_seconds()
        result.passed = result.status == 'passed'
        self.record(result)
        if result.step_type != 'request':
            self.ctx.emit({'type': 'workflow_step_finished', 'run_id': self.ctx.run_id,
                'instance_id': result.instance_id, 'step': result.to_dict()})
        if result.error_type == 'OwnershipLost':
            self.result.lifecycle = 'interrupted'
            self.abort = True
        elif result.status == 'cancelled':
            self.result.lifecycle = 'cancelling'
            self.abort = True
        if result.step_type != 'request' and result.status in ('error', 'failed') and self.spec.fail_strategy == 'fail_fast':
            self.abort = True

    def skip_tree(self, nodes, path, reason):
        for node in nodes:
            self.admit()
            step = self.base_result(node, path)
            if node['type'] == 'request':
                request = self.requests[node['config']['request_id']]
                step.api_id, step.case_id, step.role = request.api_id, request.case_id, request.role
                step.step_id = request.step_id
                step.instance_id = self.identity(request.step_id, path)
                self.completed[request.step_id] = 'skipped'
            step.status, step.reason = 'skipped', reason
            self.finish(step)
            self.skip_tree(node.get('children', []), [*path, node['id']], reason)
            self.skip_tree(node.get('else_children', []), [*path, node['id'] + ':else'], reason)

    def run(self):
        try:
            self.walk(self.spec.workflow, [])
        except Exception as exc:
            self.abort = True
            if isinstance(exc, RunCancelled) and not isinstance(exc, OwnershipLost):
                self.result.lifecycle = 'cancelling'
            else:
                self.result.error_message = self.ctx.redactor.sanitize(type(exc).__name__ + ': ' + str(exc))
                if isinstance(exc, OwnershipLost): self.result.lifecycle = 'interrupted'
        finally:
            self.ctx.workflow_path = []
        return self.abort

    def walk(self, nodes, path):
        for node in nodes:
            self.admit()
            self.ctx.workflow_path = list(path)
            if self.abort or self.unavailable:
                self.skip_tree([node], path, 'transport_unavailable' if self.unavailable else 'fail_fast_or_run_error')
                continue
            step = self.base_result(node, path)
            config, kind = node.get('config', {}), node['type']
            children, otherwise = node.get('children', []), node.get('else_children', [])
            branch, iterations = None, None
            try:
                self.ctx.control.check()
                self.ctx.emit({'type': 'workflow_step_started', 'step_id': node['id'],
                    'step_type': kind, 'instance_id': step.instance_id, 'workflow_path': path})
                if kind == 'request':
                    request = self.requests[config['request_id']]
                    if any(self.completed.get(dep) != 'passed' for dep in request.depends_on):
                        step.status, step.reason, step.role = 'skipped', 'dependency_failed', request.role
                    else:
                        target = next(value for value in self.spec.targets if value['id'] == self.ctx.target_id)
                        url = request.url
                        if target.get('base_url') and url.startswith(('http://', 'https://')):
                            parsed = urlsplit(url)
                            url = parsed.path + ('?' + parsed.query if parsed.query else '')
                        effective = replace(request, url=url, headers={**request.headers, **target.get('headers', {})},
                            base_url=target.get('base_url', request.base_url), auth=request.auth or target.get('auth', {}),
                            max_response_bytes=min(request.max_response_bytes, self.spec.limits['max_response_bytes']))
                        step = self.executor.execute(effective, self.ctx, len(self.result.steps))
                        if step.status in ('failed', 'error'):
                            if request.on_failure == 'stop' or (request.on_failure != 'continue' and self.spec.fail_strategy == 'fail_fast'):
                                self.abort = True
                elif kind == 'if':
                    branch = condition(config, self.ctx)
                    step.output = {'matched': branch, 'branch': 'then' if branch else 'else'}
                elif kind == 'for':
                    count = self.ctx.render(config.get('count', 1))
                    if type(count) is not int or not 0 <= count <= 1000:
                        raise ValueError('For count must resolve to an integer between 0 and 1000')
                    iterations = list(range(count))
                    step.output = {'iterations': count}
                elif kind == 'foreach':
                    iterations = self.ctx.render(config.get('items', []))
                    if not isinstance(iterations, list) or len(iterations) > 1000:
                        raise ValueError('ForEach items must resolve to an array of at most 1000 items')
                    step.output = {'iterations': len(iterations)}
                elif kind == 'wait':
                    seconds = self.ctx.render(config.get('seconds', 0))
                    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 0 <= seconds <= 300:
                        raise ValueError('Wait seconds must resolve to a number between 0 and 300')
                    self.ctx.control.wait(seconds)
                    step.output = {'seconds': seconds}
                elif kind == 'script':
                    self.script(config['script'], step)
                elif kind == 'database':
                    name = config.get('output_variable', 'db_result')
                    try:
                        parameters = self.ctx.render(config.get('params', {}))
                    finally:
                        self.ctx.invalid_variables.add(name)
                    connection = self.ctx.policy.get('database_connections', {}).get(config.get('connection_id'))
                    if not connection: raise ValueError('Database connection unavailable')
                    try:
                        output = self.ctx.control.call(_database_call, connection, config['sql'],
                            parameters, min(1_000_000, self.spec.limits['max_evidence_bytes']), timeout=15)
                    except RunDeadlineExceeded:
                        self.ctx.control.check()
                        raise RuntimeError('Database operation timed out') from None
                    self.ctx.redactor.collect({name: output})
                    self.ctx.update_extracted({name: output})
                    step.output = output
                    step.extracts.append(ExtractOutcome(name=name, type='database', expression=config['connection_id'], value=output, succeeded=True))
                elif kind in ('group', 'scenario'):
                    step.output = {'children': len(children)}
            except OwnershipLost as exc:
                step.status, step.error, step.error_type = 'cancelled', str(exc), type(exc).__name__
            except RunCancelled as exc:
                step.status, step.error, step.error_type = 'cancelled', str(exc), type(exc).__name__
            except Exception as exc:
                step.status, step.error, step.error_type = 'error', str(exc), type(exc).__name__
                if isinstance(exc, RunDeadlineExceeded):
                    self.abort = True
                    self.result.error_message = str(exc)
            if kind == 'request': self.completed[config['request_id']] = step.status
            self.finish(step)
            if step.status not in ('passed', 'unverified'):
                self.skip_tree(children, [*path, node['id']], 'parent_step_failed')
                self.skip_tree(otherwise, [*path, node['id'] + ':else'], 'parent_step_failed')
                continue
            if kind == 'if':
                self.walk(children if branch else otherwise, [*path, node['id'] + (':then' if branch else ':else')])
                self.skip_tree(otherwise if branch else children, [*path, node['id'] + (':else' if branch else ':then')], 'condition_not_met')
            elif kind in ('for', 'foreach'):
                self.loop(node, iterations, path)
            elif kind in ('group', 'scenario'):
                self.walk(children, [*path, node['id']])
            if kind == 'request' and not self.abort:
                delay = self.requests[config['request_id']].delay_ms
                if delay: self.ctx.control.wait(delay / 1000)

    def loop(self, node, iterations, path):
        config = node.get('config', {})
        names = [config.get('index_variable', 'index')]
        if node['type'] == 'foreach': names.append(config.get('item_variable', 'item'))
        previous = {name: deepcopy(self.ctx._extracted[name]) for name in names if name in self.ctx._extracted}
        previous_invalid = set(self.ctx.invalid_variables) & set(names)
        try:
            if not iterations:
                self.skip_tree(node.get('children', []), [*path, node['id']], 'empty_loop')
            for index, item in enumerate(iterations):
                if self.abort:
                    self.remaining_iterations(node, path, len(iterations) - index)
                    break
                try:
                    self.ctx.control.check()
                except (RunCancelled, RunDeadlineExceeded):
                    self.remaining_iterations(node, path, len(iterations) - index)
                    raise
                values = {names[0]: index}
                if len(names) > 1: values[names[1]] = item
                self.ctx.update_extracted(values)
                self.walk(node.get('children', []), [*path, f"{node['id']}[{index}]"])
        finally:
            for name in names:
                self.ctx._extracted.pop(name, None)
                self.ctx.invalid_variables.discard(name)
            self.ctx._extracted.update(previous)
            self.ctx.invalid_variables.update(previous_invalid)

    def remaining_iterations(self, node, path, remaining):
        self.admit()
        step = self.base_result(node, [*path, node['id'] + ':remaining'])
        step.status, step.reason = 'skipped', 'loop_aborted'
        step.output = {'remaining_iterations': remaining}
        self.finish(step)

    def script(self, script, step):
        limits = self.ctx.policy.get('script_limits') or script_limits()
        produced = script_outputs(script, limits)
        try:
            output = self.ctx.control.call(run_script, script, {}, None, self.ctx.variables, limits, timeout=limits['timeout'])
        except (RunCancelled, OwnershipLost):
            self.ctx.invalid_variables.update(produced)
            raise
        except Exception as exc:
            self.ctx.invalid_variables.update(produced)
            self.ctx.control.check()
            output = {'variables': {}, 'logs': [], 'assertions': [], 'error': str(exc), 'duration_ms': 0}
        self.ctx.redactor.collect(output.get('variables', {}))
        step.assertions = [AssertionOutcome(**value) for value in output['assertions']]
        step.role = 'check' if step.assertions else 'setup'
        step.scripts = [{'phase': 'step', 'language': 'python', **{key: output[key] for key in ('logs', 'assertions', 'error', 'duration_ms')},
                        'status': 'error' if output['error'] else 'completed'}]
        step.output = {'variables': output['variables']}
        if output['error']:
            step.status, step.error, step.error_type = 'error', output['error'], 'ScriptError'
        elif any(not value.passed for value in step.assertions):
            step.status = 'failed'
        else:
            step.status = 'passed'
            self.ctx.update_extracted(output['variables'])
        if step.status != 'passed': self.ctx.invalid_variables.update(produced)
