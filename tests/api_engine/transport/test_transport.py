from __future__ import annotations

import json
import requests
import pytest

from app.services.request_factory import RequestFactory, get_request_factory
from app.engine.api_engine.http.client import HttpClient
from app.engine.api_engine.results import RequestRecord
from app.engine.api_engine.runtime import RunControl
from app.engine.api_engine.security import TargetPolicy
from app.engine.api_engine.specs import RequestSpec


class FakeSession(requests.Session):
    __attrs__ = requests.Session.__attrs__ + ['responses', 'calls', 'did_close']

    def __init__(self, responses=None):
        super().__init__()
        self.responses = list(responses or [(200, {}, b'{"ok": true}')])
        self.calls = []
        self.did_close = False

    def send(self, prepared, **kwargs):
        self.calls.append({**kwargs, 'method': prepared.method, 'url': prepared.url,
                           'headers': dict(prepared.headers), 'data': prepared.body})
        status, headers, body = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        response = requests.Response()
        response.status_code, response.headers, response.reason = status, headers, 'Mock'
        response.url, response.request = prepared.url, prepared
        response._content, response._content_consumed, response.encoding = body, True, 'utf-8'
        self.cookies.set('session', 'run-cookie')
        return response

    def close(self):
        self.did_close = True
        super().close()


class ConnectionFailureSession(FakeSession):
    def send(self, prepared, **kwargs):
        self.calls.append({'url': prepared.url})
        raise requests.exceptions.ConnectionError('Synthetic connection failure')


def fail_response_read(**kwargs):
    raise requests.exceptions.ChunkedEncodingError('Synthetic response read failure')


class ResponseReadFailureSession(FakeSession):
    def send(self, prepared, **kwargs):
        response = super().send(prepared, **kwargs)
        response.iter_content = fail_response_read
        return response


@pytest.mark.parametrize('session_type,includes_params,error_type', [
    (FakeSession, True, None),
    (ConnectionFailureSession, True, 'ConnectionError'),
    (ResponseReadFailureSession, True, 'ChunkedEncodingError'),
])
def test_request_url_marks_query_encoding_at_the_recorded_transport_stage(session_type, includes_params, error_type):
    original_url = 'https://example.test/search?existing=1'
    encoded_url = original_url + '&q=%E4%B8%AD%E6%96%87+%2B&tag=a&tag=b'
    params = {'q': '中文 +', 'tag': ['a', 'b']}
    session = session_type()
    client = HttpClient(factory=RequestFactory(session=session))
    try:
        request, response, error, actual_error_type = client.send(
            RequestSpec('query metadata', 'GET', original_url, params=params))
        assert session.calls[0]['url'] == encoded_url
        assert request.url_includes_params is includes_params
        assert request.url == (encoded_url if includes_params else original_url)
        assert request.params == params
        assert request.to_dict()['url_includes_params'] is includes_params
        assert actual_error_type == error_type
        assert (response is not None) is (error_type is None)
        assert (error is None) is (error_type is None)
    finally:
        client.close()
    assert session.did_close


@pytest.mark.parametrize('recorded', [{}, {
    'url': 'https://example.test/search?q=already-present',
    'params': {'q': 'already-present'}, 'body_bytes': b'',
}])
def test_legacy_transport_query_encoding_remains_unknown(recorded):
    rendered = RequestSpec('legacy', 'GET', 'https://example.test/search')
    request = HttpClient._build_request_record(rendered, {'request': recorded})
    assert request.url_includes_params is None
    assert request.to_dict()['url_includes_params'] is None
    positional = RequestRecord('GET', rendered.url, {}, {}, None, 'raw', False, None)
    assert positional.url_includes_params is None and positional.body_provided is False


@pytest.mark.parametrize('value,expected', [(False, b'false'), (0, b'0'), ('', b'""'),
                                            ([], b'[]'), ({}, b'{}'), (None, b'null')])
def test_explicit_falsey_bodies_are_transmitted_on_delete(value, expected):
    session = FakeSession()
    factory = RequestFactory(session=session)
    result = factory.execute('DELETE', 'https://example.test/resource', body=value)
    assert result['success']
    assert session.calls[0]['data'] == expected
    assert result['request']['body_bytes'] == expected
    assert result['request']['body_provided'] is True


def test_missing_body_and_explicit_null_are_distinct():
    session = FakeSession()
    factory = RequestFactory(session=session)
    missing = factory.execute('POST', 'https://example.test')
    null = factory.execute('POST', 'https://example.test', body=None)
    assert missing['request']['body_bytes'] is None
    assert missing['request']['body_provided'] is False
    assert null['request']['body_bytes'] == b'null'


@pytest.mark.parametrize('body,body_type,expected', [({'tag': ['a', 'b']}, 'form', b'tag=a&tag=b'),
                                                  ('raw text', 'raw', b'raw text')])
def test_form_and_raw_wire_values(body, body_type, expected):
    result = RequestFactory(session=FakeSession()).execute('POST', 'https://example.test', body=body, body_type=body_type)
    assert result['request']['body_bytes'] == expected


def test_html_and_empty_responses_keep_raw_evidence():
    session = FakeSession([(200, {'Content-Type': 'text/html'}, b'<html>ready</html>'), (204, {}, b'')])
    client = HttpClient(factory=RequestFactory(session=session))
    _, html, error, _ = client.send(RequestSpec('html', 'GET', 'https://example.test'))
    assert error is None and html.body_raw == '<html>ready</html>'
    assert html.body == '<html>ready</html>'
    assert html.body_bytes == b'<html>ready</html>'
    _, empty, _, _ = client.send(RequestSpec('empty', 'GET', 'https://example.test'))
    assert empty.body_raw == '' and empty.size == 0


def test_size_cap_and_secure_defaults_and_timeout_isolation():
    session = FakeSession([(200, {}, b'12345')])
    factory = RequestFactory(timeout=9, session=session)
    result = factory.execute('GET', 'https://example.test', timeout=2, max_response_bytes=4)
    assert result['error']['type'] == 'ResponseTooLarge'
    assert factory.timeout == 9 and session.trust_env is False
    assert session.calls[0]['verify'] is True and session.calls[0]['allow_redirects'] is False
    assert session.calls[0]['proxies'] == {}


@pytest.mark.parametrize('timeout', [float('inf'), float('nan'), -1, True])
def test_bad_timeout_never_reaches_transport(timeout):
    session = FakeSession()
    assert RequestFactory(session=session).execute('GET', 'https://example.test', timeout=timeout)['success'] is False
    assert session.calls == []


def test_factories_are_independent_and_clone_has_no_cookie():
    first, second = get_request_factory(), get_request_factory()
    first.session.cookies.set('secret', 'a')
    clone = first.clone()
    assert first is not second and not second.session.cookies and not clone.session.cookies
    first.close(); second.close(); clone.close()


def test_same_origin_redirect_is_checked_each_hop():
    session = FakeSession([(302, {'Location': '/next'}, b''), (200, {}, b'ok')])
    observed = []
    result = RequestFactory(session=session).execute('GET', 'https://example.test/start', allow_redirects=True,
                                                     target_policy=lambda url: observed.append(url))
    assert result['success'] and observed == ['https://example.test/start', 'https://example.test/next']


@pytest.mark.parametrize('method,location', [('GET', 'https://other.test/x'), ('POST', '/next')])
def test_redirect_cannot_leak_credentials_or_replay_a_write(method, location):
    session = FakeSession([(302, {'Location': location}, b'')])
    result = RequestFactory(session=session).execute(method, 'https://example.test/start', allow_redirects=True,
                                                     headers={'Authorization': 'Bearer test'})
    assert result['error']['type'] == 'RedirectPolicyError' and len(session.calls) == 1


def test_origin_policy_rejects_before_dispatch():
    session = FakeSession()
    result = RequestFactory(session=session).execute('GET', 'https://other.test/',
                                target_policy=TargetPolicy(['https://example.test']))
    assert result['error']['type'] == 'PermissionError' and not session.calls
    assert result['request']['url_includes_params'] is False
    assert HttpClient._build_request_record(
        RequestSpec('rejected', 'GET', 'https://other.test/'), result).to_snapshot() is None


def test_same_origin_redirect_cannot_introduce_url_credentials():
    session = FakeSession([(302, {'Location': 'https://user:password@example.test/next'}, b'')])
    result = RequestFactory(session=session).execute('GET', 'https://example.test', allow_redirects=True)
    assert result['error']['type'] == 'RedirectPolicyError' and len(session.calls) == 1


def test_managed_http_transfers_cookie_state_without_shared_session():
    client = HttpClient(factory=RequestFactory(session=FakeSession()))
    control = RunControl(timeout=10)
    first, _, error, _ = client.send(RequestSpec('one', 'GET', 'https://example.test'), control=control)
    second, _, second_error, _ = client.send(RequestSpec('two', 'GET', 'https://example.test'), control=control)
    assert error is None and second_error is None
    assert first.url_includes_params is True and second.url_includes_params is True
    assert not first.headers.get('Cookie') and second.headers['Cookie'] == 'session=run-cookie'
    assert not client.clone()._default_factory.session.cookies
    assert client._default_factory.session.did_close is False
    client.close()
    assert client._default_factory.session.did_close


def test_prepare_is_pure_immutable_picklable_and_includes_encoded_query():
    import pickle
    session = FakeSession()
    client = HttpClient(factory=RequestFactory(session=session))
    request = RequestSpec('prepare', 'DELETE', 'https://example.test/path',
        params={'q': '中文 +', 'n': [1, 2]}, body={'name': '中文'}, body_provided=True)
    prepared = client.prepare(request)
    assert prepared.method == 'DELETE' and prepared.body_bytes == '{"name": "中文"}'.encode()
    assert prepared.url == 'https://example.test/path?q=%E4%B8%AD%E6%96%87+%2B&n=1&n=2'
    assert prepared.headers['Content-Length'] == str(len(prepared.body_bytes))
    assert prepared.headers['Host'] == 'example.test'
    exposed = prepared.headers
    exposed['Host'] = 'untrusted.test'
    assert prepared.headers['Host'] == 'example.test' and pickle.loads(pickle.dumps(prepared)) == prepared
    assert session.calls == []


def test_signed_material_cannot_change_before_dispatch():
    from dataclasses import replace
    session = FakeSession()
    client = HttpClient(factory=RequestFactory(session=session))
    request = RequestSpec('signed', 'POST', 'https://example.test/path', body={'id': 1}, body_provided=True)
    prepared = client.prepare(request)
    client.bind_signature(prepared, {'X-Signature': 'derived-proof'})
    changed = replace(request, body={'id': 2}, headers={'X-Signature': 'derived-proof'})
    with pytest.raises(ValueError, match='changed after signing'): client.send(changed)
    assert session.calls == []
    with pytest.raises(ValueError, match='transport headers'):
        client.bind_signature(prepared, {'Content-Length': '1234'})
