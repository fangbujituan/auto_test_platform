"""Project execution defaults reach real adapters without sending external HTTP."""
from copy import deepcopy

import pytest

from app.models.api import Api
from app.models.base import db
from app.models.case import TestCase as ApiCase
from app.models.env_variable import Environment, PrefixUrl
from app.services import api_engine_host as host
from app.services import project_settings
from tests.api_engine.platform.test_host import HEADERS, app as host_app
from tests.api_engine.platform.test_api_request_config import saved_api, execution


@pytest.fixture
def defaults(monkeypatch):
    value = {"request_timeout": 47, "follow_redirects": True, "default_environment_id": 7}
    monkeypatch.setattr(project_settings, "get_project_settings", lambda project_id: dict(value))
    return value


def seed_environment(app):
    with app.app_context():
        db.session.add_all([
            Environment(id=7, name="Project default", project_id=1),
            Environment(id=8, name="Selected override", project_id=1),
            Environment(id=9, name="Foreign environment", project_id=2),
        ])
        db.session.flush()
        db.session.add_all([
            PrefixUrl(environment_id=7, module="默认模块", service="默认服务", url="https://example.test"),
            PrefixUrl(environment_id=8, module="默认模块", service="默认服务", url="https://example.test"),
        ])
        db.session.commit()


def test_host_inherits_only_omitted_fields_and_never_mutates_input(host_app, defaults):
    seed_environment(host_app)
    payload = {"schema_version": "2.0", "mode": "debug", "requests": [
        {"step_id": "inherited", "method": "GET", "url": "/inherited"},
        {"step_id": "explicit", "method": "GET", "url": "/explicit", "timeout": 12, "allow_redirects": False},
    ]}
    original = deepcopy(payload)
    with host_app.app_context():
        envelope = host.prepare(payload, 1)
        assert envelope["environment_id"] == 7
        inherited, explicit = envelope["payload"]["requests"]
        assert (inherited["timeout"], inherited["allow_redirects"]) == (47, True)
        assert (explicit["timeout"], explicit["allow_redirects"]) == (12, False)
        assert inherited["base_url"] == "https://example.test"
        assert host.prepare(payload, 1, None)["environment_id"] is None
        assert host.prepare(payload, 1, 8)["environment_id"] == 8
        with pytest.raises(host.HostError, match="环境不属于当前项目"):
            host.prepare(payload, 1, 9)
    assert payload == original


def test_managed_host_route_distinguishes_omission_and_null(host_app, defaults):
    seed_environment(host_app)
    payload = {"project_id": 1, "spec": {"schema_version": "2.0", "mode": "debug", "requests": [
        {"step_id": "read", "method": "GET", "url": "https://example.test"},
    ]}}
    client = host_app.test_client(use_cookies=False)
    inherited = client.post("/api/api-engine/preview", json=payload, headers=HEADERS)
    assert inherited.status_code == 200, inherited.json
    assert inherited.json["data"]["payload"]["environment_id"] == 7
    explicit_none = client.post("/api/api-engine/preview", json={**payload, "environment_id": None}, headers=HEADERS)
    assert explicit_none.status_code == 200, explicit_none.json
    assert explicit_none.json["data"]["payload"]["environment_id"] is None


@pytest.mark.parametrize("kind", ["saved", "draft", "case"])
def test_debug_adapters_apply_project_defaults_before_loader_fallbacks(execution, defaults, kind):
    seed_environment(execution.app)
    request = {"path": "/api/sprints", "base_url": ""}
    url = "/api/projects/1/apis/140/test"
    if kind == "draft":
        url = "/api/projects/1/apis/test"
    elif kind == "case":
        with execution.app.app_context():
            db.session.add(ApiCase(id=141, project_id=1, api_id=140, name="Derived", url="/api/sprints"))
            db.session.commit()
        url = "/api/projects/1/apis/140/cases/141/test"
        request = {"request": {}}
    if execution.entry == "managed-submit":
        request["execution_version"] = "2.0"
    response = execution.client.post(url, json=request, headers={**HEADERS, "Idempotency-Key": f"defaults-{kind}"})
    assert response.status_code in (200, 202), response.json
    if response.status_code == 202:
        with execution.app.app_context():
            claim = host.claim_next(response.json["data"]["run_id"])
            host.run_claimed(*claim)
    assert len(execution.transport.sent) == 1, response.json
    sent = execution.transport.sent[0]
    assert sent.url == "https://example.test/api/sprints"
    assert sent.timeout == 47
    assert sent.allow_redirects is True
    with execution.app.app_context():
        assert db.session.get(Api, 140).timeout is None


@pytest.mark.parametrize("timeout,override,expected", [(13, {}, 13), (13, {"timeout": 9}, 9), (13, {"timeout": None}, 47)])
def test_saved_timeout_and_explicit_override_win_without_changing_storage(execution, defaults, timeout, override, expected):
    seed_environment(execution.app)
    with execution.app.app_context():
        api = db.session.get(Api, 140)
        api.timeout = timeout
        db.session.commit()
    request = dict(override)
    if execution.entry == "managed-submit":
        request["execution_version"] = "2.0"
    response = execution.client.post("/api/projects/1/apis/140/test", json=request,
        headers={**HEADERS, "Idempotency-Key": "timeout-precedence"})
    assert response.status_code in (200, 202), response.json
    if response.status_code == 202:
        with execution.app.app_context():
            host.run_claimed(*host.claim_next(response.json["data"]["run_id"]))
    assert execution.transport.sent[0].timeout == expected
    with execution.app.app_context():
        assert db.session.get(Api, 140).timeout == timeout


def test_explicit_no_environment_does_not_use_project_default(execution, defaults):
    seed_environment(execution.app)
    response = execution.client.post("/api/projects/1/apis/140/test", json={"environment_id": None}, headers=HEADERS)
    assert response.status_code == 200, response.json
    assert response.json["data"]["execution_status"] == "not_executed"
    assert execution.transport.sent == []
