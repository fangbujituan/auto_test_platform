"""Project variable sources agree across adapters using disposable local SQLite."""
from copy import deepcopy

from flask import Flask
import pytest

from app.engine.api_engine.variables.prefix_url import load_project_variables
from app.models.base import db
from app.models.env_variable import Environment, EnvironmentVariable, GlobalVariable
from app.models.project import Project
from app.services import api_engine_host as host
from app.services.variable_replacer import replace_in_request


@pytest.fixture
def app(tmp_path):
    # Deliberately do not read API_ENGINE_TEST_DATABASE_URI or application config:
    # these read-only adapter tests must never connect to an external database.
    application = Flask("variable-source-test")
    application.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'variables.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        API_ENGINE_PROJECT_POLICIES={
            "1": {"allowed_origins": ["https://example.test"]},
            "2": {"allowed_origins": ["https://example.test"]},
        },
    )
    db.init_app(application)
    with application.app_context():
        db.create_all()
        db.session.add_all([Project(id=1, name="First"), Project(id=2, name="Second")])
        db.session.flush()
        db.session.add_all([
            Environment(id=10, project_id=1, name="Selected"),
            Environment(id=11, project_id=1, name="Other"),
            Environment(id=20, project_id=2, name="Other project"),
        ])
        db.session.flush()
        db.session.add_all([
            GlobalVariable(project_id=1, name="global_only", value="global"),
            GlobalVariable(project_id=1, name="selected_override", value="global-selected"),
            GlobalVariable(project_id=1, name="legacy_override", value="global-legacy"),
            GlobalVariable(project_id=1, name="api-host", value="example.test"),
            GlobalVariable(project_id=1, name="service.name", value="orders"),
            GlobalVariable(project_id=1, name="订单号", value="00123"),
            GlobalVariable(project_id=1, name="json_text", value='{"count":1}'),
            GlobalVariable(project_id=1, name="boolean_text", value="false"),
            GlobalVariable(project_id=2, name="global_only", value="other-global"),
            GlobalVariable(project_id=2, name="foreign_global", value="foreign"),
            EnvironmentVariable(project_id=1, environment_id=10, name="selected_override", value="selected"),
            EnvironmentVariable(project_id=1, environment_id=10, name="selected_only", value="selected-only"),
            EnvironmentVariable(project_id=1, environment_id=11, name="other_only", value="other-only"),
            EnvironmentVariable(project_id=1, environment_id=None, name="legacy_override", value="legacy"),
            EnvironmentVariable(project_id=1, environment_id=None, name="legacy_only", value="legacy-only"),
            EnvironmentVariable(project_id=2, environment_id=20, name="selected_only", value="foreign-selected"),
            EnvironmentVariable(project_id=2, environment_id=None, name="legacy_only", value="foreign-legacy"),
        ])
        db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


FIRST_GLOBALS = {
    "global_only": "global",
    "selected_override": "global-selected",
    "legacy_override": "global-legacy",
    "api-host": "example.test",
    "service.name": "orders",
    "订单号": "00123",
    "json_text": '{"count":1}',
    "boolean_text": "false",
}
SECOND_GLOBALS = {"global_only": "other-global", "foreign_global": "foreign"}
ALL_NAMES = sorted(set(FIRST_GLOBALS) | set(SECOND_GLOBALS) | {
    "selected_only", "other_only", "legacy_only", "missing",
})


@pytest.mark.parametrize(("project_id", "environment_id", "expected"), [
    (1, 10, {**FIRST_GLOBALS, "selected_override": "selected", "selected_only": "selected-only"}),
    (1, 11, {**FIRST_GLOBALS, "other_only": "other-only"}),
    (1, None, {**FIRST_GLOBALS, "legacy_override": "legacy", "legacy_only": "legacy-only"}),
    (2, 20, {**SECOND_GLOBALS, "selected_only": "foreign-selected"}),
    (2, None, {**SECOND_GLOBALS, "legacy_only": "foreign-legacy"}),
])
def test_host_legacy_loader_and_replacer_share_isolated_string_variables(app, project_id, environment_id, expected):
    placeholders = {name: "{{ " + name + " }}" for name in ALL_NAMES}
    request = {
        "step_id": "read",
        "method": "GET",
        "url": "https://example.test",
        "headers": deepcopy(placeholders),
        "params": deepcopy(placeholders),
        "body": {"nested": [deepcopy(placeholders)]},
    }
    payload = {"schema_version": "2.0", "mode": "debug", "requests": [request]}
    original = deepcopy(payload)
    with app.app_context():
        prepared = host.prepare(payload, project_id=project_id, environment_id=environment_id)
        loaded = load_project_variables(project_id=project_id, environment_id=environment_id)
        assert prepared["project_variables"] == loaded == expected
        assert all(type(value) is str for value in loaded.values())
        replaced = replace_in_request(
            project_id=project_id,
            environment_id=environment_id,
            base_url="https://{{ api-host }}",
            path="/{{ service.name }}/{{ 订单号 }}",
            headers=request["headers"],
            params=request["params"],
            body=request["body"],
            body_type="json",
        )
    expected_values = {name: expected.get(name, token) for name, token in placeholders.items()}
    assert replaced == (
        "https://" + expected.get("api-host", "{{ api-host }}"),
        "/" + expected.get("service.name", "{{ service.name }}") + "/" + expected.get("订单号", "{{ 订单号 }}"),
        expected_values,
        expected_values,
        {"nested": [expected_values]},
    )
    assert payload == original


def test_host_rejects_environment_owned_by_another_project(app):
    with app.app_context(), pytest.raises(host.HostError) as exc:
        host.prepare({"requests": []}, project_id=1, environment_id=20)
    assert exc.value.code == "forbidden_environment"
