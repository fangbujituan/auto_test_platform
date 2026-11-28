"""Real HTTP through the saved-API route: disposable SQLite and loopback only."""
import base64
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from types import SimpleNamespace

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.results import RequestRecord, ResponseRecord, StepResult
from app.engine.api_engine.security import MASK
from app.models.api import Api
from app.models.api_engine_run import ApiEngineRun
from app.models.base import db
from app.routes import api as api_routes
from tests.api_engine.platform.test_host import HEADERS, app as host_app


# Synthetic test values, used exclusively against the server created below.
REQUEST_TOKEN = "loopback-request-token-only"
REQUEST_COOKIE = "loopback-request-cookie-only"
REQUEST_PASSWORD = "loopback-request-password-only"
RESPONSE_TOKEN = "loopback-response-token-only"
RESPONSE_COOKIE = "loopback-response-cookie-only"


class LoopbackHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_request(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.server.observed.append({"method": self.command, "path": self.path,
                                     "headers": dict(self.headers), "body": raw})
        status = 401 if self.path == "/unauthorized" else 200
        payload = {"ok": status == 200, "message": "请先登录" if status == 401 else "ready"}
        if self.path == "/credentials":
            payload.update(access_token=RESPONSE_TOKEN,
                           echo=self.headers["Authorization"].removeprefix("Bearer "),
                           request_body=json.loads(raw))
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self.path == "/credentials":
            self.send_header("Set-Cookie", f"loopback_response={RESPONSE_COOKIE}; Path=/")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = handle_request


@pytest.fixture
def local_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), LoopbackHandler)
    server.observed = []
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.03}, daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}",
                              observed=server.observed)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture(params=["legacy", "managed-sync"])
def real_api(request, monkeypatch, local_server):
    # The shared fixture can opt into external DBs; this module always forbids it.
    monkeypatch.delenv("API_ENGINE_TEST_DATABASE_URI", raising=False)
    monkeypatch.delenv("API_ENGINE_ALLOW_TEMP_DATABASE", raising=False)
    app = request.getfixturevalue("host_app")
    app.config.update(API_ENGINE_V2_ENABLED=request.param == "managed-sync",
                      API_ENGINE_PROJECT_POLICIES={"1": {
                          "allowed_origins": [local_server.url],
                          "allowed_methods": ["GET", "POST"],
                      }})
    # Keep the real HttpClient and default ConsoleReporter, including spawn calls.
    app.extensions["api_engine_factory"] = ApiEngine
    monkeypatch.setattr(api_routes, "get_api_engine", ApiEngine)
    app.extensions["test_api"].register_blueprint(api_routes.api_blp)
    with app.app_context():
        assert db.engine.dialect.name == "sqlite"
        db.session.add(Api(id=140, project_id=1, name="Real loopback HTTP",
                           method="GET", path="/json", base_url=local_server.url,
                           timeout=5, assertions=[]))
        db.session.commit()
    return SimpleNamespace(app=app, client=app.test_client(use_cookies=False),
                           server=local_server, entry=request.param)


def execute(real_api, **overrides):
    response = real_api.client.post("/api/projects/1/apis/140/test",
        json={"method": "GET", "path": "/json", "base_url": real_api.server.url,
              "timeout": 5, **overrides}, headers=HEADERS)
    assert response.status_code == 200, response.json
    assert response.json["code"] == 0, response.json
    assert response.json["data"]["success"] is True
    assert response.json["data"]["error"] is None
    return response.json["data"]


def test_real_json_response_bytes_are_serializable_by_flask(real_api):
    result = execute(real_api)
    assert result["request"]["url"] == real_api.server.url + "/json"
    assert result["response"]["status_code"] == 200
    assert result["response"]["body"] == {"ok": True, "message": "ready"}
    assert json.loads(result["response"]["body_bytes"]) == result["response"]["body"]
    assert [(item["method"], item["path"]) for item in real_api.server.observed] == [("GET", "/json")]
    # Synthetic platform authentication must not be forwarded to the tested API.
    assert "Cookie" not in real_api.server.observed[0]["headers"]


def test_real_http_401_is_a_tested_response_not_a_platform_500(real_api):
    result = execute(real_api, path="/unauthorized")
    assert result["response"]["status_code"] == 401
    assert result["response"]["body"] == {"ok": False, "message": "请先登录"}
    assert result["passed"] is False
    assert [item["path"] for item in real_api.server.observed] == ["/unauthorized"]


def test_real_request_and_response_credentials_are_redacted(real_api):
    result = execute(real_api, method="POST", path="/credentials",
        headers={"Authorization": f"Bearer {REQUEST_TOKEN}",
                 "Cookie": f"loopback_request={REQUEST_COOKIE}"},
        body={"password": REQUEST_PASSWORD}, body_type="json")
    assert len(real_api.server.observed) == 1
    observed = real_api.server.observed[0]
    assert observed["headers"]["Authorization"] == f"Bearer {REQUEST_TOKEN}"
    assert observed["headers"]["Cookie"] == f"loopback_request={REQUEST_COOKIE}"
    assert json.loads(observed["body"]) == {"password": REQUEST_PASSWORD}
    serialized = json.dumps(result, ensure_ascii=False)
    for secret in (REQUEST_TOKEN, REQUEST_COOKIE, REQUEST_PASSWORD, RESPONSE_TOKEN, RESPONSE_COOKIE):
        assert secret not in serialized
    assert result["request"]["headers"]["Authorization"] == MASK
    assert result["request"]["headers"]["Cookie"] == MASK
    assert result["request"]["body"]["password"] == MASK
    assert result["response"]["headers"]["Set-Cookie"] == MASK
    assert result["response"]["body"]["access_token"] == MASK
    assert result["response"]["body"]["echo"] == MASK


def test_legacy_projection_handles_binary_evidence_without_a_run_redactor():
    timestamp = datetime.now()
    secret = "dto-test-secret-only"
    protected_bytes = b"\xff\x00" + secret.encode()
    response_bytes = b"\x00\xff\x01"
    step = StepResult(name="binary evidence", api_id=140, step_index=0, passed=False,
        request=RequestRecord("POST", "http://127.0.0.1/binary",
                              {"Authorization": f"Bearer {secret}"}, {},
                              protected_bytes, "raw", body_provided=True, body_bytes=protected_bytes),
        response=ResponseRecord(200, "OK", {}, None, None, len(response_bytes), None, 1,
                                body_bytes=response_bytes),
        assertions=[], extracts=[], duration=0.001, started_at=timestamp, finished_at=timestamp)
    result = api_routes._step_to_legacy_response(step)
    serialized = json.dumps(result)
    assert secret not in serialized
    assert result["request"]["body"] == MASK
    assert result["request"]["body_bytes"] == MASK
    assert result["response"]["body_bytes"] == {
        "encoding": "base64", "data": base64.b64encode(response_bytes).decode(),
    }


@pytest.mark.parametrize('includes_params', [True, False, None])
def test_request_query_encoding_metadata_survives_public_response_projection(includes_params):
    timestamp = datetime.now()
    step = StepResult(name='query metadata', api_id=140, step_index=0, passed=True,
        request=RequestRecord('GET', 'https://example.test/query?existing=1', {}, {'tag': ['a', 'b']},
                              None, 'json', body_provided=False, url_includes_params=includes_params),
        response=ResponseRecord(200, 'OK', {}, {}, '{}', 2, 'utf-8', 1),
        assertions=[], extracts=[], duration=0.001, started_at=timestamp, finished_at=timestamp)

    legacy = api_routes._step_to_legacy_response(step)
    # Exercise the managed model's public serializer without inserting a DB row.
    record = ApiEngineRun(run_id='query-metadata', state='finished', effective_mode='debug',
                          result={'steps': [step.to_dict()]})
    managed = api_routes._managed_to_legacy_response(record)
    for result in (legacy, managed):
        encoded = json.loads(json.dumps(result))
        assert encoded['request']['url_includes_params'] is includes_params
        assert encoded['request']['params'] == {'tag': ['a', 'b']}
