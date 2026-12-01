"""API-derived cases persist edits independently and keep their source inheritance."""
from datetime import datetime
from types import SimpleNamespace
from copy import deepcopy

import pytest
from flask import Flask, jsonify
from flask_smorest import Api as OpenApi
from sqlalchemy import event

from app.models.base import db
from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.case import TestCase as Case
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Role, Permission
from app.models.user import User
from app.models.result import TestResult as Result
from app.models.api_engine_run import ApiEngineStep, ApiEngineRun, ApiEngineAttempt
from app.routes.api import api_blp
from app.routes.api_folder import folder_blp
from app.routes.case import case_blp
from app.services.auth import init_auth
from app.services.auth.session import activate_policy, create_session, SESSION_COOKIE
from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
from app.engine.api_engine.results import StepResult, RequestRecord, ResponseRecord
from app.services import api_engine_host as host


@pytest.fixture
def app(tmp_path):
    app = Flask('api-case-test')
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'cases.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE='API Cases', API_VERSION='v1',
                      OPENAPI_VERSION='3.0.3', AUTH_MODE='local', AUTH_COOKIE_SECURE=False, AUTH_SESSION_EPOCH=1)
    db.init_app(app)
    api = OpenApi(app)
    for blueprint in (api_blp, folder_blp, case_blp):
        api.register_blueprint(blueprint)
    init_auth(app)
    with app.app_context():
        @event.listens_for(db.engine, 'connect')
        def foreign_keys(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
        db.create_all()
        permissions = [Permission(name=f'{resource}:{action}', resource=resource, action=action)
                       for resource in ('project', 'case') for action in ('read', 'create', 'update', 'delete')]
        db.session.add_all([Role(id=1, name='owner', permissions=permissions),
                           Role(id=2, name='viewer', permissions=[p for p in permissions if p.action == 'read']),
                           User(id=1, username='owner', password_hash='unused'),
                           User(id=2, username='viewer', password_hash='unused'),
                           Project(id=1, name='Visible'), Project(id=2, name='Private')])
        db.session.flush()
        db.session.add_all([ProjectMember(project_id=1, user_id=1, role_id=1),
                           ProjectMember(project_id=1, user_id=2, role_id=2),
                           ApiFolder(id=1, project_id=1, name='Folder')])
        db.session.flush()
        db.session.add_all([Api(id=1, project_id=1, folder_id=1, name='Create', method='POST',
                               path='/orders', base_url='https://example.test', headers={'X-Version': '1'},
                               params={}, body={'quantity': 1}, body_type='json', timeout=42,
                               assertions=[{'type': 'status_code', 'config': {'expected': 201}}]),
                           Api(id=2, project_id=2, name='Private', path='/private'),
                           Api(id=3, project_id=1, name='Other', path='/other')])
        db.session.commit()
        activate_policy()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def client_for(app, user_id=1):
    client = app.test_client()
    with app.test_request_context():
        response = jsonify(code=0)
        session = create_session(db.session.get(User, user_id), response)
        csrf = session.csrf_token
        from http.cookies import SimpleCookie
        cookies = SimpleCookie()
        for header in response.headers.getlist('Set-Cookie'):
            cookies.load(header)
        client.set_cookie(SESSION_COOKIE, cookies[SESSION_COOKIE].value)
    return client, {'X-CSRF-Token': csrf, 'Origin': 'http://localhost'}


BASE = '/api/projects/1/apis/1/cases'


class CaseTransport:
    """Spawn-safe fake business IO, exercising real loaders and reporters."""
    def __init__(self):
        self.sent = []

    def send(self, spec):
        self.sent.append(deepcopy(spec))
        return (RequestRecord(spec.method, spec.url, spec.headers, spec.params, spec.body, spec.body_type),
                ResponseRecord(200, 'OK', {}, 0, '0', 1, 'utf-8', 1), None, None)

    def close(self):
        pass


def create(client, headers, **changes):
    data = {'name': ' Quantity 2 ', 'request': {'body': {'quantity': 2}}, 'save_response': False, **changes}
    response = client.post(BASE, json=data, headers=headers)
    assert response.status_code == 201, response.json
    return response.json['data']


def test_create_inherits_and_overrides_without_changing_api(app):
    client, headers = client_for(app)
    value = create(client, headers, request={'body': {'quantity': 2}, 'method': 'POST',
                                           'assertions': [{'type': 'status_code', 'config': {'expected': 204}}]})
    assert value['name'] == 'Quantity 2'
    assert value['request_overrides'] == {'body': {'quantity': 2}, 'assertions': [{'type': 'status_code', 'config': {'expected': 204}}], 'pre_script': {}, 'post_script': {}}
    assert value['request']['headers'] == {'X-Version': '1'}
    with app.app_context():
        api = db.session.get(Api, 1)
        assert api.body == {'quantity': 1}
        api.headers = {'X-Version': '2'}
        api.body = {'quantity': 10}
        api.assertions = [{'type': 'status_code', 'config': {'expected': 202}}]
        db.session.commit()
        spec = TestCaseLoader().load_request(case_id=value['id'])
        assert spec.body == {'quantity': 2}
        assert spec.headers == {'X-Version': '2'}
        assert spec.timeout == 42
        assert spec.case_id == value['id'] and spec.api_id is None
        assert [rule.config for rule in spec.assertions] == [{'expected': 204}]
        assert db.session.get(Case, value['id']).expected_response is None
        payload = host.payload_for_cases([db.session.get(Case, value['id'])])
        assert payload['requests'][0]['timeout'] == 42
    detail = client.get(f"{BASE}/{value['id']}").json['data']
    assert detail['request']['headers'] == {'X-Version': '2'}
    assert detail['request']['body'] == {'quantity': 2}
    legacy_detail = client.get(f"/api/cases/{value['id']}").json['data']
    assert legacy_detail['headers'] == {'X-Version': '2'}


@pytest.mark.parametrize('name', [None, '', '   ', 42, 'x' * 201])
def test_name_is_required(app, name):
    client, headers = client_for(app)
    response = client.post(BASE, json={'name': name}, headers=headers)
    assert response.status_code == 400
    with app.app_context():
        assert Case.query.count() == 0


@pytest.mark.parametrize('body', [False, 0, None, '', [], {}])
def test_save_response_preserves_falsy_values_without_assertions(app, body):
    client, headers = client_for(app)
    snapshot = {'status_code': 201, 'headers': {'X-Test': 'true'}, 'body': body}
    value = create(client, headers, save_response=True, response=snapshot)
    assert value['response_snapshot'] == snapshot
    unchanged = client.put(f"{BASE}/{value['id']}", json={'name': 'Renamed'}, headers=headers)
    assert unchanged.status_code == 200
    assert unchanged.json['data']['response_snapshot'] == snapshot
    with app.app_context():
        spec = TestCaseLoader().load_request(case_id=value['id'])
        assert [rule.type for rule in spec.assertions] == ['status_code']
    cleared = client.put(f"{BASE}/{value['id']}", json={'save_response': False}, headers=headers)
    assert cleared.json['data']['response_snapshot'] is None


def response_storage_counts(app):
    with app.app_context():
        return {model.__tablename__: model.query.count()
                for model in (Api, Case, Result, ApiEngineRun, ApiEngineStep, ApiEngineAttempt)}


@pytest.mark.parametrize('body', [False, 0, None, '', [], {}])
def test_repeated_api_response_saves_replace_same_row_without_creating_history(app, body):
    client, headers = client_for(app)
    case_snapshot = {'status_code': 201, 'headers': {}, 'body': {'case': 'unchanged'}}
    case = create(client, headers, save_response=True, response=case_snapshot)
    path = '/api/projects/1/apis/1'
    original = client.get(path).json['data']
    counts = response_storage_counts(app)

    for latest in ({'old': 'response'}, body, body):
        response = client.put(path, json={'response_example': latest}, headers=headers)
        assert response.status_code == 200, response.json
        assert response.json['data']['id'] == original['id']
        assert response.json['data']['created_at'] == original['created_at']
        assert response.json['data']['response_example'] == latest
        persisted = client.get(path).json['data']['response_example']
        assert persisted == latest
        assert type(persisted) is type(latest)
        assert response_storage_counts(app) == counts

    # Saving the API response must not replace a child case's independent example.
    assert client.get(f"{BASE}/{case['id']}").json['data']['response_snapshot'] == case_snapshot


@pytest.mark.parametrize('body', [False, 0, None, '', [], {}])
def test_repeated_case_response_saves_replace_same_row_without_creating_history(app, body):
    client, headers = client_for(app)
    api_path = '/api/projects/1/apis/1'
    client.put(api_path, json={'response_example': {'api': 'unchanged'}}, headers=headers)
    case = create(client, headers)
    path = f"{BASE}/{case['id']}"
    counts = response_storage_counts(app)
    latest = {'status_code': 202, 'headers': {'X-Trace': 'latest'}, 'body': body,
              'body_raw': 'latest raw response', 'elapsed_ms': 27, 'size': 19}

    for snapshot in ({'status_code': 200, 'headers': {}, 'body': {'old': 'response'}}, latest, latest):
        response = client.put(path, json={'save_response': True, 'response': snapshot}, headers=headers)
        assert response.status_code == 200, response.json
        assert response.json['data']['id'] == case['id']
        assert response.json['data']['created_at'] == case['created_at']
        assert response.json['data']['response_snapshot'] == snapshot
        persisted = client.get(path).json['data']['response_snapshot']
        assert persisted == snapshot
        assert type(persisted['body']) is type(snapshot['body'])
        assert response_storage_counts(app) == counts

    assert client.get(api_path).json['data']['response_example'] == {'api': 'unchanged'}
    assert client.get(path).json['data']['request_overrides'] == case['request_overrides']


@pytest.mark.parametrize('data', [{'save_response': True}, {'save_response': True, 'response': None},
                                  {'save_response': False, 'response': {'body': {'example': True}}}])
def test_absent_or_unselected_response_remains_empty(app, data):
    client, headers = client_for(app)
    value = create(client, headers, **data)
    assert value['response_snapshot'] is None


def test_update_changes_only_case_and_can_resume_inheritance(app):
    client, headers = client_for(app)
    value = create(client, headers)
    updated = client.put(f"{BASE}/{value['id']}", json={
        'name': 'Case edited', 'description': 'local description', 'status': 0,
        'request': {'body': {'quantity': 1}, 'headers': {'Only': 'local'}}}, headers=headers)
    assert updated.status_code == 200
    assert updated.json['data']['request_overrides'] == {**{k: v for k, v in value['request_overrides'].items() if k != 'body'}, 'headers': {'Only': 'local'}}
    assert updated.json['data']['status'] == 0
    with app.app_context():
        api = db.session.get(Api, 1)
        assert api.name == 'Create' and api.headers == {'X-Version': '1'}
        api.body = {'quantity': 3}
        db.session.commit()
    assert client.get(f"{BASE}/{value['id']}").json['data']['request']['body'] == {'quantity': 3}
    bypass = client.put(f"/api/cases/{value['id']}", json={'body': {'quantity': 99}}, headers=headers)
    assert bypass.status_code == 409


def test_tree_contains_typed_children_and_same_numeric_ids(app):
    client, headers = client_for(app)
    value = create(client, headers)
    tree = client.get('/api/projects/1/folders/tree').json['data']
    folder = next(node for node in tree if node['id'] == 'folder_1')
    api = folder['children'][0]
    child = api['children'][0]
    assert api['id'] == 'api_1' and child['id'] == f"api_case_{value['id']}"
    assert child['raw_id'] == value['id'] and child['api_id'] == 1
    assert child['type'] == 'api_case' and child['request']['body'] == {'quantity': 2}
    assert client.get('/api/projects/1/apis').json['data'][0]['id'] != child['id']


def test_permissions_and_parent_ownership(app):
    client, headers = client_for(app)
    value = create(client, headers)
    assert client.post('/api/projects/1/apis/2/cases', json={'name': 'Cross'}, headers=headers).status_code == 404
    assert client.post('/api/projects/2/apis/2/cases', json={'name': 'Cross'}, headers=headers).status_code == 403
    assert client.get(f"/api/projects/1/apis/3/cases/{value['id']}").status_code == 404
    viewer, viewer_headers = client_for(app, 2)
    assert viewer.get(f"{BASE}/{value['id']}").status_code == 200
    assert viewer.post(BASE, json={'name': 'Denied'}, headers=viewer_headers).status_code == 403
    assert viewer.put(f"{BASE}/{value['id']}", json={'name': 'Denied'}, headers=viewer_headers).status_code == 403
    assert viewer.post(f"{BASE}/{value['id']}/test", json={}, headers=viewer_headers).status_code == 403
    assert app.test_client().get(BASE).status_code == 401


def test_delete_case_and_protect_source(app):
    client, headers = client_for(app)
    value = create(client, headers)
    assert client.delete('/api/projects/1/apis/1', headers=headers).status_code == 409
    with app.app_context():
        db.session.add(Result(case_id=value['id'], status='passed'))
        db.session.commit()
    assert client.delete(f"{BASE}/{value['id']}", headers=headers).status_code == 200
    assert client.get(f"{BASE}/{value['id']}").status_code == 404
    assert client.delete('/api/projects/1/apis/1', headers=headers).status_code == 200


def test_managed_execution_keeps_case_identity_and_temporary_edits(app, monkeypatch):
    client, headers = client_for(app)
    value = create(client, headers)
    captured = {}
    def submit(payload, **kwargs):
        captured.update(payload=payload, kwargs=kwargs)
        return SimpleNamespace(state='queued', to_dict=lambda **_: {'run_id': 'case-run', 'state': 'queued'}), True
    monkeypatch.setattr(host, 'submit', submit)
    app.config['API_ENGINE_V2_ENABLED'] = True
    response = client.post(f"{BASE}/{value['id']}/test", json={
        'execution_version': '2.0', 'request': {'body': {'quantity': 7}, 'assertions': []}},
        headers={**headers, 'Idempotency-Key': 'case-request-1'})
    assert response.status_code == 202 and response.json['data']['run_id'] == 'case-run'
    step = captured['payload']['requests'][0]
    assert step['case_id'] == value['id'] and step['api_id'] is None
    assert step['body'] == {'quantity': 7}
    assert step['assertions'] == []
    assert client.get(f"{BASE}/{value['id']}").json['data']['request']['assertions'][0]['config'] == {'expected': 201}
    assert captured['kwargs']['source'] == {'type': 'test_cases', 'id': value['id']}
    assert captured['kwargs']['idempotency_key'] == 'case-request-1'
    assert client.get(f"{BASE}/{value['id']}").json['data']['request']['body'] == {'quantity': 2}


def test_legacy_execution_uses_effective_case_request(app, monkeypatch):
    client, headers = client_for(app)
    value = create(client, headers)
    captured = {}
    def run(*, case, overrides, environment_id):
        spec = TestCaseLoader().load_request(case=case, overrides=overrides)
        captured['spec'] = spec
        now = datetime.now()
        step = StepResult(name=spec.name, api_id=spec.api_id, case_id=spec.case_id, step_index=0,
            passed=True, request=RequestRecord(method=spec.method, url=spec.url, headers=spec.headers,
                params=spec.params, body=spec.body, body_type=spec.body_type),
            response=ResponseRecord(status_code=201, status_text='Created', headers={}, body=False,
                body_raw='false', size=5, elapsed_ms=10, encoding='utf-8'), assertions=[], extracts=[], duration=0.01,
            started_at=now, finished_at=now)
        return step
    monkeypatch.setattr('app.routes.api.get_api_engine', lambda: SimpleNamespace(run_case_request=run))
    response = client.post(f"{BASE}/{value['id']}/test", json={'request': {'params': {'page': 2}}}, headers=headers)
    assert response.status_code == 200, response.json
    assert response.json['data']['response']['body'] is False
    assert captured['spec'].case_id == value['id']
    assert captured['spec'].body == {'quantity': 2}
    assert captured['spec'].params == {'page': 2}


def test_independent_legacy_case_is_unchanged(app):
    client, headers = client_for(app)
    response = client.post('/api/cases', json={'name': 'Standalone', 'project_id': 1,
        'url': 'https://example.test/independent', 'expected_status': 202}, headers=headers)
    assert response.status_code == 200
    value = response.json['data']
    assert 'api_id' not in value
    with app.app_context():
        spec = TestCaseLoader().load_request(case_id=value['id'])
        assert spec.url == 'https://example.test/independent'
        assert spec.assertions[0].config == {'expected': 202}


def test_saving_tree_request_keeps_nondefault_source_configuration(app):
    client, headers = client_for(app)
    with app.app_context():
        api = db.session.get(Api, 1)
        api.extracts = [{'name': 'trace', 'type': 'header', 'expression': 'X-Trace'}]
        api.response_example = False
        api.body = 0
        db.session.commit()
    tree = client.get('/api/projects/1/folders/tree').json['data']
    node = next(n for n in tree if n['id'] == 'folder_1')['children'][0]
    assert node['timeout'] == 42 and node['response_example'] is False and node['body'] == 0
    request = {field: node[field] for field in ('method', 'path', 'base_url', 'headers', 'params', 'body',
                                              'body_type', 'prefix_url_id', 'timeout', 'extracts', 'assertions')}
    case = create(client, headers, request=request)
    assert case['request_overrides'] == {'assertions': request['assertions'], 'pre_script': {}, 'post_script': {}}
    with app.app_context():
        spec = TestCaseLoader().load_request(case_id=case['id'])
        assert spec.timeout == 42 and spec.body == 0
        assert spec.extracts[0].name == 'trace'
    assert client.get('/api/projects/1/apis/1').json['data']['response_example'] is False


@pytest.mark.parametrize('managed', [False, True])
def test_real_engine_preserves_environment_and_case_result(app, monkeypatch, managed):
    from cryptography.fernet import Fernet
    from app.engine.api_engine import ApiEngine
    from app.migrations.api_engine_migration import migrate_api_engine_schema
    from app.models.env_variable import Environment, EnvironmentVariable, PrefixUrl

    transport = CaseTransport()
    factory = lambda: ApiEngine(http_client=transport, default_reporters=[])
    monkeypatch.setattr('app.routes.api.get_api_engine', factory)
    app.extensions['api_engine_factory'] = factory
    app.config.update(API_ENGINE_V2_ENABLED=managed, API_ENGINE_STORAGE_KEY=Fernet.generate_key().decode(),
                      API_ENGINE_WORKER_ENABLED=False)
    with app.app_context():
        migrate_api_engine_schema()
        db.session.add(Environment(id=1, project_id=1, name='Test'))
        db.session.flush()
        db.session.add_all([PrefixUrl(id=1, environment_id=1, module='', service='', url='https://example.test'),
                           EnvironmentVariable(environment_id=1, project_id=1, name='account', value='test-user')])
        db.session.flush()
        api = db.session.get(Api, 1)
        api.base_url = None
        api.prefix_url_id = 1
        api.method = 'GET'
        api.params = {'identity': '{{account}}'}
        api.assertions = [{'type': 'status_code', 'config': {'expected': 200}}]
        db.session.commit()
    client, headers = client_for(app)
    case = create(client, headers)
    response = client.post(f"{BASE}/{case['id']}/test", json={'environment_id': 1}, headers=headers)
    assert response.status_code == 200, response.json
    assert response.json['data']['response'] is not None, response.json
    assert response.json['data']['response']['body'] == 0, response.json
    assert transport.sent[0].url == 'https://example.test/orders'
    assert transport.sent[0].params == {'identity': 'test-user'}
    with app.app_context():
        result = Result.query.filter_by(case_id=case['id']).one()
        assert result.actual_response == 0 and result.actual_status == 200


def test_referenced_case_delete_returns_conflict_on_both_routes(app):
    from app.models.automation import AutomationTask, AutomationTaskCase
    client, headers = client_for(app)
    case = create(client, headers)
    with app.app_context():
        task = AutomationTask(project_id=1, name='Order flow', task_no='AT-1-0001')
        db.session.add(task)
        db.session.flush()
        db.session.add(AutomationTaskCase(task_id=task.id, case_id=case['id']))
        db.session.commit()
    for route in (f"{BASE}/{case['id']}", f"/api/cases/{case['id']}"):
        response = client.delete(route, headers=headers)
        assert response.status_code == 409
        assert response.json['error']['code'] == 'case_in_use'
    assert client.get(f"{BASE}/{case['id']}").status_code == 200
