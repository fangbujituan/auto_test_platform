"""Credential-reference authentication; refresh never replays a business request.

Trusted custom providers implement authenticate(config, credential) -> headers and
optionally refresh(config, credential) -> new credential. Blocking providers run in
RunControl workers and must be spawn-picklable; changed state is returned explicitly.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import math
import re
import time

from ..http.headers import merge_headers


_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")


def validate_auth(config, ctx=None, *, runtime=False):
    if not isinstance(config, dict):
        raise ValueError("auth must be an object")
    if not config:
        return
    allowed = {'provider', 'type', 'credential_ref', 'name', 'scheme', 'refresh',
               'refresh_provider', 'max_refreshes', 'timeout', 'options'}
    if config.keys() - allowed:
        raise ValueError('Unknown auth fields: ' + ', '.join(sorted(config.keys() - allowed)))
    name = config.get('provider', config.get('type', 'bearer'))
    providers = getattr(ctx, 'providers', {}) if ctx else {}
    if name not in ('header', 'bearer') and name not in providers:
        raise ValueError('Unknown auth provider')
    ref = config.get('credential_ref')
    if not isinstance(ref, str) or not ref:
        raise ValueError('auth.credential_ref is required')
    if ctx is not None:
        policy = ctx.policy
        if policy.get('credential_refs') is not None and ref not in policy['credential_refs']:
            raise PermissionError('Credential reference is not authorised')
        if ref not in policy.get('credentials', {}):
            raise ValueError('Credential reference is unavailable')
    if 'name' in config and (not isinstance(config['name'], str) or not _HEADER_NAME.fullmatch(config['name'])):
        raise ValueError('Invalid authentication header name')
    if not isinstance(config.get('refresh', False), bool):
        raise ValueError('auth.refresh must be boolean')
    maximum = config.get('max_refreshes', 1)
    if isinstance(maximum, bool) or not isinstance(maximum, int) or not 0 <= maximum <= 3:
        raise ValueError('auth.max_refreshes must be an integer between 0 and 3')
    timeout = config.get('timeout', 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('auth.timeout must be finite and positive')
    if config.get('refresh_provider') and config['refresh_provider'] not in providers:
        raise ValueError('Unknown refresh provider')
    provider = providers.get(config.get('refresh_provider', name))
    if config.get('refresh') and (provider is None or not callable(getattr(provider, 'refresh', None))):
        raise ValueError('Refresh capability is unavailable')
    if not isinstance(config.get('options', {}), dict):
        raise ValueError('auth.options must be an object')
    if name in ('header', 'bearer') and ctx is not None:
        provider = HeaderAuthProvider() if name == 'header' else BearerAuthProvider()
        provider.authenticate(config, ctx.policy['credentials'][ref])


def _register_secrets(value, redactor):
    if redactor is None:
        return
    if isinstance(value, dict):
        for item in value.values():
            _register_secrets(item, redactor)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _register_secrets(item, redactor)
    elif isinstance(value, (str, bytes)):
        redactor.add_secret(value)


def _credential(config, ctx):
    ref = config['credential_ref']
    cache = getattr(ctx, '_auth_credentials', {})
    value = cache.get(ref, ctx.policy.get('credentials', {}).get(ref))
    _register_secrets(value, getattr(ctx, 'redactor', None))
    return deepcopy(value)


def _checked_headers(headers):
    if not isinstance(headers, dict) or not headers:
        raise ValueError('Authentication provider must return nonempty headers')
    for name, value in headers.items():
        if not isinstance(name, str) or not _HEADER_NAME.fullmatch(name):
            raise ValueError('Invalid authentication header name')
        if not isinstance(value, str) or '\r' in value or '\n' in value:
            raise ValueError('Authentication header must be text without line breaks')
    return dict(headers)


class HeaderAuthProvider:
    name, version = 'header', '1.0'

    def authenticate(self, config, credential):
        if isinstance(credential, dict):
            return _checked_headers(credential)
        return _checked_headers({config.get('name', 'Authorization'): credential})


class BearerAuthProvider:
    name, version = 'bearer', '1.0'

    def authenticate(self, config, credential):
        if not isinstance(credential, str) or not credential:
            raise ValueError('Bearer credential must be nonempty text')
        scheme = config.get('scheme', 'Bearer')
        if not isinstance(scheme, str) or not scheme or any(c.isspace() for c in scheme):
            raise ValueError('Invalid authentication scheme')
        return _checked_headers({config.get('name', 'Authorization'): scheme + ' ' + credential})


def _auxiliary(ctx, provider, phase, operation, request=None):
    counts = getattr(ctx, '_auth_auxiliary_counts', None)
    if counts is None:
        counts = ctx._auth_auxiliary_counts = {}
    key = (provider, phase)
    counts[key] = counts.get(key, 0) + 1
    metadata = {'run_id': getattr(ctx, 'run_id', None), 'step_id': getattr(request, 'step_id', getattr(ctx, '_auth_step_id', None)),
                'target_id': getattr(ctx, 'target_id', None), 'provider': provider, 'phase': phase,
                'attempt': counts[key], 'data_row_id': getattr(ctx, 'data_row_id', None),
                'iteration_index': getattr(ctx, 'iteration_index', None)}
    emit = getattr(ctx, 'emit', None)
    if emit:
        emit({'type': 'auth_started', **metadata})
    started, error = time.monotonic(), None
    try:
        return operation()
    except BaseException as exc:
        # Auxiliary evidence must never repeat a credential in exception text.
        error = type(exc).__name__
        raise
    finally:
        if emit:
            emit({'type': 'auth_finished', **metadata, 'elapsed_ms': (time.monotonic() - started) * 1000,
                  'error': error, 'status': 'error' if error else 'finished'})


def prepare_auth(config, ctx, *, cleanup=False, request=None, client=None):
    if not config:
        return {}
    validate_auth(config, ctx, runtime=True)
    if request is not None:
        ctx._auth_step_id = request.step_id
    credential = _credential(config, ctx)
    name = config.get('provider', config.get('type', 'bearer'))
    control = getattr(ctx, 'control', None)

    def invoke(fn, *args):
        return control.call(fn, *args, timeout=config.get('timeout', 30), cleanup=cleanup) if control else fn(*args)

    if name in ('header', 'bearer'):
        provider = HeaderAuthProvider() if name == 'header' else BearerAuthProvider()
        headers = _auxiliary(ctx, name, 'prepare', lambda: provider.authenticate(config, credential), request)
    else:
        provider = ctx.providers[name]
        sign = getattr(provider, 'sign', None)
        authenticate = getattr(provider, 'authenticate', provider if callable(provider) else None)
        headers = {}
        if callable(authenticate):
            headers = _auxiliary(ctx, name, 'prepare',
                lambda: _checked_headers(invoke(authenticate, deepcopy(config), credential)), request)
            _register_secrets(headers, getattr(ctx, 'redactor', None))
        elif not callable(sign):
            raise TypeError('Auth provider must implement authenticate or sign')
        if callable(sign):
            if request is None or client is None or not callable(getattr(client, 'prepare', None)) or not callable(getattr(client, 'bind_signature', None)):
                raise TypeError('Signing requires a prepared transport and final request')
            if request.allow_redirects:
                raise ValueError('Signed requests cannot be automatically redirected')
            prepared = client.prepare(replace(request, headers=merge_headers(request.headers, headers)))
            def sign_request():
                material = _checked_headers(invoke(sign, prepared, deepcopy(config), credential))
                _register_secrets(material, getattr(ctx, 'redactor', None))
                client.bind_signature(prepared, material)
                return material
            signed = _auxiliary(ctx, name, 'sign', sign_request, request)
            headers = merge_headers(headers, signed)
    headers = _checked_headers(headers)
    _register_secrets(headers, getattr(ctx, 'redactor', None))
    return headers


def refresh_auth(config, ctx, status_code, *, cleanup=False):
    """Return whether credentials changed. Caller alone decides authorised replay."""
    if status_code != 401 or not config.get('refresh', False):
        return False
    validate_auth(config, ctx, runtime=True)
    name = config.get('refresh_provider', config.get('provider', config.get('type', 'bearer')))
    key = (name, config['credential_ref'])
    counts = getattr(ctx, '_auth_refresh_counts', None)
    if counts is None:
        counts = ctx._auth_refresh_counts = {}
    if counts.get(key, 0) >= config.get('max_refreshes', 1):
        return False
    counts[key] = counts.get(key, 0) + 1
    refresh = ctx.providers[name].refresh
    args = deepcopy(config), _credential(config, ctx)
    control = getattr(ctx, 'control', None)
    def refresh_credential():
        value = control.call(refresh, *args, timeout=config.get('timeout', 30), cleanup=cleanup) if control else refresh(*args)
        if value is None:
            raise ValueError('Refresh provider returned no credential')
        return value
    value = _auxiliary(ctx, name, 'refresh', refresh_credential)
    _register_secrets(value, getattr(ctx, 'redactor', None))
    if not hasattr(ctx, '_auth_credentials'):
        ctx._auth_credentials = {}
    ctx._auth_credentials[config['credential_ref']] = deepcopy(value)
    return True
