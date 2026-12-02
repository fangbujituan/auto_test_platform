"""Bounded sequential scheduler with explicit outcomes and reporter acknowledgements."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import fields, is_dataclass, replace
from datetime import date, datetime
from types import SimpleNamespace
from urllib.parse import quote, urlsplit

from ..contracts import rows, digest
from ..results import CollectionResult, StepResult, aggregate
from ..assertions.base import AssertionRegistry
from ..extractors.base import ExtractorRegistry
from ..runtime import RunCancelled, RunDeadlineExceeded, OwnershipLost
from ..reporters._worker import _invoke_reporter
from ..reporters.console_reporter import ConsoleReporter, _ASYNC_CONSOLE_CALLBACKS
from ..http.custom import (transport_state, apply_transport_state, restore_transport,
                           clone_custom_transport, close_custom_transport)
from .step_executor import StepExecutor


class RequiredReportError(RuntimeError):
    pass


def _redacted(value, redactor):
    if isinstance(value, (date, datetime)):
        return value
    if is_dataclass(value):
        return replace(value, **{f.name:_redacted(getattr(value,f.name),redactor) for f in fields(value)})
    if isinstance(value, list): return [_redacted(v,redactor) for v in value]
    return redactor.sanitize(value)


class SequenceRunner:
    def __init__(self, *, http_client=None, strategy=None, reporters=None):
        self._http = http_client
        self._reporters = list(reporters or [])

    def run(self, spec, ctx):
        from ..security import Redactor
        from ..http.client import HttpClient
        started = datetime.now()
        ctx.redactor = ctx.redactor or Redactor(secrets=ctx.secrets, paths=spec.sensitive_paths)
        ctx.redactor.collect(spec.to_dict())
        ctx.redactor.collect(ctx.variables)
        ctx.redactor.collect({'credentials':ctx.policy.get('credentials', {})})
        ctx.allow_missing_variables = spec.mode == 'debug' and spec.allow_missing_variables
        ctx.assertions = dict(AssertionRegistry.snapshot())
        ctx.extractors = dict(ExtractorRegistry.snapshot())
        result = CollectionResult(run_id=ctx.run_id,name=spec.name,project_id=ctx.project_id,
            environment_id=ctx.environment_id,started_at=started,finished_at=started,duration=0,
            total=0,passed=0,failed=0,error=0,skipped=0,fail_strategy=spec.fail_strategy,steps=[],
            effective_mode=spec.mode, lifecycle='running',spec_digest=digest(spec),
            plugins={kind:[{'name':name,'version':plugin.version,
                            'parameter_schema':deepcopy(plugin.parameter_schema),
                            'required_capabilities':list(plugin.required_capabilities)}
                           for name,plugin in sorted(registry.items())]
                     for kind,registry in [('assertions',ctx.assertions),('extractors',ctx.extractors)]})
        result._redactor = ctx.redactor
        report_ctx = SimpleNamespace(run_id=ctx.run_id, project_id=ctx.project_id,
            environment_id=ctx.environment_id, started_at=started, variables={}, warnings=[])
        flask_config = None
        # Only persistence adapters opt into Flask; sibling reporters stay pure.
        if any(getattr(r, 'requires_flask_context', False) for r in self._reporters):
            from flask import current_app, has_app_context
            if has_app_context():
                flask_config = {k:current_app.config[k] for k in
                    ('SQLALCHEMY_DATABASE_URI','SQLALCHEMY_ENGINE_OPTIONS','SQLALCHEMY_TRACK_MODIFICATIONS')
                    if k in current_app.config}
        report_failures, required_failed = [], False
        events_size = 0

        def fire(hook, payload, *, fatal=True):
            nonlocal required_failed
            for reporter in self._reporters:
                callback = getattr(reporter, hook, None)
                if callback is None: continue
                # Match the function, not the hook name, so subclass overrides
                # still execute even when their inherited implementation is a no-op.
                if getattr(callback, '__func__', callback) in getattr(reporter, '_noop_reporter_hooks', ()):
                    continue
                try:
                    safe_payload = _redacted(payload,ctx.redactor)
                    if (type(reporter) is ConsoleReporter
                            and hook in _ASYNC_CONSOLE_CALLBACKS
                            and getattr(callback, '__func__', None) is _ASYNC_CONSOLE_CALLBACKS[hook]):
                        # Only these unmodified built-ins perform bounded,
                        # nonblocking enqueueing; logging handlers run elsewhere.
                        ctx.control.check(cleanup=True)
                        callback(safe_payload, report_ctx)
                        ctx.control.check(cleanup=True)
                    elif getattr(reporter, 'bounded_host', False):
                        # Host sinks isolate their own connection using this same hard budget.
                        host_ctx = SimpleNamespace(**vars(report_ctx), control=ctx.control)
                        callback(safe_payload, host_ctx)
                    else:
                        state = ctx.control.call(_invoke_reporter, reporter, hook, safe_payload, report_ctx,
                            flask_config if getattr(reporter, 'requires_flask_context', False) else None,
                            cleanup=True)
                        reporter.__dict__.update(state)
                except Exception as exc:
                    report_failures.append({'reporter':type(reporter).__name__, 'phase':hook,
                        'error':ctx.redactor.sanitize(str(exc))})
                    if getattr(reporter, 'required', False):
                        required_failed = True
                        if fatal: raise RequiredReportError('Required reporter failed: '+type(reporter).__name__) from exc

        def emit(event):
            nonlocal events_size, required_failed
            import json
            safe = ctx.redactor.sanitize(event)
            size = len(json.dumps(safe,default=str).encode())
            if events_size + size > spec.limits['max_evidence_bytes']:
                required_failed = True
                result.error_message = 'Evidence size limit exceeded'
                result.reasons.append('evidence_missing')
                raise RequiredReportError('Evidence size limit exceeded')
            events_size += size
            result.events.append(safe)
            fire('on_event',safe)
        ctx.emit = emit
        planned = []
        for row in rows(spec):
            for iteration in range(spec.iterations):
                for target in spec.targets:
                    planned.append((row,iteration,target))
        response_cache = {}
        abort = False
        try:
            fire('on_collection_started', spec)
        except RequiredReportError as exc:
            abort = True
            result.error_message = str(exc)

        def transport_failure(phase, exc, child):
            nonlocal abort
            abort = True
            message = ctx.redactor.sanitize(type(exc).__name__ + ': ' + str(exc))
            result.error_message = (result.error_message + '; ' if result.error_message else '') + 'Transport ' + phase + ': ' + message
            result.reasons.append('transport_lifecycle_error')
            if isinstance(exc, OwnershipLost):
                result.lifecycle = 'interrupted'
            try:
                emit({'type': 'transport_lifecycle_error', 'phase': phase, 'error': message,
                      'run_id': ctx.run_id, 'target_id': child.target_id,
                      'data_row_id': child.data_row_id, 'iteration_index': child.iteration_index})
            except Exception:
                # The retained collection error still blocks quality when even
                # terminal error evidence can no longer be acknowledged.
                result.reasons.append('transport_error_report_incomplete')

        for row, iteration, target in planned:
            child = ctx.fork(values=row['values'],target=target,iteration=iteration,row_id=row['id'])
            child.emit = emit
            cache_key = (row['id'], iteration)
            child.responses.update(response_cache.get(cache_key, {}))
            client = None
            try:
                if self._http is None:
                    client = HttpClient()
                elif type(self._http) is HttpClient:
                    client = self._http.clone()
                else:
                    state = transport_state(self._http)
                    if callable(getattr(type(self._http), 'clone', None)):
                        cloned_type, cloned_state, source_state = ctx.control.call(
                            clone_custom_transport, type(self._http), state, timeout=2.0)
                        apply_transport_state(self._http, source_state)
                        client = restore_transport(cloned_type, cloned_state)
                    else:
                        client = self._http
            except RunCancelled as exc:
                abort = True
                if isinstance(exc, OwnershipLost):
                    transport_failure('clone', exc, child)
                else:
                    result.lifecycle = 'cancelling'
            except Exception as exc:
                transport_failure('clone', exc, child)
            executor = StepExecutor(client)
            completed = {}
            chain_failed = False
            cleanup_control = None
            try:
                if spec.workflow:
                    from .workflow_runner import WorkflowRunner
                    def record_workflow_step(step):
                        result.steps.append(step)
                        fire('on_step_completed', step)
                        if required_failed: raise RequiredReportError('Required workflow evidence failed')
                    flow = WorkflowRunner(spec, child, executor, result, record_workflow_step,
                        initial_abort=abort or required_failed, unavailable=client is None)
                    abort = flow.run() or abort
                    continue
                # Cleanup is delayed until all main/check work in this isolated chain has settled.
                ordered = [(i,r) for i,r in enumerate(spec.requests) if r.role != 'cleanup'] + [(i,r) for i,r in enumerate(spec.requests) if r.role == 'cleanup']
                for index, request in ordered:
                    cleanup = request.role == 'cleanup'
                    reason = None
                    cancelled = False
                    try:
                        ctx.control.check(cleanup=cleanup)
                        if cleanup and ctx.control.cancelled: cancelled = True
                    except OwnershipLost as exc:
                        abort = True
                        result.error_message = 'OwnershipLost: ' + str(exc)
                        result.lifecycle = 'interrupted'
                    except RunCancelled:
                        cancelled = True
                        result.lifecycle = 'cancelling'
                    except (RunDeadlineExceeded,OwnershipLost) as exc:
                        abort = True
                        result.error_message = type(exc).__name__ + ': ' + str(exc)
                        if isinstance(exc,OwnershipLost): result.lifecycle = 'interrupted'
                    if required_failed:
                        reason = 'required_report_failed'
                    elif client is None:
                        reason = 'transport_unavailable'
                    elif cleanup:
                        if cancelled and not request.cleanup_on_cancel: reason = 'cancelled_before_start'
                        elif request.cleanup_when == 'success' and chain_failed: reason = 'cleanup_condition_not_met'
                        elif request.cleanup_when == 'failure' and not chain_failed: reason = 'cleanup_condition_not_met'
                        elif ctx.control.remaining(cleanup=True) <= 0 or result.lifecycle == 'interrupted': reason='budget_or_ownership_lost'
                    elif cancelled: reason = 'cancelled_before_start'
                    elif abort: reason = 'fail_fast_or_run_error'
                    if any(completed.get(dep) != 'passed' for dep in request.depends_on): reason = 'dependency_failed'
                    if reason:
                        step = self._skipped(request, child, index, reason)
                    else:
                        if cleanup and cleanup_control is None:
                            from ..runtime import RunControl
                            cleanup_control = RunControl(timeout=min(ctx.control.remaining(cleanup=True),
                                spec.limits.get('cleanup_timeout', ctx.control.remaining(cleanup=True))),
                                cancel_check=ctx.control.cancel_check, probe=ctx.control.probe,
                                clock=ctx.control.clock, sleep=ctx.control.sleep)
                            if ctx.control.cancelled: cleanup_control.cancel()
                        child.control = cleanup_control if cleanup else ctx.control
                        headers = {**request.headers, **target.get('headers',{})}
                        url = request.url
                        if target.get('base_url') and url.startswith(('http://','https://')):
                            parts = urlsplit(url)
                            url = parts.path + ('?' + parts.query if parts.query else '')
                        effective = replace(request, url=url, headers=headers, base_url=target.get('base_url',request.base_url),
                            auth=request.auth or target.get('auth',{}),
                            max_response_bytes=min(request.max_response_bytes,spec.limits['max_response_bytes']))
                        step = executor.execute(effective,child,index)
                    result.steps.append(step)
                    completed[request.step_id] = step.status
                    chain_failed |= step.status in ('failed','error','cancelled')
                    try: fire('on_step_completed', step)
                    except RequiredReportError as exc:
                        abort = True
                        result.error_message = str(exc)
                    if step.error_type == 'OwnershipLost':
                        result.lifecycle = 'interrupted'
                        abort = True
                    elif step.status == 'cancelled': result.lifecycle = 'cancelling'
                    if step.status in ('failed','error') and not cleanup:
                        if request.on_failure == 'stop' or (request.on_failure != 'continue' and spec.fail_strategy == 'fail_fast'):
                            abort = True
                    if not reason and request.delay_ms and not cleanup:
                        try: ctx.control.wait(request.delay_ms / 1000)
                        except RunCancelled: result.lifecycle='cancelling'
                        except (RunDeadlineExceeded,OwnershipLost) as exc:
                            abort=True
                            result.error_message=type(exc).__name__+': '+str(exc)
            finally:
                response_cache[cache_key] = {**response_cache.get(cache_key, {}),
                    **{(target['id'], r.response_name or r.step_id):child.responses[r.response_name or r.step_id]
                       for r in spec.requests if (r.response_name or r.step_id) in child.responses}}
                if client is not None and callable(getattr(type(client), 'close', None)):
                    try:
                        if type(client) is HttpClient:
                            client.close()
                        else:
                            # This closes only a pure-state worker copy. Live
                            # connections are forbidden in injected parent state.
                            # Do not launch a new worker after the hard deadline.
                            if ctx.control.remaining(cleanup=True) <= 0:
                                raise RunDeadlineExceeded('Hard deadline exhausted before transport close')
                            state, error = ctx.control.call(close_custom_transport, type(client),
                                transport_state(client), timeout=2.0, cleanup=True)
                            apply_transport_state(client, state)
                            if error:
                                raise RuntimeError(error['type'] + ': ' + error['message'])
                    except Exception as exc:
                        transport_failure('close', exc, child)
        if result.lifecycle == 'cancelling': result.lifecycle = 'cancelled'
        elif result.lifecycle != 'interrupted': result.lifecycle = 'finished'
        result.finished_at = datetime.now()
        result.duration = (result.finished_at-started).total_seconds()
        aggregate(result)
        fire('on_collection_finished', result, fatal=False)
        result.report_status = 'failed' if required_failed else 'degraded' if report_failures else 'complete'
        try:
            ctx.control.check(cleanup=True)
            if ctx.control.cancelled and result.lifecycle != 'interrupted': result.lifecycle = 'cancelled'
        except OwnershipLost as exc:
            result.lifecycle = 'interrupted'
            result.error_message = str(exc)
        except RunDeadlineExceeded as exc:
            result.error_message = str(exc)
        except RunCancelled:
            result.lifecycle = 'cancelled'

        # A pending gate reason is provisional, not a permanent failure once reports confirm.
        result.reasons = [r for r in result.reasons if r != 'required_report_incomplete']
        if report_failures: result.events.append({'type':'report_failures','errors':report_failures})
        result.finished_at = datetime.now()
        result.duration = (result.finished_at-started).total_seconds()
        aggregate(result)
        return result

    @staticmethod
    def _skipped(req,ctx,index,reason):
        now=datetime.now()
        result=StepResult(name=req.name,api_id=req.api_id,case_id=req.case_id,step_index=index,passed=False,
            request=None,response=None,assertions=[],extracts=[],duration=0,started_at=now,finished_at=now,
            status='skipped',step_id=req.step_id,data_row_id=ctx.data_row_id,iteration_index=ctx.iteration_index,
            target_id=ctx.target_id,role=req.role,instance_id='/'.join(quote(str(v),safe='') for v in (req.step_id,ctx.data_row_id,ctx.iteration_index,ctx.target_id)),reason=reason)
        result._redactor=ctx.redactor
        return result
