"""Saved-API debug configuration regressions using SQLite and fake HTTP only."""
from types import SimpleNamespace

import pytest

from app.engine.api_engine import ApiEngine
from app.models.api import Api
from app.models.api_engine_run import ApiEngineAttempt, ApiEngineRun, ApiEngineStep
from app.models.base import db
from app.models.env_variable import Environment, PrefixUrl
from app.models.result import TestResult as LegacyTestResult
from app.routes import api as api_routes
from app.services import api_engine_host as host
from tests.api_engine.platform.test_host import (
    CoreFakeTransport,
    HEADERS,
    app as host_app,
)


API_TEST_URL = "/api/projects/1/apis/140/test"
REQUEST_PATH = "/api/sprints"


@pytest.fixture
def saved_api(request, monkeypatch):
    # The shared fixture supports opt-in external databases; this module never does.
    monkeypatch.delenv("API_ENGINE_TEST_DATABASE_URI", raising=False)
    monkeypatch.delenv("API_ENGINE_ALLOW_TEMP_DATABASE", raising=False)
    app = request.getfixturevalue("host_app")
    transport = CoreFakeTransport()

    def engine_factory():
        return ApiEngine(http_client=transport, default_reporters=[])

    app.extensions["api_engine_factory"] = engine_factory
    monkeypatch.setattr(api_routes, "get_api_engine", engine_factory)
    app.extensions["test_api"].register_blueprint(api_routes.api_blp)
    with app.app_context():
        assert db.engine.dialect.name == "sqlite"
        db.session.add(Api(id=140, project_id=1, name="Sprints", method="GET",
                           path=REQUEST_PATH, base_url="", assertions=[]))
        db.session.commit()
    return SimpleNamespace(app=app, client=app.test_client(use_cookies=False),
                           transport=transport, entry=None)


@pytest.fixture(params=["legacy", "managed-sync", "managed-submit"])
def execution(saved_api, request):
    saved_api.entry = request.param
    saved_api.app.config["API_ENGINE_V2_ENABLED"] = request.param != "legacy"
    return saved_api


def post_request(execution, **overrides):
    payload = {"method": "GET", "path": REQUEST_PATH, "base_url": ""}
    if execution.entry == "managed-submit":
        payload["execution_version"] = "2.0"
    payload.update(overrides)
    return execution.client.post(API_TEST_URL, json=payload,
                                 headers={**HEADERS, "Idempotency-Key": "saved-api-debug"})


def assert_no_execution(execution):
    assert execution.transport.sent == []
    with execution.app.app_context():
        assert ApiEngineRun.query.count() == 0
        assert ApiEngineStep.query.count() == 0
        assert ApiEngineAttempt.query.count() == 0
        assert LegacyTestResult.query.count() == 0


def assert_configuration_result(response):
    assert response.status_code == 200, response.json
    assert response.json["code"] == 0
    result = response.json["data"]
    assert result["execution_status"] == "not_executed"
    assert result["success"] is False
    assert result["passed"] is False
    assert result["gate"] == "blocked"
    assert result["request"] is None
    assert result["response"] is None
    assert result.get("run_id") is None
    error = result["error"]
    assert error["type"] == "configuration_error"
    assert error["details"]["code"] == "missing_base_url"
    assert "基础 URL" in error["message"]
    assert "环境" in error["message"]


def assert_sent_request(execution, response, expected_url):
    assert response.json["code"] == 0, response.json
    if execution.entry == "managed-submit":
        assert response.status_code == 202, response.json
        assert execution.transport.sent == []
        with execution.app.app_context():
            assert ApiEngineRun.query.count() == 1
            run_id = response.json["data"]["run_id"]
            claim = host.claim_next(run_id)
            assert claim is not None
            record = host.run_claimed(*claim)
            result = record.result["steps"][0]
    else:
        assert response.status_code == 200, response.json
        result = response.json["data"]
        assert result["success"] is True
    assert result["request"]["url"] == expected_url
    assert result["response"]["status_code"] == 200
    assert len(execution.transport.sent) == 1
    assert execution.transport.sent[0].method == "GET"
    assert execution.transport.sent[0].url == expected_url


def test_relative_path_without_base_returns_unexecuted_debug_result(execution):
    response = post_request(execution)
    assert_configuration_result(response)
    assert_no_execution(execution)


def test_adding_base_url_executes_the_repaired_request(execution):
    assert_configuration_result(post_request(execution))
    assert_no_execution(execution)
    # Reuse the same idempotency key: rejected configuration must not consume it.
    response = post_request(execution, base_url="https://example.test")
    assert_sent_request(execution, response, "https://example.test/api/sprints")
    with execution.app.app_context():
        assert db.session.get(Api, 140).base_url == ""


def test_selected_environment_default_prefix_resolves_relative_path(execution):
    # These are the existing default-prefix contracts of the two platform adapters.
    module, service = (("默认模块", "默认服务") if execution.entry == "legacy" else ("", ""))
    with execution.app.app_context():
        db.session.add(Environment(id=7, name="local-test", project_id=1))
        db.session.flush()
        db.session.add(PrefixUrl(environment_id=7, module=module, service=service,
                                 url="https://example.test"))
        db.session.commit()
    response = post_request(execution, environment_id=7)
    assert_sent_request(execution, response, "https://example.test/api/sprints")


def test_api_tree_node_preserves_saved_prefix_binding(saved_api):
    from app.routes.api_folder import FolderTreeView

    with saved_api.app.app_context():
        db.session.add(Environment(id=7, name="local-test", project_id=1))
        db.session.flush()
        prefix = PrefixUrl(environment_id=7, url="https://example.test")
        db.session.add(prefix)
        db.session.flush()
        api = db.session.get(Api, 140)
        api.prefix_url_id = prefix.id
        db.session.commit()
        node = FolderTreeView._api_to_node(api)
        assert node["prefix_url_id"] == prefix.id
        assert node["path"] == REQUEST_PATH
        assert node["base_url"] == ""


@pytest.mark.parametrize("entry", ["legacy", "managed-sync", "managed-submit"])
def test_verify_keeps_missing_base_url_as_validation_error(saved_api, entry):
    saved_api.entry = entry
    saved_api.app.config["API_ENGINE_V2_ENABLED"] = entry != "legacy"
    response = post_request(saved_api, mode="verify", assertions=[
        {"type": "status_code", "config": {"expected": 200}},
    ])
    assert response.json["code"] == 1
    if entry == "legacy":
        assert response.status_code == 400, response.json
        assert response.json["details"]["code"] == "missing_base_url"
    else:
        assert response.status_code == 422, response.json
        assert response.json["error"]["code"] == "invalid_spec"
        assert response.json["error"]["details"]["errors"][0]["code"] == "missing_base_url"
    assert_no_execution(saved_api)


@pytest.mark.parametrize("overrides", [
    pytest.param({"base_url": "ftp://example.test"}, id="base-scheme"),
    pytest.param({"path": "ftp://example.test/api/sprints"}, id="path-scheme"),
    pytest.param({"base_url": "https://test-user:test-password@example.test"}, id="base-credentials"),
    pytest.param({"path": "https://test-user:test-password@example.test/api/sprints"}, id="path-credentials"),
])
def test_invalid_target_is_rejected_without_disguising_it_as_missing_base(execution, overrides):
    response = post_request(execution, **overrides)
    assert 400 <= response.status_code < 500, response.json
    assert response.json["code"] == 1
    assert response.json.get("data", {}).get("execution_status") != "not_executed"
    assert_no_execution(execution)


def test_python_scripts_and_assertions_share_all_debug_paths(execution):
    with execution.app.app_context():
        api = db.session.get(Api, 140)
        api.base_url = 'https://example.test'
        db.session.commit()
    response = post_request(execution, base_url='https://example.test',
        pre_script={'code': 'ctx.request.headers["X-Prepared"] = "yes"\nctx.log("ready")'},
        post_script={'code': 'ctx.assert_equal(ctx.response.json()["value"], False, "typed false")'},
        assertions=[{'type': 'status_code', 'name': 'HTTP', 'config': {'expected': 200}}])
    assert response.status_code in (200, 202), response.json
    if execution.entry == 'managed-submit':
        with execution.app.app_context():
            claim = host.claim_next(response.json['data']['run_id'])
            record = host.run_claimed(*claim)
            result = record.result['steps'][0]
    else:
        result = response.json['data']
    assert result['passed'] is True
    assert len(result['scripts']) == 2
    assert [a['name'] for a in result['assertions']] == ['typed false', 'HTTP']
    assert execution.transport.sent[0].headers['X-Prepared'] == 'yes'
