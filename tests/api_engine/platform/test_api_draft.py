"""Unsaved API debugging uses disposable SQLite and fake HTTP, never business IO."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.http.client import HttpClient
from app.engine.api_engine.security import MASK
from app.models.api import Api
from app.models.api_engine_run import ApiEngineAttempt, ApiEngineRun, ApiEngineStep
from app.models.base import db
from app.models.case import TestCase as Case
from app.models.env_variable import Environment, EnvironmentVariable, GlobalParam, GlobalVariable, PrefixUrl
from app.models.role import Permission, Role
from app.routes import api as api_routes
from app.services import api_engine_host as host
from app.services.auth import init_auth
from app.services.auth.session import activate_policy
from app.services.request_factory import RequestFactory
from tests.api_engine.platform.test_host import HEADERS, app as host_app


DRAFT_PATH = "/api/projects/1/apis/test"
TOKEN = "draft-test-token-only"


class DraftSession(requests.Session):
    __attrs__ = [*requests.Session.__attrs__, "evidence_path"]
    capture_path = None

    def __init__(self):
        super().__init__()
        # HttpClient executes in a spawned process; keep its evidence in this test's
        # temporary directory instead of relying on an in-process counter.
        self.evidence_path = type(self).capture_path

    def send(self, prepared, **kwargs):
        body = prepared.body.decode() if isinstance(prepared.body, bytes) else prepared.body
        with open(self.evidence_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"method": prepared.method, "url": prepared.url,
                                     "headers": dict(prepared.headers), "body": body}) + "\n")
        response = requests.Response()
        response.status_code, response.reason = 200, "Fake response"
        response.headers = {"Content-Type": "application/json", "X-Draft": "yes"}
        response.url, response.request = prepared.url, prepared
        response._content = b"false"
        response._content_consumed, response.encoding = True, "utf-8"
        return response


class DraftEngine(ApiEngine):
    def __init__(self):
        super().__init__(http_client=HttpClient(factory=RequestFactory(session_factory=DraftSession)),
                         default_reporters=[])


def sent_requests():
    path = Path(DraftSession.capture_path)
    return [SimpleNamespace(**json.loads(line)) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def draft_app(request, monkeypatch, tmp_path):
    # The shared fixture has an opt-in external database; this suite never uses it.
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
    app.extensions["api_engine_factory"] = DraftEngine
    monkeypatch.setattr(api_routes, "get_api_engine", DraftEngine)
    init_auth(app)
    DraftSession.capture_path = str(tmp_path / "sent-requests.jsonl")
    with app.app_context():
        assert db.engine.dialect.name == "sqlite"
        activate_policy()
        assert Api.query.count() == Case.query.count() == 0
    return app


@pytest.fixture(params=["legacy", "managed-sync", "managed-submit"])
def execution(draft_app, request):
    draft_app.config["API_ENGINE_V2_ENABLED"] = request.param != "legacy"
    return SimpleNamespace(app=draft_app, entry=request.param,
                           client=draft_app.test_client(use_cookies=False))


def execute(execution, *, key="draft-debug", route=DRAFT_PATH, auth_headers=None, **overrides):
    payload = {"method": "POST", "path": "/draft", "base_url": "https://example.test",
               "body": {"draft": True}, "body_type": "json"}
    if execution.entry == "managed-submit":
        payload["execution_version"] = "2.0"
    payload.update(overrides)
    return execution.client.post(route, json=payload,
        headers={**(HEADERS if auth_headers is None else auth_headers), "Idempotency-Key": key})


def assert_unsaved(app):
    with app.app_context():
        assert Api.query.count() == 0
        assert Case.query.count() == 0


def assert_no_execution(app):
    assert sent_requests() == []
    assert_unsaved(app)
    with app.app_context():
        assert ApiEngineRun.query.count() == ApiEngineStep.query.count() == ApiEngineAttempt.query.count() == 0


def completed_result(execution, response):
    assert response.json["code"] == 0, response.json
    if execution.entry == "managed-submit":
        assert response.status_code == 202, response.json
        assert sent_requests() == []
        with execution.app.app_context():
            run = ApiEngineRun.query.one()
            assert run.source["type"] == "api_draft"
            assert run.run_id == response.json["data"]["run_id"]
            claimed = host.claim_next(run.run_id)
            assert claimed is not None
            finished = host.run_claimed(*claimed)
            assert finished.state == "finished"
            return finished.result["steps"][0]
    assert response.status_code == 200, response.json
    assert response.json["data"]["success"] is True, response.json
    return response.json["data"]


@pytest.mark.parametrize("body", [False, 0, "", None])
def test_sends_falsy_json_without_name_or_persisting_resources(execution, body):
    response = execute(execution, body=body)
    result = completed_result(execution, response)
    assert len(sent_requests()) == 1
    sent = sent_requests()[0]
    assert sent.method == "POST"
    assert sent.url == "https://example.test/draft"
    body_bytes = sent.body.decode() if isinstance(sent.body, bytes) else sent.body
    assert body_bytes == json.dumps(body)
    assert result["response"]["status_code"] == 200
    assert result["response"]["body"] is False
    assert_unsaved(execution.app)


def test_existing_apis_and_cases_are_unchanged_by_draft_debug(execution):
    with execution.app.app_context():
        db.session.add_all([
            Api(id=140, project_id=1, name="Saved API", method="GET", path="/saved", body={"keep": 1}),
            Case(id=141, project_id=1, name="Saved case", method="GET", url="https://example.test/saved", body={"keep": 2}),
        ])
        db.session.commit()
        original = (db.session.get(Api, 140).to_dict(), db.session.get(Case, 141).to_dict())
    completed_result(execution, execute(execution, name="Transient request"))
    with execution.app.app_context():
        assert Api.query.count() == Case.query.count() == 1
        assert (db.session.get(Api, 140).to_dict(), db.session.get(Case, 141).to_dict()) == original


@pytest.mark.parametrize("managed", [False, True], ids=["legacy", "managed"])
def test_snapshot_contains_actual_environment_request_but_history_is_redacted(draft_app, managed):
    draft_app.config["API_ENGINE_V2_ENABLED"] = managed
    execution = SimpleNamespace(app=draft_app, entry="managed-submit" if managed else "legacy",
                                client=draft_app.test_client(use_cookies=False))
    with draft_app.app_context():
        db.session.add(Environment(id=7, name="Draft environment", project_id=1))
        db.session.flush()
        db.session.add_all([
            PrefixUrl(id=7, environment_id=7, url="https://example.test"),
            GlobalVariable(project_id=1, name="token", value="global-token-not-selected"),
            EnvironmentVariable(project_id=1, environment_id=7, name="token", value=TOKEN),
            GlobalParam(project_id=1, name="X-Global", value="shared"),
        ])
        db.session.commit()
    response = execute(execution, base_url="", path="/draft?existing=1", environment_id=7,
                       prefix_url_id=7, headers={"Authorization": "Bearer {{token}}"},
                       params={"q": "中 +"}, body=False, include_request_snapshot=True)
    assert response.status_code == 200, response.json
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json["data"]
    assert data["request_snapshot_available"] is True
    snapshot = data["request_snapshot"]
    assert snapshot["url"] == "https://example.test/draft?existing=1&q=%E4%B8%AD+%2B"
    assert snapshot["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert snapshot["headers"]["X-Global"] == "shared"
    assert snapshot["body"] is False
    assert snapshot["body_bytes"] == "false"
    assert snapshot["url_includes_params"] is True
    assert data["request"]["headers"]["Authorization"] == MASK
    assert data["response"]["body"] is False
    assert len(sent_requests()) == 1
    assert_unsaved(draft_app)
    if managed:
        with draft_app.app_context():
            run = ApiEngineRun.query.one()
            assert run.source == {"type": "api_draft"}
            stored = [run.to_dict(include_result=True)]
            stored.extend(row.payload for row in ApiEngineStep.query.all())
            stored.extend(row.payload for row in ApiEngineAttempt.query.all())
            serialized = json.dumps(stored)
            assert TOKEN not in serialized
            assert "request_snapshot" not in serialized


def test_missing_base_url_returns_configuration_result_without_sending(execution):
    response = execute(execution, base_url="", include_request_snapshot=True)
    assert response.status_code == 200, response.json
    result = response.json["data"]
    assert result["execution_status"] == "not_executed"
    assert result["success"] is result["passed"] is False
    assert result["gate"] == "blocked"
    assert result["request"] is result["response"] is None
    assert result["request_snapshot_available"] is False
    assert result["request_snapshot"] is None
    assert result["error"]["details"]["code"] == "missing_base_url"
    assert_no_execution(execution.app)


@pytest.mark.parametrize("flag", ["true", 1, None])
def test_invalid_snapshot_flag_never_sends(execution, flag):
    response = execute(execution, include_request_snapshot=flag)
    assert response.status_code == 400, response.json
    assert_no_execution(execution.app)


@pytest.mark.parametrize("scenario", ["anonymous", "foreign-project", "read-only"])
def test_requires_session_and_execute_permission_in_the_target_project(execution, scenario):
    kwargs = {}
    expected = 403
    if scenario == "anonymous":
        kwargs["auth_headers"] = {}
        expected = 401
    elif scenario == "foreign-project":
        kwargs["route"] = "/api/projects/2/apis/test"
    else:
        with execution.app.app_context():
            role = db.session.get(Role, 1)
            role.name = "reader"
            role.permissions = [Permission.query.filter_by(name="project:read").one()]
            db.session.commit()
    response = execute(execution, **kwargs)
    assert response.status_code == expected, response.json
    assert_no_execution(execution.app)


@pytest.mark.parametrize("values", [
    {"environment_id": 8},
    {"prefix_url_id": 8},
    {"environment_id": 7, "prefix_url_id": 9},
])
def test_environment_and_prefix_must_belong_to_the_project_and_selected_environment(execution, values):
    with execution.app.app_context():
        db.session.add_all([
            Environment(id=7, name="Selected", project_id=1),
            Environment(id=8, name="Foreign", project_id=2),
            Environment(id=9, name="Other environment", project_id=1),
        ])
        db.session.flush()
        db.session.add_all([
            PrefixUrl(id=8, environment_id=8, url="https://example.test"),
            PrefixUrl(id=9, environment_id=9, url="https://example.test"),
        ])
        db.session.commit()
    response = execute(execution, **values)
    assert response.status_code == 403, response.json
    assert_no_execution(execution.app)


def test_managed_draft_uses_its_target_only_when_no_origin_policy_is_configured(draft_app):
    draft_app.config["API_ENGINE_PROJECT_POLICIES"] = {"1": {"allowed_methods": ["POST"]}}
    execution = SimpleNamespace(app=draft_app, entry="managed-sync",
                                client=draft_app.test_client(use_cookies=False))
    response = execute(execution, base_url="https://new-draft.test", include_request_snapshot=True)
    assert response.status_code == 200, response.json
    assert response.json["data"]["request_snapshot"]["url"] == "https://new-draft.test/draft"
    assert len(sent_requests()) == 1
    assert_unsaved(draft_app)


@pytest.mark.parametrize("overrides", [{"base_url": "https://outside-policy.test"}, {"method": "DELETE"}])
def test_managed_draft_preserves_explicit_project_target_and_method_policy(draft_app, overrides):
    execution = SimpleNamespace(app=draft_app, entry="managed-sync",
                                client=draft_app.test_client(use_cookies=False))
    response = execute(execution, source={"type": "api_draft"},
                       policy={"allowed_origins": ["https://outside-policy.test"], "allowed_methods": ["DELETE"]},
                       **overrides)
    assert response.status_code == 422, response.json
    assert response.json["error"]["code"] == "invalid_spec"
    assert_no_execution(draft_app)


def test_generic_inline_cannot_gain_draft_target_access_by_forging_payload_source(draft_app):
    draft_app.config["API_ENGINE_PROJECT_POLICIES"] = {"1": {"allowed_methods": ["POST"]}}
    response = draft_app.test_client(use_cookies=False).post("/api/api-engine/submit", json={
        "project_id": 1,
        "spec": {"schema_version": "2.0", "mode": "debug", "source": {"type": "api_draft"},
                 "requests": [{"method": "POST", "url": "https://draft-only.test/draft"}]},
    }, headers={**HEADERS, "Idempotency-Key": "forged-draft-source"})
    assert response.status_code == 422, response.json
    assert response.json["error"]["code"] == "invalid_spec"
    assert_no_execution(draft_app)


def test_draft_ignores_forged_resource_ids_and_records_only_server_owned_source(draft_app):
    execution = SimpleNamespace(app=draft_app, entry="managed-sync",
                                client=draft_app.test_client(use_cookies=False))
    response = execute(execution, api_id=989, case_id=990, source={"type": "test_cases", "id": 990})
    completed_result(execution, response)
    with draft_app.app_context():
        run = ApiEngineRun.query.one()
        assert run.source == {"type": "api_draft"}
        step = run.result["steps"][0]
        assert step.get("api_id") is None and step.get("case_id") is None
    assert_unsaved(draft_app)


def test_managed_repeated_key_does_not_send_twice_or_recover_raw_snapshot(draft_app):
    execution = SimpleNamespace(app=draft_app, entry="managed-sync",
                                client=draft_app.test_client(use_cookies=False))
    first = execute(execution, include_request_snapshot=True)
    repeated = execute(execution, include_request_snapshot=True)
    assert first.status_code == repeated.status_code == 200
    assert first.json["data"]["request_snapshot_available"] is True
    assert repeated.json["data"]["request_snapshot_available"] is False
    assert repeated.json["data"]["request_snapshot"] is None
    assert first.json["data"]["run_id"] == repeated.json["data"]["run_id"]
    assert len(sent_requests()) == 1
    assert_unsaved(draft_app)
