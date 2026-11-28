"""Live request evidence is opt-in and never becomes durable unredacted output.

Only disposable SQLite and an in-memory requests.Session are used here. No
business HTTP service or database is accessed, including through child workers.
"""
import base64
import json

import pytest
import requests

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.http.client import HttpClient
from app.engine.api_engine.results import RequestRecord
from app.engine.api_engine.security import MASK
from app.models.api import Api
from app.models.api_engine_run import ApiEngineRun, ApiEngineHostState, ApiEngineStep, ApiEngineAttempt
from app.models.base import db
from app.models.case import TestCase as Case
from app.models.env_variable import GlobalParam, GlobalVariable
from app.routes import api as api_routes
from app.services import api_engine_host as host
from app.services.auth import init_auth
from app.services.auth.session import activate_policy
from app.services.request_factory import RequestFactory
from tests.api_engine.platform.test_host import HEADERS, app as host_app, spec


# Synthetic values belonging only to the fake Session and disposable database.
TOKEN = "snapshot-test-token-only"
PASSWORD = "snapshot-test-password-only"
COOKIE = "snapshot-test-cookie-only"
API_PATH = "/api/projects/1/apis/140/test"
CASE_PATH = "/api/projects/1/apis/140/cases/141/test"


class SnapshotSession(requests.Session):
    def __init__(self):
        super().__init__()
        self.cookies.set("session", COOKIE)

    def send(self, prepared, **kwargs):
        response = requests.Response()
        response.status_code, response.reason = 200, "Fake response"
        response.headers = {"Content-Type": "application/json"}
        response.url, response.request = prepared.url, prepared
        response._content = b'{"ok": true}'
        response._content_consumed, response.encoding = True, "utf-8"
        return response


class SnapshotEngine(ApiEngine):
    calls = 0

    def __init__(self):
        super().__init__(http_client=HttpClient(factory=RequestFactory(session_factory=SnapshotSession)),
                         default_reporters=[])

    def run(self, *args, **kwargs):
        type(self).calls += 1
        return super().run(*args, **kwargs)


@pytest.fixture
def snapshot_app(request, monkeypatch):
    # The imported fixture supports external databases; this suite never does.
    monkeypatch.delenv("API_ENGINE_TEST_DATABASE_URI", raising=False)
    monkeypatch.delenv("API_ENGINE_ALLOW_TEMP_DATABASE", raising=False)
    app = request.getfixturevalue("host_app")
    app.config.update(API_ENGINE_SYNC_WAIT_SECONDS=0,
                      AUTH_MODE="local", AUTH_ENV="development", AUTH_COOKIE_SECURE=False,
                      AUTH_SESSION_EPOCH=1, AUTH_PUBLIC_BASE_URL="http://localhost",
                      AUTH_TRUSTED_PROXY_HOPS=0, SSO_CONFIG_FILE="",
                      API_ENGINE_PROJECT_POLICIES={"1": {
                          "allowed_origins": ["https://example.test"],
                          "allowed_methods": ["GET", "POST"],
                      }})
    app.extensions["test_api"].register_blueprint(api_routes.api_blp)
    init_auth(app)
    app.extensions["api_engine_factory"] = SnapshotEngine
    monkeypatch.setattr(api_routes, "get_api_engine", SnapshotEngine)
    SnapshotEngine.calls = 0
    with app.app_context():
        assert db.engine.dialect.name == "sqlite"
        activate_policy()
        db.session.add_all([
            Api(id=140, project_id=1, name="Snapshot test", method="POST",
                path="/echo?existing=1", base_url="https://example.test",
                headers={"Authorization": "Bearer {{token}}"},
                params={"q": "{{query}}", "tag": ["a", "b"]},
                body={"password": "{{password}}", "values": [False, 0, "", None, [], {}]},
                body_type="json", timeout=5, assertions=[]),
            Case(id=141, project_id=1, api_id=140, name="Derived snapshot",
                 url="/echo?existing=1", request_overrides={}),
            GlobalVariable(project_id=1, name="token", value=TOKEN),
            GlobalVariable(project_id=1, name="password", value=PASSWORD),
            GlobalVariable(project_id=1, name="query", value="中文 +"),
            GlobalParam(project_id=1, name="X-Global", value="global-value"),
        ])
        db.session.commit()
    return app


def execute(app, path=API_PATH, *, key="snapshot", **body):
    return app.test_client(use_cookies=False).post(
        path, json=body, headers={**HEADERS, "Idempotency-Key": key})


def assert_raw_request(snapshot):
    assert snapshot["method"] == "POST"
    assert snapshot["url"] == "https://example.test/echo?existing=1&q=%E4%B8%AD%E6%96%87+%2B&tag=a&tag=b"
    assert snapshot["url_includes_params"] is True
    assert snapshot["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert snapshot["headers"]["Cookie"] == f"session={COOKIE}"
    assert snapshot["headers"]["X-Global"] == "global-value"
    assert snapshot["headers"]["Host"] == "example.test"
    body = {"password": PASSWORD, "values": [False, 0, "", None, [], {}]}
    assert snapshot["body"] == body
    assert snapshot["body_bytes"] == json.dumps(body, ensure_ascii=False)
    assert snapshot["headers"]["Content-Length"] == str(len(snapshot["body_bytes"].encode()))


def assert_no_raw_snapshot(value):
    text = json.dumps(value, ensure_ascii=False)
    for secret in (TOKEN, PASSWORD, COOKIE):
        assert secret not in text
    assert "request_snapshot" not in text


@pytest.mark.parametrize("managed", [False, True], ids=["legacy", "managed"])
@pytest.mark.parametrize("path", [API_PATH, CASE_PATH], ids=["api", "case"])
def test_detail_opt_in_returns_prepared_request_but_persistence_stays_redacted(snapshot_app, managed, path):
    snapshot_app.config["API_ENGINE_V2_ENABLED"] = managed
    response = execute(snapshot_app, path, include_request_snapshot=True)
    assert response.status_code == 200, response.json
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json["data"]
    assert data["request_snapshot_available"] is True
    assert_raw_request(data["request_snapshot"])
    assert data["request"]["headers"]["Authorization"] == MASK
    assert data["request"]["headers"]["Cookie"] == MASK
    assert data["request"]["body"]["password"] == MASK
    assert SnapshotEngine.calls == 1
    if managed:
        with snapshot_app.app_context():
            record = ApiEngineRun.query.one()
            assert record.state == "finished"
            assert_no_raw_snapshot(record.result)
            assert_no_raw_snapshot(record.to_dict(include_result=True))
            assert not hasattr(record, "_request_snapshot")
            steps = ApiEngineStep.query.all()
            attempts = ApiEngineAttempt.query.all()
            assert steps and attempts
            for row in steps + attempts:
                assert_no_raw_snapshot(row.payload)
            state = ApiEngineHostState.query.one()
            assert (state.inflight, state.running) == (0, 0)
            run_id = record.run_id
        client = snapshot_app.test_client(use_cookies=False)
        for suffix in ("", "/result"):
            stored = client.get(f"/api/api-engine/runs/{run_id}{suffix}", headers=HEADERS)
            assert stored.status_code == 200
            assert_no_raw_snapshot(stored.json)


@pytest.mark.parametrize("managed", [False, True], ids=["legacy", "managed"])
@pytest.mark.parametrize("path", [API_PATH, CASE_PATH], ids=["api", "case"])
def test_without_opt_in_preserves_redacted_response_contract(snapshot_app, managed, path):
    snapshot_app.config["API_ENGINE_V2_ENABLED"] = managed
    response = execute(snapshot_app, path)
    assert response.status_code == 200, response.json
    assert_no_raw_snapshot(response.json)
    assert response.json["data"]["request"]["headers"]["Authorization"] == MASK


@pytest.mark.parametrize("managed", [False, True], ids=["legacy", "managed"])
@pytest.mark.parametrize("path", [API_PATH, CASE_PATH], ids=["api", "case"])
def test_missing_target_explicitly_reports_snapshot_unavailable(snapshot_app, managed, path):
    snapshot_app.config["API_ENGINE_V2_ENABLED"] = managed
    with snapshot_app.app_context():
        db.session.get(Api, 140).base_url = ""
        db.session.commit()
    response = execute(snapshot_app, path, include_request_snapshot=True)
    assert response.status_code == 200, response.json
    data = response.json["data"]
    assert data["execution_status"] == "not_executed"
    assert data["request_snapshot_available"] is False
    assert data["request_snapshot"] is None


@pytest.mark.parametrize("managed", [False, True], ids=["legacy", "managed"])
@pytest.mark.parametrize("path", [API_PATH, CASE_PATH], ids=["api", "case"])
@pytest.mark.parametrize("flag", [1, "true", None])
def test_non_boolean_snapshot_flag_is_rejected_before_execution(snapshot_app, managed, path, flag):
    snapshot_app.config["API_ENGINE_V2_ENABLED"] = managed
    response = execute(snapshot_app, path, include_request_snapshot=flag)
    assert response.status_code == 400, response.json
    assert SnapshotEngine.calls == 0
    with snapshot_app.app_context():
        assert ApiEngineRun.query.count() == 0


@pytest.mark.parametrize("path", [API_PATH, CASE_PATH], ids=["api", "case"])
def test_repeated_key_never_reexecutes_or_recovers_raw_snapshot(snapshot_app, path):
    first = execute(snapshot_app, path, include_request_snapshot=True)
    second = execute(snapshot_app, path, include_request_snapshot=True)
    assert first.status_code == second.status_code == 200
    assert first.json["data"]["request_snapshot_available"] is True
    data = second.json["data"]
    assert data["run_id"] == first.json["data"]["run_id"]
    assert data["request_snapshot_available"] is False
    assert data["request_snapshot"] is None
    assert SnapshotEngine.calls == 1
    assert_no_raw_snapshot({key: value for key, value in data.items() if not key.startswith("request_snapshot")})


def test_inline_submission_owns_run_before_any_worker_can_claim(snapshot_app, monkeypatch):
    original_submit = host.submit
    observed = []

    def inspect_submission(*args, **kwargs):
        record, created = original_submit(*args, **kwargs)
        assert created
        assert record.state == "running" and record.worker_token
        assert record.started_at and record.lease_expires_at and record.deadline_at
        assert record.version >= 2
        observed.append(record.run_id)
        assert host.claim_next(record.run_id) is None
        return record, created

    monkeypatch.setattr(host, "submit", inspect_submission)
    response = execute(snapshot_app, include_request_snapshot=True)
    assert response.status_code == 200, response.json
    assert observed == [response.json["data"]["run_id"]]
    assert response.json["data"]["request_snapshot_available"] is True
    assert SnapshotEngine.calls == 1


def test_inline_capacity_rejection_rolls_back_new_run_and_reservation(snapshot_app):
    with snapshot_app.app_context():
        busy, _ = host.submit(spec(), project_id=1, actor_key="user:1", idempotency_key="busy")
        assert host.claim_next(busy.run_id)
    rejected = execute(snapshot_app, key="no-room", include_request_snapshot=True)
    assert rejected.status_code == 429, rejected.json
    assert rejected.json["error"]["code"] == "concurrency_exceeded"
    assert SnapshotEngine.calls == 0
    with snapshot_app.app_context():
        assert ApiEngineRun.query.count() == 1
        assert ApiEngineRun.query.filter_by(state="queued").count() == 0
        state = ApiEngineHostState.query.one()
        assert (state.inflight, state.running) == (1, 1)


def test_existing_async_submission_is_not_claimed_for_snapshot(snapshot_app):
    queued = execute(snapshot_app, execution_version="2.0")
    assert queued.status_code == 202, queued.json
    assert queued.json["data"]["state"] == "queued"
    reused = execute(snapshot_app, include_request_snapshot=True)
    assert reused.status_code == 202, reused.json
    assert reused.json["data"]["run_id"] == queued.json["data"]["run_id"]
    assert reused.json["data"]["request_snapshot"] is None
    assert reused.json["data"]["request_snapshot_available"] is False
    assert SnapshotEngine.calls == 0
    with snapshot_app.app_context():
        state = ApiEngineHostState.query.one()
        assert (state.inflight, state.running) == (1, 0)


def test_lost_finish_ack_preserves_live_snapshot_on_active_response(snapshot_app, monkeypatch):
    def unacknowledged_finish(run_id, token, value, *, control, fallback):
        return ApiEngineRun(**fallback)

    monkeypatch.setattr(host, "finish", unacknowledged_finish)
    response = execute(snapshot_app, include_request_snapshot=True)
    assert response.status_code == 202, response.json
    assert response.json["data"]["state"] == "running"
    assert response.json["data"]["request_snapshot_available"] is True
    assert_raw_request(response.json["data"]["request_snapshot"])
    assert SnapshotEngine.calls == 1


@pytest.mark.parametrize("body", [False, 0, "", None, [], {}])
def test_snapshot_preserves_falsey_values_and_returns_an_independent_copy(body):
    record = RequestRecord("POST", "https://example.test", {"Authorization": TOKEN}, {},
                           body, "json", True, json.dumps(body).encode(), True)
    snapshot = record.to_snapshot()
    assert snapshot["body"] == body
    assert type(snapshot["body"]) is type(body)
    assert snapshot["body_bytes"] == json.dumps(body)
    assert snapshot["headers"]["Authorization"] == TOKEN
    snapshot["headers"]["Authorization"] = "edited"
    assert record.headers["Authorization"] == TOKEN
    json.dumps(snapshot, allow_nan=False)


def test_snapshot_binary_is_json_safe_and_unknown_custom_transport_is_preserved():
    raw = b"\x00\xff\x01" + TOKEN.encode()
    record = RequestRecord("POST", "https://example.test", {}, {}, raw, "raw", True, raw)
    snapshot = record.to_snapshot()
    encoded = {"encoding": "base64", "data": base64.b64encode(raw).decode()}
    assert snapshot["body"] == snapshot["body_bytes"] == encoded
    assert snapshot["url_includes_params"] is None
    json.dumps(snapshot, allow_nan=False)
    record.url_includes_params = False
    assert record.to_snapshot() is None
