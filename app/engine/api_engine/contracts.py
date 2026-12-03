"""Versioned, side-effect-free specification loading and preflight checks."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import fields, replace
from hashlib import sha256
from itertools import product
import json
import math
import re
from urllib.parse import urlsplit

from .specs import AssertionRule, ExtractRule, RequestSpec, CollectionSpec
from .exceptions import InvalidRequestSpecError
from .variables.resolver import VARIABLE_PATTERN

DEFAULT_LIMITS = {'timeout': 300, 'max_instances': 1000, 'max_response_bytes': 2_000_000,
                  'max_evidence_bytes': 4_000_000}
LIMIT_KEYS = {*DEFAULT_LIMITS, 'main_timeout', 'cleanup_timeout'}


def fail(message, path='', code='invalid_spec'):
    raise InvalidRequestSpecError(message, details={'code': code, 'phase': 'validate', 'field_path': path})


def unknown(value, allowed, path):
    if not isinstance(value, dict):
        fail('Expected object', path)
    extra = value.keys() - allowed
    if extra:
        fail('Unknown fields: ' + ', '.join(sorted(extra)), path)


def finite(value, path, *, minimum=0, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < minimum:
        fail('Expected finite number >= ' + str(minimum), path)
    if integer and not isinstance(value, int):
        fail('Expected integer', path)


def request_from_dict(raw, index=0):
    unknown(raw, {f.name for f in fields(RequestSpec)}, f'requests[{index}]')
    args = deepcopy(raw)
    args.setdefault('name', f'step-{index + 1}')
    args.setdefault('step_id', f'step-{index + 1}')
    if not args.get('method') or not args.get('url'):
        fail('method and url are required', f'requests[{index}]')
    args['method'] = str(args['method']).upper()
    args.setdefault('body_provided', 'body' in raw)
    for key, cls in [('assertions', AssertionRule), ('extracts', ExtractRule)]:
        rules = args.get(key, [])
        if not isinstance(rules, list): fail('Expected list', f'requests[{index}].{key}')
        converted = []
        for j, rule in enumerate(rules):
            unknown(rule, {f.name for f in fields(cls)}, f'requests[{index}].{key}[{j}]')
            values = dict(rule)
            if cls is ExtractRule:
                values.setdefault('has_default', 'default' in rule)
            try:
                converted.append(cls(**values))
            except TypeError as exc:
                fail(str(exc), f'requests[{index}].{key}[{j}]')
        args[key] = converted
    try:
        return RequestSpec(**args)
    except (TypeError, ValueError) as exc:
        fail(str(exc), f'requests[{index}]')


def load(payload):
    if isinstance(payload, CollectionSpec):
        spec = deepcopy(payload)
    else:
        unknown(payload, {f.name for f in fields(CollectionSpec)}, '')
        raw = deepcopy(payload)
        if raw.get('schema_version', '2.0') != '2.0': fail('Unsupported schema_version', 'schema_version')
        requests = raw.pop('requests', [])
        if not isinstance(requests, list): fail('Expected list', 'requests')
        raw.setdefault('name', 'collection')
        raw.setdefault('project_id', 0)
        raw.setdefault('environment_id', None)
        raw['limits'] = {**DEFAULT_LIMITS, **raw.get('limits', {})}
        spec = CollectionSpec(requests=[request_from_dict(r, i) for i, r in enumerate(requests)], **raw)
    for i, req in enumerate(spec.requests):
        if not req.step_id: req.step_id = f'step-{i+1}'
    return spec


def variables_in(value):
    if isinstance(value, str): return set(VARIABLE_PATTERN.findall(value))
    if isinstance(value, dict): return set().union(*(variables_in(v) for v in value.values())) if value else set()
    if isinstance(value, (list, tuple)): return set().union(*(variables_in(v) for v in value)) if value else set()
    return set()


def rows(spec):
    if not isinstance(spec.data_rows, list) or not spec.data_rows: fail('data_rows must be nonempty', 'data_rows')
    matrix = spec.matrix
    if not isinstance(matrix, dict): fail('matrix must be an object', 'matrix')
    for key, choices in matrix.items():
        if not isinstance(choices, list) or not choices: fail('matrix values must be nonempty arrays', f'matrix.{key}')
    count = len(spec.data_rows)
    for choices in matrix.values(): count *= len(choices)
    if count * max(1, len(spec.targets)) * spec.iterations * max(1, len(spec.requests)) > spec.limits['max_instances']:
        fail('Expanded instance limit exceeded', 'limits.max_instances')
    ids, result = set(), []
    for i, row in enumerate(spec.data_rows):
        unknown(row, {'id', 'values'}, f'data_rows[{i}]')
        row_id = str(row.get('id', i))
        if row_id in ids: fail('Duplicate data row id', f'data_rows[{i}].id')
        ids.add(row_id)
        if not isinstance(row.get('values', {}), dict): fail('Expected object', f'data_rows[{i}].values')
        combinations = product(*matrix.values()) if matrix else [()]
        for j, combo in enumerate(combinations):
            result.append({'id': f'{row_id}:{j}' if matrix else row_id,
                           'values': {**row.get('values', {}), **dict(zip(matrix, combo))}})
    return result


def origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Expected absolute HTTP(S) URL without embedded credentials')
    return f'{parsed.scheme}://{parsed.hostname.lower()}:{parsed.port or (443 if parsed.scheme == "https" else 80)}'


def check_target(url, policy):
    actual = origin(url)
    allowed = policy.get('allowed_origins')
    if allowed is not None and actual not in {origin(item) for item in allowed}:
        raise ValueError('Target is outside authorized origins')


def validate(spec, context=None):
    from .scripts import validate_script, script_outputs, active_script
    from .checks import validate_assertion, validate_extractor
    from .assertions.base import AssertionRegistry
    from .extractors.base import ExtractorRegistry
    from .extensions.auth import validate_auth
    from .extensions.poll import validate_poll
    if spec.schema_version != '2.0': fail('Unsupported schema_version', 'schema_version')
    if not isinstance(spec.initial_variables,dict): fail('Expected variables object','initial_variables')
    if not isinstance(spec.source,dict): fail('Expected source object','source')
    if not isinstance(spec.sensitive_paths,list) or any(not isinstance(p,str) for p in spec.sensitive_paths):
        fail('Expected list of sensitive field paths','sensitive_paths')
    if spec.mode not in ('verify', 'debug'): fail('Unsupported mode', 'mode')
    if not isinstance(spec.allow_missing_variables, bool): fail('Expected boolean', 'allow_missing_variables')
    if spec.allow_missing_variables and spec.mode != 'debug': fail('Only debug permits missing variables', 'allow_missing_variables')
    if spec.fail_strategy not in ('continue', 'fail_fast'): fail('Invalid failure strategy', 'fail_strategy')
    finite(spec.iterations, 'iterations', minimum=1, integer=True)
    if not spec.requests and not spec.workflow: fail('Empty collection has no checks', 'requests')
    if not isinstance(spec.workflow, list): fail('workflow must be an array', 'workflow')
    unknown(spec.limits, LIMIT_KEYS, 'limits')
    for key in LIMIT_KEYS & spec.limits.keys(): finite(spec.limits[key], f'limits.{key}', minimum=0.001)
    for key in ('max_instances', 'max_response_bytes', 'max_evidence_bytes'): finite(spec.limits[key], f'limits.{key}', minimum=1, integer=True)
    if not isinstance(spec.targets, list) or not spec.targets: fail('targets must be nonempty', 'targets')
    seen_targets = set()
    for i, target in enumerate(spec.targets):
        unknown(target, {'id', 'base_url', 'headers', 'auth'}, f'targets[{i}]')
        tid = target.get('id')
        if not isinstance(tid, str) or not tid or tid in seen_targets: fail('Missing/duplicate target id', f'targets[{i}].id')
        seen_targets.add(tid)
        if not isinstance(target.get('headers', {}), dict): fail('Expected headers object', f'targets[{i}].headers')
    expanded_rows = rows(spec)
    policy = context.policy if context else {}
    for key, ceiling in policy.get('limits', {}).items():
        if key in spec.limits and spec.limits[key] > ceiling: fail('Exceeds host limit', f'limits.{key}')
    known = set(context.variables if context else {}) | set(spec.initial_variables)
    known_rows = set.intersection(*(set(r['values']) for r in expanded_rows)) if expanded_rows else set()
    known |= known_rows
    workflow_info = None
    if spec.workflow:
        from .workflow import validate_workflow
        workflow_info = validate_workflow(spec, known, policy)
        if len(expanded_rows) * len(spec.targets) * spec.iterations * workflow_info['expanded_count'] > spec.limits['max_instances']:
            fail('Expanded workflow instance limit exceeded', 'limits.max_instances')
    ids, responses, dynamic_variables = set(), set(), set()
    if workflow_info: dynamic_variables.update(workflow_info['dynamic_variables'])
    tests = 0
    warnings = []
    for i, req in enumerate(spec.requests):
        path = f'requests[{i}]'
        if workflow_info: known = set(workflow_info['request_variables'][req.step_id])
        for phase in ('pre_script', 'post_script'):
            try: validate_script(getattr(req, phase), policy.get('script_limits'))
            except ValueError as exc: fail(str(exc), path+'.'+phase)
        pre_outputs = script_outputs(req.pre_script, policy.get('script_limits'))
        post_outputs = script_outputs(req.post_script, policy.get('script_limits'))
        known.update(pre_outputs)
        dynamic_variables.update(pre_outputs)
        if not isinstance(req.url,str) or not req.url: fail('Expected URL string',path+'.url')
        if req.base_url is not None and not isinstance(req.base_url,str): fail('Expected base URL string',path+'.base_url')
        if req.method not in ('GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS','TRACE','CONNECT'):
            fail('Unsupported HTTP method',path+'.method')
        if policy.get('allowed_methods') is not None and req.method not in policy['allowed_methods']:
            fail('HTTP method not authorized by host',path+'.method')
        if req.cleanup_on_cancel and policy.get('allow_cleanup_on_cancel') is False:
            fail('Cleanup after cancellation not authorized by host',path+'.cleanup_on_cancel')
        if not isinstance(req.step_id, str) or not req.step_id or req.step_id in ids: fail('Duplicate/empty step id', path+'.step_id')
        if req.role not in ('setup', 'main', 'check', 'cleanup'): fail('Invalid role', path+'.role')
        if req.role in ('main', 'check'): tests += 1
        for flag in ('cleanup_on_cancel','verify_tls','allow_redirects'):
            if not isinstance(getattr(req,flag),bool): fail('Expected boolean',path+'.'+flag)
        if req.body_provided is not None and not isinstance(req.body_provided,bool): fail('Expected boolean or null',path+'.body_provided')
        if req.role == 'cleanup' and req.cleanup_when not in ('always', 'success', 'failure'): fail('Invalid cleanup trigger', path)
        if req.on_failure not in ('inherit', 'continue', 'stop'): fail('Invalid failure policy', path)
        if req.body_type not in ('json', 'form', 'raw'): fail('Unsupported body_type', path+'.body_type')
        for field in ('headers', 'params', 'retry', 'auth', 'poll'):
            if not isinstance(getattr(req, field), dict): fail('Expected object', path+'.'+field)
        if not isinstance(req.action_statuses,list) or any(type(code) is not int or not 100 <= code <= 599 for code in req.action_statuses): fail('Expected HTTP status list',path+'.action_statuses')
        if req.proxies is not None and not isinstance(req.proxies,dict): fail('Expected proxy object',path+'.proxies')
        finite(req.max_response_bytes,path+'.max_response_bytes',minimum=1,integer=True)
        finite(req.timeout, path+'.timeout', minimum=0.001)
        finite(req.delay_ms, path+'.delay_ms', minimum=0)
        if not isinstance(req.depends_on, list) or any(d not in ids for d in req.depends_on): fail('Unknown/forward dependency', path+'.depends_on')
        if req.role in ('setup', 'cleanup') and not req.action_statuses: fail('Actions require explicit action_statuses', path)
        if spec.mode == 'verify' and req.role in ('main', 'check') and not (any(a.enabled for a in req.assertions) or req.poll or active_script(req.post_script)): fail('verify requires explicit checks', path+'.assertions')
        if req.retry:
            unknown(req.retry, {'max_attempts','statuses','backoff','idempotent','authorized','idempotency_key'},path+'.retry')
            finite(req.retry.get('max_attempts',1),path+'.retry.max_attempts',minimum=1,integer=True)
            finite(req.retry.get('backoff',0),path+'.retry.backoff',minimum=0)
            if not isinstance(req.retry.get('statuses',[]),list) or any(type(code) is not int or not 100 <= code <= 599 for code in req.retry.get('statuses',[])): fail('Expected retry HTTP status list',path+'.retry.statuses')
            for flag in ('authorized','idempotent'):
                if flag in req.retry and not isinstance(req.retry[flag],bool): fail('Expected boolean',path+'.retry.'+flag)
            if req.retry.get('max_attempts',1)>1 and not (req.retry.get('idempotent') is True and req.retry.get('authorized') is True):
                fail('Replay requires explicit idempotency and authorization',path+'.retry')
            if req.retry.get('max_attempts',1)>1 and policy.get('allow_retries') is False:
                fail('Replay not authorized by host',path+'.retry')
        rule_names = set()
        for j, rule in enumerate(req.assertions):
            if type(rule.enabled) is not bool: fail("enabled must be boolean", f"{path}.assertions[{j}]")
            if not rule.enabled: continue
            try: validate_assertion(rule)
            except Exception as exc: fail(str(exc),f'{path}.assertions[{j}]')
            required = set(getattr(AssertionRegistry.get(rule.type),'required_capabilities',()))
            if required - ({'responses', 'variables'} | set(policy.get('capabilities',[]))): fail('Missing plugin capabilities',f'{path}.assertions[{j}]')
            if policy.get('allowed_plugins') is not None and rule.type not in policy['allowed_plugins']: fail('Plugin not authorized',f'{path}.assertions[{j}]')
            if rule.type == 'response_compare':
                ref_target = rule.config.get('target_id')
                if ref_target:
                    if ref_target != spec.targets[0]['id'] or len(spec.targets) < 2:
                        fail('Cross-target comparisons require first target as reference and at least two targets',f'{path}.assertions[{j}]')
                    all_responses = {r.response_name or r.step_id for r in spec.requests}
                    if rule.config.get('response_id') not in all_responses:
                        fail('Unknown reference response',f'{path}.assertions[{j}]')
                    if not any(a.type != 'response_compare' or not a.config.get('target_id') for a in req.assertions):
                        fail('Reference target requires its own effective assertion',f'{path}.assertions')
                elif rule.config.get('response_id') not in responses:
                    fail('Unknown/forward response reference',f'{path}.assertions[{j}]')
        for j, rule in enumerate(req.extracts):
            try: validate_extractor(rule)
            except Exception as exc: fail(str(exc),f'{path}.extracts[{j}]')
            if policy.get('allowed_plugins') is not None and rule.type not in policy['allowed_plugins']:
                fail('Plugin not authorized',f'{path}.extracts[{j}]')
            required = set(getattr(ExtractorRegistry.get(rule.type),'required_capabilities',()))
            if required - ({'responses', 'variables'} | set(policy.get('capabilities',[]))): fail('Missing plugin capabilities',f'{path}.extracts[{j}]')
            if not isinstance(rule.required,bool) or not isinstance(rule.has_default,bool): fail('Expected extraction booleans',f'{path}.extracts[{j}]')
            if rule.name in rule_names: fail('Duplicate extraction name', f'{path}.extracts[{j}]')
            rule_names.add(rule.name)
        request_values = req.to_dict()
        request_values.pop('pre_script')
        request_values.pop('post_script')
        request_values['assertions'] = [a.to_dict() for a in req.assertions if a.enabled]
        checks_values = [request_values.pop('assertions'), request_values.pop('poll')]
        missing = (variables_in(request_values) - known) | (variables_in(checks_values) - (known | rule_names | post_outputs))
        if missing:
            if not (spec.mode == 'debug' and spec.allow_missing_variables): fail('Missing variables: '+', '.join(sorted(missing)),path)
            warnings.append({'code':'missing_variables','field_path':path,'variables':sorted(missing)})
        for target in spec.targets:
            auth = req.auth or target.get('auth', {})
            if auth:
                try: validate_auth(auth, context)
                except Exception as exc: fail(str(exc),path+'.auth')
                provider = auth.get('provider', auth.get('type', 'bearer'))
                if provider not in ('header','bearer') and (not context or provider not in context.providers): fail('Unknown auth provider',path+'.auth')
                ref = auth.get('credential_ref')
                allowed_refs = policy.get('credential_refs')
                if ref and allowed_refs is not None and ref not in allowed_refs: fail('Credential not authorized',path+'.auth')
                if ref and (not context or ref not in policy.get('credentials', {})): fail('Credential unavailable',path+'.auth')
            # Resolve values already known at acceptance for every data row.
            # Only genuinely runtime extraction references defer origin checking.
            from .variables.resolver import VariableResolver
            for row in expanded_rows:
                static_values = {**(context.variables if context else {}), **spec.initial_variables, **row['values']}
                static_values = {key:value for key,value in static_values.items() if key not in dynamic_variables}
                resolver = VariableResolver()
                path_url = resolver.render_string(req.url, static_values)
                request_base = resolver.render_string(req.base_url, static_values)
                target_base = resolver.render_string(target.get('base_url'), static_values)
                if (context and not target_base and not request_base
                        and not path_url.startswith(('http://', 'https://'))):
                    # Context prefixes participate in the same validation as an
                    # explicit base URL, using this data row's static values.
                    # A pre-script output must defer checking until it exists.
                    prefix_source = context.request_base_url(replace(req, base_url=None,
                        module=resolver.render_string(req.module, static_values),
                        service=resolver.render_string(req.service, static_values)))
                    request_base = resolver.render_string(prefix_source, static_values)
                    unknown_prefix = resolver.missing_keys - known
                    if unknown_prefix and not (spec.mode == 'debug' and spec.allow_missing_variables):
                        fail('Missing variables: ' + ', '.join(sorted(unknown_prefix)), path+'.base_url')
                if resolver.missing_keys:
                    continue
                if target_base and path_url.startswith(('http://','https://')):
                    parts = urlsplit(path_url)
                    path_url = parts.path + ('?' + parts.query if parts.query else '')
                url = path_url if path_url.startswith(('https://','http://')) else (target_base or request_base or '').rstrip('/')+'/'+path_url.lstrip('/')
                try:
                    resolved = urlsplit(url)
                    sources = (path_url, request_base or '', target_base or '')
                    # Joining can hide an invalid scheme or network-path prefix.
                    # Classify only unresolved relative addresses; malformed
                    # absolute inputs keep the existing invalid_spec rejection.
                    if (not resolved.scheme and not resolved.netloc
                            and all(not urlsplit(value).scheme and not urlsplit(value).netloc
                                    and not value.lstrip().startswith('//') for value in sources)):
                        fail('An absolute HTTP(S) URL or an absolute base URL/context prefix is required',
                             path+'.url', code='missing_base_url')
                    check_target(url,policy)
                except ValueError as exc: fail(str(exc),path+'.url')
        if req.poll:
            try: validate_poll(req.poll, context, request=req)
            except Exception as exc: fail(str(exc),path+'.poll')
            observer = req.poll.get('observer', 'http')
            if observer not in ('http',) and (not context or observer not in context.observers): fail('Missing observer capability',path+'.poll')
            if not req.poll.get('conditions'): fail('poll requires conditions',path+'.poll')
        ids.add(req.step_id)
        response_name = req.response_name or req.step_id
        if response_name in responses: fail('Duplicate response name',path+'.response_name')
        responses.add(response_name)
        known.update(rule_names | post_outputs)
        dynamic_variables.update(rule_names | post_outputs)
    if spec.mode == 'verify' and not tests and not spec.workflow: fail('No required test checks', 'requests')
    if spec.workflow and not tests and not workflow_info['script_checks']:
        warnings.append({'code': 'no_test_checks', 'field_path': 'workflow', 'message': 'Control-only workflow can run but cannot produce a verified pass'})
    return {'valid': True, 'errors': [], 'warnings': warnings, 'effective_mode': spec.mode,
            'schema_version': spec.schema_version, 'instance_count':len(expanded_rows)*len(spec.targets)*spec.iterations*(workflow_info['expanded_count'] if workflow_info else len(spec.requests)),
            'instances':[{'step_id':r.step_id,'data_row_id':row['id'],'iteration_index':iteration,'target_id':t['id'],'role':r.role}
                for row in expanded_rows for iteration in range(spec.iterations) for t in spec.targets for r in spec.requests],
            'limits':spec.limits, 'required_plugins':sorted({a.type for r in spec.requests for a in r.assertions}),
            'spec_digest':digest(spec)}


def digest(spec):
    return sha256(json.dumps(spec.to_dict(), sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def load_file(path, *, allowed_root):
    from pathlib import Path
    file, root = Path(path).resolve(), Path(allowed_root).resolve()
    if not file.is_relative_to(root): fail('File outside authorized root', 'source')
    if file.stat().st_size > 4_000_000: fail('Specification file too large','source')
    payload = json.loads(file.read_text())
    spec = load(payload)
    spec.source = {'path':str(file), 'sha256':sha256(file.read_bytes()).hexdigest()}
    return spec
