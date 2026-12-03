"""Single execution pipeline shared by platform, file and direct callers."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import quote

from ..contracts import check_target
from .._utils import json_equal
from ..results import StepResult, AssertionOutcome, ExtractOutcome, step_instance_id
from ..checks import validate_assertion, validate_extractor
from ..runtime import RunCancelled, RunDeadlineExceeded, OwnershipLost
from ..http.custom import send_custom_transport, transport_state, apply_transport_state
from ..http.headers import merge_headers
from ..scripts import active_script, run_script, script_outputs
from app.config.api_scripts import script_limits


def _check(assertion, response, config, variables, responses, target_id):
    result = assertion.check(response, config, SimpleNamespace(variables=variables, responses=responses, target_id=target_id))
    if not isinstance(result, AssertionOutcome) or type(result.passed) is not bool:
        raise TypeError('Assertion plugin must return AssertionOutcome with boolean passed')
    return result


def _extract(extractor, response, rule):
    result = extractor.extract(response, rule.name, rule.expression, rule.default)
    if not isinstance(result, ExtractOutcome) or type(result.succeeded) is not bool:
        raise TypeError('Extractor plugin must return ExtractOutcome with boolean succeeded')
    return result


def _send_custom(client_type, state, request):
    return send_custom_transport(client_type, state, request)


class StepExecutor:
    def __init__(self, http_client):
        self._http = http_client

    def execute(self, spec, ctx, step_index):
        start = datetime.now()
        result = StepResult(name=spec.name, api_id=spec.api_id, case_id=spec.case_id, step_index=step_index,
            passed=False, request=None, response=None, assertions=[], extracts=[], duration=0,
            started_at=start, finished_at=start, status='error', step_id=spec.step_id,
            target_id=ctx.target_id, data_row_id=ctx.data_row_id, iteration_index=ctx.iteration_index,
            role=spec.role, workflow_path=list(ctx.workflow_path),
            instance_id=step_instance_id(spec.step_id, ctx.data_row_id, ctx.iteration_index, ctx.target_id, ctx.workflow_path))
        result._redactor = ctx.redactor
        cleanup = spec.role == 'cleanup'
        pending = {}
        working = ctx.fork()
        working._extracted = deepcopy(ctx._extracted)
        working.invalid_variables = set(ctx.invalid_variables)
        produced = script_outputs(spec.pre_script, ctx.policy.get('script_limits')) | script_outputs(spec.post_script, ctx.policy.get('script_limits'))
        try:
            ctx.control.check(cleanup=cleanup)
            prepared = replace(spec, headers=ctx.merge_global_params_into_headers(spec.headers))
            if active_script(spec.pre_script):
                output = self._script(spec.pre_script, 'pre', prepared, None, working, result, cleanup)
                pending.update(output['variables'])
                if output['error'] or any(not a.passed for a in result.assertions):
                    result.status = 'error' if output['error'] else 'failed'
                    return result
                working.update_extracted(output['variables'])
                changes = output['request']
                allowed = {'headers', 'params', 'body'}
                if set(changes) != allowed or not isinstance(changes['headers'], dict) or not isinstance(changes['params'], dict):
                    raise ValueError('前置脚本仅允许修改请求 headers、params、body')
                prepared = replace(spec, **changes, body_provided=True if not json_equal(changes['body'], spec.body) else spec.body_provided)
                if ctx.redactor: ctx.redactor.collect(changes)
            rendered = working.render_request(prepared)
            rendered = replace(rendered, url=working.resolve_full_url(rendered), base_url=None)
            ctx.warnings.extend(working.warnings)
            check_target(rendered.url, ctx.policy)
            # Rendered rules are validated again: runtime values cannot bypass type checks.
            # Current-step extracted values are resolved when checks run, after extraction.
            for rule in rendered.extracts: validate_extractor(rule, runtime=True, registry=ctx.extractors)
            limit = rendered.retry.get('max_attempts', 1)
            unsigned = rendered
            for attempt_index in range(limit):
                ctx.control.check(cleanup=cleanup)
                # Rebuild dynamic credentials/signatures from the original request,
                # never feed a previous attempt's auth material back into a signer.
                rendered = unsigned
                if rendered.retry.get('idempotency_key'):
                    rendered = replace(rendered, headers={**rendered.headers, 'Idempotency-Key': str(rendered.retry['idempotency_key'])})
                rendered = self._auth(rendered, ctx, cleanup=cleanup)
                now = datetime.now()
                attempt = {'attempt_id':f'{result.instance_id}/{attempt_index+1}', 'instance_id':result.instance_id,
                    'step_id':spec.step_id, 'role':spec.role, 'cleanup_on_cancel':spec.cleanup_on_cancel, 'data_row_id':ctx.data_row_id, 'iteration_index':ctx.iteration_index,
                    'target_id':ctx.target_id, 'run_id':ctx.run_id, 'started_at':now.isoformat(),
                    'request':{'method':rendered.method,'url':rendered.url,'headers':rendered.headers,
                               'params':rendered.params,'body':rendered.body,'body_provided':rendered.body_provided},
                    'response':None,'error':None,'status':'started'}
                result.attempts.append(attempt)
                try:
                    ctx.emit({'type':'attempt_started',**attempt})
                except Exception as exc:
                    # Admission evidence failed before transport was invoked. Retain a
                    # terminal, explicitly unsent record; never retry the business call.
                    attempt.update(status='not_sent', error=str(exc), error_type=type(exc).__name__,
                        finished_at=datetime.now().isoformat(), elapsed_ms=(datetime.now()-now).total_seconds()*1000)
                    raise
                try:
                    from ..http.client import HttpClient
                    if type(self._http) is HttpClient:
                        record, response, error, error_type = self._http.send(rendered, control=ctx.control, cleanup=cleanup, target_policy=ctx.policy)
                    else:
                        response_data, state = ctx.control.call(_send_custom, type(self._http), transport_state(self._http), rendered,
                            timeout=rendered.timeout, cleanup=cleanup)
                        apply_transport_state(self._http, state)
                        record, response, error, error_type = response_data
                    result.request, result.response = record, response
                    result.error, result.error_type = error, error_type
                    attempt.update(request=record.to_dict() if record else attempt['request'],
                        response=response.to_dict() if response else None, error=error, error_type=error_type,
                        status='error' if error else 'finished')
                except BaseException as exc:
                    if isinstance(exc, (KeyboardInterrupt, SystemExit)): raise
                    attempt.update(error=str(exc),error_type=type(exc).__name__,status='cancelled' if isinstance(exc,RunCancelled) else 'error')
                    raise
                finally:
                    attempt.update(finished_at=datetime.now().isoformat(),elapsed_ms=(datetime.now()-now).total_seconds()*1000)
                    ctx.emit({'type':'attempt_finished',**attempt})
                ctx.control.check(cleanup=cleanup)
                code = result.response.status_code if result.response else None
                should_retry = bool(result.error) or code in rendered.retry.get('statuses', [])
                if code == 401 and rendered.auth and attempt_index + 1 < limit:
                    from ..extensions.auth import refresh_auth
                    should_retry = refresh_auth(rendered.auth, ctx, code, cleanup=cleanup) or should_retry
                if not should_retry or attempt_index + 1 == limit: break
                ctx.control.wait(rendered.retry.get('backoff', 0), cleanup=cleanup)
            result.recovered = len(result.attempts) > 1 and not result.error
            if result.error:
                result.status = 'error'
                return result
            response = result.response
            if response is None: raise ValueError('Transport returned neither response nor error')
            for rule in rendered.extracts:
                plugin = ctx.extractors[rule.type]
                outcome = ctx.control.call(_extract, plugin, response, rule, cleanup=cleanup)
                result.extracts.append(outcome)
                if outcome.succeeded:
                    pending[rule.name] = outcome.value
                elif rule.required:
                    result.error, result.error_type = f'Required extraction failed: {rule.name}', 'ExtractFailedError'
                elif rule.has_default:
                    pending[rule.name] = deepcopy(rule.default)
                    result.warnings.append(f'Optional extraction {rule.name} used default')
                else:
                    result.warnings.append(f'Optional extraction {rule.name} missing')
            working.update_extracted(pending)
            if active_script(spec.post_script):
                output = self._script(spec.post_script, 'post', rendered, response, working, result, cleanup)
                if not output['error']:
                    pending.update(output['variables'])
                    working.update_extracted(output['variables'])
            variables = working.variables
            from ..variables.resolver import VariableResolver
            for rule in rendered.assertions:
                if not rule.enabled: continue
                try:
                    resolver = VariableResolver()
                    config = resolver.render_value(rule.config, variables)
                    if resolver.missing_keys: raise ValueError('Missing check variables: '+', '.join(sorted(resolver.missing_keys)))
                    rule = replace(rule, config=config)
                    validate_assertion(rule, runtime=True, registry=ctx.assertions)
                    outcome = ctx.control.call(_check, ctx.assertions[rule.type], response, rule.config,
                                               variables, ctx.responses, ctx.target_id, cleanup=cleanup)
                    if rule.name: outcome.name = rule.name
                    if getattr(outcome, 'error', None): result.error, result.error_type = outcome.error, 'PluginError'
                except (RunCancelled, RunDeadlineExceeded, OwnershipLost):
                    raise
                except Exception as exc:
                    outcome = AssertionOutcome(type=rule.type, name=rule.name, passed=False,
                        message=str(exc), error=type(exc).__name__)
                    result.error, result.error_type = str(exc), type(exc).__name__
                result.assertions.append(outcome)
            if rendered.poll:
                outcome = self._poll(unsigned, ctx, variables, cleanup=cleanup)
                result.assertions.append(outcome)
                if outcome.error: result.error, result.error_type = outcome.message, outcome.error
            if rendered.role in ('setup', 'cleanup'):
                result.assertions.append(AssertionOutcome(type='action_status',name='Action response status',
                    passed=response.status_code in rendered.action_statuses,
                    message='Explicit action condition',expected=rendered.action_statuses,actual=response.status_code))
            ctx.control.check(cleanup=cleanup)
            if result.error: result.status = 'error'
            elif any(not a.passed for a in result.assertions): result.status = 'failed'
            elif not result.assertions: result.status = 'unverified'
            else: result.status = 'passed'
            result.passed = result.status == 'passed'
            if result.passed:
                ctx.update_extracted(pending)
            else:
                # A failed producer must also invalidate an older value with the same name.
                for rule in rendered.extracts: ctx._extracted.pop(rule.name, None)
            ctx.responses[spec.response_name or spec.step_id] = response
        except OwnershipLost as exc:
            result.status, result.error, result.error_type = 'error', str(exc), 'OwnershipLost'
        except RunCancelled as exc:
            result.status, result.reason = 'cancelled', str(exc)
        except RunDeadlineExceeded as exc:
            result.status, result.error, result.error_type = 'error', str(exc), type(exc).__name__
        except Exception as exc:
            result.status, result.error, result.error_type = 'error', str(exc), type(exc).__name__
        finally:
            for phase, script in (('pre', spec.pre_script), ('post', spec.post_script)):
                if active_script(script) and not any(item['phase'] == phase for item in result.scripts):
                    result.scripts.append({'phase': phase, 'status': 'skipped', 'logs': [],
                        'error': None, 'reason': '前序阶段失败或没有响应'})
            if result.status != 'passed':
                ctx.invalid_variables.update(produced)
                for name in produced: ctx._extracted.pop(name, None)
                ctx.invalid_variables.update(r.name for r in spec.extracts)
                for rule in spec.extracts: ctx._extracted.pop(rule.name, None)
            result.finished_at = datetime.now()
            result.duration = (result.finished_at-start).total_seconds()
            result.passed = result.status == 'passed'
            result.recovered = len(result.attempts) > 1 and result.passed
        return result

    def _script(self, script, phase, request, response, ctx, result, cleanup):
        limits = ctx.policy.get('script_limits') or script_limits()
        request_data = {key: deepcopy(getattr(request, key)) for key in ('headers', 'params', 'body')}
        response_data = response.to_dict() if response else None
        if response_data:
            response_data.pop('body_bytes', None)
            if isinstance(response_data.get('body_raw'), bytes):
                response_data['body_raw'] = response_data['body_raw'].decode(response.encoding or 'utf-8', errors='replace')
        try:
            output = ctx.control.call(run_script, script, request_data, response_data, ctx.variables,
                                      limits, ctx.policy.get('database_connections'),
                                      timeout=limits['timeout'], cleanup=cleanup)
        except (RunCancelled, OwnershipLost):
            raise
        except Exception as exc:
            # A local script timeout must not hide a completed HTTP response or
            # prevent independent checks, unless the entire run has expired.
            ctx.control.check(cleanup=cleanup)
            output = {'variables': {}, 'request': request_data, 'assertions': [], 'logs': [],
                      'error': str(exc), 'duration_ms': 0}
        if ctx.redactor:
            ctx.redactor.collect(output['variables'])
            ctx.redactor.collect(output['request'])
        result.scripts.append({'phase': phase, 'status': 'error' if output['error'] else 'completed',
            'logs': output['logs'], 'error': output['error'], 'duration_ms': output['duration_ms']})
        result.assertions.extend(AssertionOutcome(**item) for item in output['assertions'])
        if output['error']:
            result.error, result.error_type = output['error'], 'PythonScriptError'
        return output

    def _auth(self, rendered, ctx, *, cleanup):
        if not rendered.auth: return rendered
        from ..extensions.auth import prepare_auth
        return replace(rendered, headers=merge_headers(rendered.headers,
            prepare_auth(rendered.auth, ctx, cleanup=cleanup, request=rendered, client=self._http)))

    def _poll(self, rendered, ctx, variables, *, cleanup):
        from ..extensions.poll import run_poll
        from ..variables.resolver import VariableResolver
        resolver = VariableResolver()
        config = resolver.render_value(rendered.poll, variables)
        if resolver.missing_keys: raise ValueError('Missing poll variables')
        observation = run_poll(config, ctx, request=rendered, client=self._http, cleanup=cleanup)
        ctx.emit({'type':'poll_completed','run_id':ctx.run_id,'step_id':rendered.step_id,
                  'target_id':ctx.target_id,'result':observation.to_dict()})
        return AssertionOutcome(type='poll',name='Eventual conditions',passed=observation.success,
            message=observation.error or observation.status,actual=observation.to_dict(),
            error=observation.error if observation.status == 'error' else None)
