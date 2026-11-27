"""Process boundary for trusted, pure-state transport adapters.

Injected adapters may keep only primitive containers and engine DTOs in their
instance dictionary. They must not own parent-process connections, sessions,
locks, file descriptors or callbacks. Each send owns any temporary IO resources
and must release them with with/finally. Stateful live HTTP uses HttpClient.

Only class identities and checked state cross the worker boundary; custom
__getstate__/__reduce__ methods are never invoked on the parent adapter. clone
and close execute in the worker and explicitly return their new pure state.
This is an execution contract for trusted plugins, not an untrusted-code sandbox.
"""
from __future__ import annotations

from dataclasses import is_dataclass
from datetime import date, datetime

from ..results import RequestRecord, ResponseRecord


class CustomTransportError(TypeError):
    pass


def _validate_state(value, seen=None, depth=0):
    if depth > 100:
        raise CustomTransportError('Custom transport state exceeds maximum nesting')
    if type(value) in (type(None), bool, str, bytes, int, float, date, datetime):
        return
    seen = set() if seen is None else seen
    identity = id(value)
    if identity in seen:
        raise CustomTransportError('Custom transport state cannot contain cycles')
    seen.add(identity)
    try:
        if type(value) is dict:
            for key, item in dict.items(value):
                if type(key) not in (str, int, float, bool, type(None)):
                    raise CustomTransportError('Custom transport state keys must be primitive values')
                _validate_state(item, seen, depth + 1)
        elif type(value) in (list, tuple, set, frozenset):
            for item in value:
                _validate_state(item, seen, depth + 1)
        elif is_dataclass(value) and type(value).__module__ in (
                'app.engine.api_engine.specs', 'app.engine.api_engine.results'):
            _validate_state(object.__getattribute__(value, '__dict__'), seen, depth + 1)
        else:
            raise CustomTransportError('Custom transports require pure state; live resources and callbacks are forbidden')
    finally:
        seen.discard(identity)


def transport_state(client):
    try:
        state = object.__getattribute__(client, '__dict__')
    except AttributeError as exc:
        raise CustomTransportError('Custom transports require a pure-state instance dictionary') from exc
    _validate_state(state)
    return dict(state)


def restore_transport(cls, state):
    _validate_state(state)
    client = object.__new__(cls)
    object.__getattribute__(client, '__dict__').update(state)
    return client


def apply_transport_state(client, state):
    _validate_state(state)
    target = object.__getattribute__(client, '__dict__')
    target.clear()
    target.update(state)


def clone_custom_transport(cls, state):
    source = restore_transport(cls, state)
    clone = source.clone()
    return type(clone), transport_state(clone), transport_state(source)


def close_custom_transport(cls, state):
    client = restore_transport(cls, state)
    error = None
    try:
        client.close()
    except BaseException as exc:
        error = {'type': type(exc).__name__, 'message': str(exc)}
    return transport_state(client), error


def send_custom_transport(cls, state, request):
    client = restore_transport(cls, state)
    result = client.send(request)
    if not isinstance(result, (tuple, list)) or len(result) != 4:
        raise CustomTransportError('Transport send must return a four-item response tuple')
    record, response, error, error_type = result
    if record is not None and type(record) is not RequestRecord:
        raise CustomTransportError('Transport request evidence must be RequestRecord')
    if response is not None and type(response) is not ResponseRecord:
        raise CustomTransportError('Transport response must be ResponseRecord')
    if error is not None and not isinstance(error, str):
        raise CustomTransportError('Transport error must be text or None')
    if error_type is not None and not isinstance(error_type, str):
        raise CustomTransportError('Transport error_type must be text or None')
    if not error and (record is None or response is None):
        raise CustomTransportError('Successful transport must include request and response evidence')
    if response is not None and type(response.status_code) is not int:
        raise CustomTransportError('Transport response status_code must be an integer')
    _validate_state(result)
    return result, transport_state(client)
