"""Real wire verification against an in-process, loopback-only HTTP server."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import hashlib
import hmac
import multiprocessing
import threading
import time
from dataclasses import replace
from urllib.parse import urlsplit

import pytest

from app.engine.api_engine.http.client import HttpClient
from app.engine.api_engine.runtime import RunControl, RunCancelled, RunDeadlineExceeded
from app.engine.api_engine.specs import RequestSpec
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.extensions.auth import prepare_auth
from app.engine.api_engine.security import Redactor


def signing_bytes(method, path, headers, body):
    prefix = '\n'.join([method, path, headers.get('Host', ''),
                        headers.get('Content-Type', ''), headers.get('Content-Length', '')])
    return prefix.encode() + b'\n' + (body or b'')


class RequestSigner:
    def sign(self, prepared, config, credential):
        url = urlsplit(prepared.url)
        target = url.path + ('?' + url.query if url.query else '')
        digest = hmac.new(credential.encode(), signing_bytes(prepared.method, target,
                          prepared.headers, prepared.body_bytes), hashlib.sha256).hexdigest()
        return {'X-Signature': digest}


class AuthenticatedRequestSigner(RequestSigner):
    def authenticate(self, config, credential):
        return {'Authorization': 'Bearer ' + credential}

    def sign(self, prepared, config, credential):
        assert prepared.headers['Authorization'] == 'Bearer ' + credential
        return super().sign(prepared, config, credential)


class LocalHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            # Closing a terminated worker's socket is the expected outcome.
            pass

    def handle_request(self):
        size = int(self.headers.get('Content-Length', '0'))
        body = self.rfile.read(size)
        if self.path == '/slow':
            self.close_connection = True
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', '200')
            self.end_headers()
            self.server.slow_started.set()
            try:
                for _ in range(200):
                    self.wfile.write(b'x')
                    self.wfile.flush()
                    time.sleep(.02)
            except (BrokenPipeError, ConnectionResetError):
                self.server.slow_disconnected.set()
            return
        if self.path == '/html':
            output, content_type = b'<html>transport ready</html>', 'text/html; charset=utf-8'
        else:
            value = {'wire': body.decode('utf-8'), 'method': self.command,
                     'cookie': self.headers.get('Cookie')}
            if self.path.startswith('/signed'):
                expected = hmac.new(b'local-signing-key', signing_bytes(self.command, self.path,
                                    self.headers, body), hashlib.sha256).hexdigest()
                value['signature_valid'] = hmac.compare_digest(expected, self.headers.get('X-Signature', ''))
                value['query'] = urlsplit(self.path).query
                value['authorization'] = self.headers.get('Authorization')
            output = json.dumps(value).encode()
            content_type = 'application/json'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(output)))
        if self.path == '/cookie':
            self.send_header('Set-Cookie', 'local_session=one; Path=/')
        self.end_headers()
        self.wfile.write(output)

    do_GET = do_POST = do_DELETE = handle_request


@pytest.fixture
def local_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), LocalHandler)
    server.slow_started = threading.Event()
    server.slow_disconnected = threading.Event()
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .03}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize('value,provided,wire', [(False, True, 'false'), (0, True, '0'),
    ('', True, '""'), ([], True, '[]'), ({}, True, '{}'), (None, True, 'null'), (None, False, '')])
def test_actual_delete_wire_keeps_falsey_null_and_absent_distinct(local_server, value, provided, wire):
    url, _ = local_server
    client = HttpClient()
    try:
        request, response, error, _ = client.send(RequestSpec('wire', 'DELETE', url + '/echo',
            body=value, body_provided=provided), control=RunControl(timeout=8))
        assert error is None and response.body['method'] == 'DELETE'
        assert response.body['wire'] == wire
        assert request.body_bytes == (wire.encode() if provided else None)
    finally:
        client.close()


def test_actual_html_and_cookie_chain_and_cross_run_isolation(local_server):
    url, _ = local_server
    first, second = HttpClient(), HttpClient()
    control = RunControl(timeout=15)
    try:
        _, html, error, _ = first.send(RequestSpec('html', 'GET', url + '/html'), control=control)
        assert error is None and html.body_raw == '<html>transport ready</html>'
        assert html.body_bytes == b'<html>transport ready</html>'
        _, initial, _, _ = first.send(RequestSpec('set', 'GET', url + '/cookie'), control=control)
        _, chain, _, _ = first.send(RequestSpec('next', 'GET', url + '/echo'), control=control)
        _, other, _, _ = second.send(RequestSpec('other', 'GET', url + '/echo'), control=control)
        assert initial.body['cookie'] is None
        assert chain.body['cookie'] == 'local_session=one'
        assert other.body['cookie'] is None
    finally:
        first.close(); second.close()


def test_actual_raw_unicode_bytes_and_content_length(local_server):
    url, _ = local_server
    client = HttpClient()
    try:
        request, response, error, _ = client.send(RequestSpec('raw', 'POST', url + '/echo',
            body='中文é', body_type='raw', body_provided=True), control=RunControl(timeout=8))
        assert error is None and response.body['wire'] == '中文é'
        assert request.body_bytes == '中文é'.encode('utf-8')
        assert int(request.headers['Content-Length']) == len(request.body_bytes)
    finally:
        client.close()


def test_trickling_response_obeys_total_deadline_and_leaves_no_worker(local_server):
    url, server = local_server
    client = HttpClient()
    start = time.monotonic()
    try:
        with pytest.raises(RunDeadlineExceeded):
            client.send(RequestSpec('slow', 'GET', url + '/slow', timeout=.8), control=RunControl(timeout=8))
        assert server.slow_started.is_set(), 'The request must reach the actual local wire'
        assert time.monotonic() - start < 1.5
        assert not multiprocessing.active_children()
        assert server.slow_disconnected.wait(timeout=1), 'Killed worker must close its local socket'
    finally:
        client.close()


def test_cancelling_inflight_socket_kills_worker_and_disconnects(local_server):
    url, server = local_server
    client = HttpClient()
    control = RunControl(timeout=8, cancel_check=server.slow_started.is_set)
    try:
        with pytest.raises(RunCancelled):
            client.send(RequestSpec('cancel', 'GET', url + '/slow', timeout=6), control=control)
        assert server.slow_started.is_set()
        assert not multiprocessing.active_children()
        assert server.slow_disconnected.wait(timeout=1)
    finally:
        client.close()


@pytest.mark.parametrize('body,body_type', [(None, 'json'), ({'中文': False, 'values': [0, '']}, 'json'),
                                          ('raw 中文', 'raw')])
def test_signer_input_matches_actual_method_url_query_headers_and_body(local_server, body, body_type):
    url, _ = local_server
    client = HttpClient()
    ctx = ExecutionContext(policy={'credentials': {'local': 'local-signing-key'}}, providers={'signer': RequestSigner()})
    ctx.control, ctx.redactor = RunControl(timeout=10), Redactor()
    events = []
    ctx.emit = events.append
    request = RequestSpec('signed', 'DELETE', url + '/signed', params={'q': '中文 +', 'n': [1, 2]},
                          headers={'content-type': 'application/custom'},
                          body=body, body_type=body_type, body_provided=True,
                          auth={'provider': 'signer', 'credential_ref': 'local'})
    try:
        headers = prepare_auth(request.auth, ctx, request=request, client=client)
        signed = replace(request, headers={**request.headers, **headers})
        record, response, error, _ = client.send(signed, control=ctx.control)
        assert error is None and response.body['signature_valid'] is True
        assert response.body['wire'].encode() == record.body_bytes
        assert response.body['query'] == 'q=%E4%B8%AD%E6%96%87+%2B&n=1&n=2'
        assert [event['type'] for event in events] == ['auth_started', 'auth_finished']
        assert events[0]['phase'] == 'sign' and 'local-signing-key' not in str(events)
    finally:
        client.close()


def test_signer_replaces_mixed_case_auth_for_main_and_poll(local_server):
    from app.engine.api_engine import ApiEngine
    url, _ = local_server
    ctx = ExecutionContext(policy={'credentials': {'local': 'local-signing-key'}},
                           providers={'signer': AuthenticatedRequestSigner()})
    result = ApiEngine(default_reporters=[]).run({'requests': [{
        'method': 'GET', 'url': url + '/signed',
        'headers': {'Authorization': 'old-first', 'authorization': 'old-last'},
        'auth': {'provider': 'signer', 'credential_ref': 'local'},
        'assertions': [{'type': 'json_path', 'config': {'path': '$.signature_valid', 'value': True}}],
        'poll': {'timeout': 10, 'conditions': [
            {'type': 'json_path', 'config': {'path': '$.signature_valid', 'value': True}}]},
    }]}, context=ctx)
    assert result.gate == 'passed', result.to_dict()
    main = result.steps[0]
    assert main.response.body['authorization'] == 'Bearer local-signing-key'
    authorization = [(name, value) for name, value in main.request.headers.items() if name.lower() == 'authorization']
    assert authorization == [('Authorization', 'Bearer local-signing-key')]
    assert [event['phase'] for event in result.events if event['type'] == 'auth_finished'] == ['prepare', 'sign', 'prepare', 'sign']
