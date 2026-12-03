"""Persist editor annotations without changing executable HTTP request values."""
from copy import deepcopy

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.loaders.api_model_loader import ApiModelLoader
from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
from app.models.api import Api
from app.models.base import db
from app.models.case import TestCase as Case
from app.tests.test_api_cases import app, client_for, create, BASE, CaseTransport


API_PATH = '/api/projects/1/apis/1'
DESCRIPTIONS = {'params': {'page': '页码'}, 'headers': {'X-Version': '客户端版本'}, 'body': {'quantity': '购买数量'}}


def tree_api(client, headers):
    tree = client.get('/api/projects/1/folders/tree', headers=headers).json['data']
    return next(item for folder in tree for item in folder.get('children', []) if item['id'] == 'api_1')


def test_api_create_and_description_only_update_round_trip_without_changing_values(app):
    client, headers = client_for(app)
    before = client.get(API_PATH, headers=headers).json['data']
    response = client.put(API_PATH, json={'field_descriptions': DESCRIPTIONS}, headers=headers)
    assert response.status_code == 200
    assert response.json['data']['field_descriptions'] == DESCRIPTIONS
    for key in ('params', 'headers', 'body'):
        assert response.json['data'][key] == before[key]
    assert client.get(API_PATH, headers=headers).json['data']['field_descriptions'] == DESCRIPTIONS
    assert tree_api(client, headers)['field_descriptions'] == DESCRIPTIONS
    listed = client.get('/api/projects/1/apis', headers=headers).json['data']
    assert next(item for item in listed if item['id'] == 1)['field_descriptions'] == DESCRIPTIONS

    created = client.post('/api/projects/1/apis', json={'name': 'Annotated', 'path': '/annotated',
        'field_descriptions': DESCRIPTIONS}, headers=headers)
    assert created.status_code == 200, created.json
    assert created.json['data']['field_descriptions'] == DESCRIPTIONS
    assert created.json['data']['params'] == {} and created.json['data']['headers'] == {}


def test_new_case_snapshots_descriptions_and_exposes_only_top_level_metadata(app):
    client, headers = client_for(app)
    client.put(API_PATH, json={'field_descriptions': DESCRIPTIONS}, headers=headers)
    inherited = create(client, headers)
    explicit = create(client, headers, field_descriptions={'params': {'page': '用例页码'}})
    cleared = create(client, headers, field_descriptions={})
    client.put(API_PATH, json={'field_descriptions': {'params': {'page': '接口后来改的说明'}}}, headers=headers)
    assert client.get(f"{BASE}/{inherited['id']}", headers=headers).json['data']['field_descriptions'] == DESCRIPTIONS
    assert inherited['field_descriptions'] == DESCRIPTIONS
    assert explicit['field_descriptions'] == {'params': {'page': '用例页码'}}
    assert cleared['field_descriptions'] == {}
    assert 'field_descriptions' not in inherited['request']
    assert 'field_descriptions' not in inherited['request_overrides']
    nodes = {item['raw_id']: item for item in tree_api(client, headers)['children']}
    assert nodes[inherited['id']]['field_descriptions'] == DESCRIPTIONS
    assert nodes[explicit['id']]['field_descriptions'] == explicit['field_descriptions']
    listed = client.get(BASE, headers=headers).json['data']
    assert next(item for item in listed if item['id'] == inherited['id'])['field_descriptions'] == DESCRIPTIONS
    assert client.get(f"/api/cases/{inherited['id']}", headers=headers).json['data']['field_descriptions'] == DESCRIPTIONS


@pytest.mark.parametrize('empty', [{}, {'params': {}, 'headers': {}, 'body': {}}, {'params': {'page': ''}}])
def test_api_and_case_metadata_can_be_cleared_without_touching_request(app, empty):
    client, headers = client_for(app)
    client.put(API_PATH, json={'field_descriptions': DESCRIPTIONS}, headers=headers)
    case = create(client, headers)
    case_path = f"{BASE}/{case['id']}"
    for path in (API_PATH, case_path):
        retained = client.put(path, json={'name': 'Renamed'}, headers=headers)
        assert retained.json['data']['field_descriptions'] == DESCRIPTIONS
        response = client.put(path, json={'field_descriptions': empty}, headers=headers)
        assert response.status_code == 200, response.json
        assert response.json['data']['field_descriptions'] == empty
    assert client.get(case_path, headers=headers).json['data']['request'] == case['request']


@pytest.mark.parametrize('invalid', [None, [], 'bad', {'query': {}}, {'params': []},
    {'headers': {'X-Test': 1}}, {'body': {'quantity': None}}, {'params': {'page': {'description': 'bad'}}}])
def test_invalid_metadata_is_rejected_before_api_or_case_changes(app, invalid):
    client, headers = client_for(app)
    case = create(client, headers)
    for path in (API_PATH, f"{BASE}/{case['id']}"):
        before = client.get(path, headers=headers).json['data']
        response = client.put(path, json={'name': 'Must not change', 'field_descriptions': invalid}, headers=headers)
        assert response.status_code == 422, response.json
        after = client.get(path, headers=headers).json['data']
        assert after['name'] == before['name']
        assert after['field_descriptions'] == before['field_descriptions']
    assert client.post('/api/projects/1/apis', json={'name': 'Bad', 'path': '/', 'field_descriptions': invalid}, headers=headers).status_code == 422
    assert client.post(BASE, json={'name': 'Bad', 'field_descriptions': invalid}, headers=headers).status_code == 422


def test_metadata_is_not_a_case_request_override_and_null_legacy_cases_stay_empty(app):
    client, headers = client_for(app)
    assert client.get(API_PATH, headers=headers).json['data']['field_descriptions'] == {}
    assert client.post(BASE, json={'name': 'Bad', 'request': {'field_descriptions': DESCRIPTIONS}}, headers=headers).status_code == 400
    with app.app_context():
        db.session.add(Case(id=30, name='Existing derived case', project_id=1, api_id=1, url='/orders'))
        db.session.commit()
    client.put(API_PATH, json={'field_descriptions': DESCRIPTIONS}, headers=headers)
    assert client.get(f'{BASE}/30', headers=headers).json['data']['field_descriptions'] == {}


def test_standalone_case_metadata_uses_same_validation_and_clear_semantics(app):
    client, headers = client_for(app)
    response = client.post('/api/cases', json={'name': 'Standalone', 'project_id': 1, 'url': '/standalone',
        'field_descriptions': DESCRIPTIONS}, headers=headers)
    assert response.status_code == 200, response.json
    case_id = response.json['data']['id']
    assert response.json['data']['field_descriptions'] == DESCRIPTIONS
    path = f'/api/cases/{case_id}'
    assert client.put(path, json={'field_descriptions': {'body': {'quantity': False}}}, headers=headers).status_code == 422
    assert client.get(path, headers=headers).json['data']['field_descriptions'] == DESCRIPTIONS
    assert client.put(path, json={'field_descriptions': {}}, headers=headers).json['data']['field_descriptions'] == {}


@pytest.mark.parametrize('entry', ['api', 'draft', 'case'])
def test_field_descriptions_never_enter_http_execution(app, monkeypatch, entry):
    client, headers = client_for(app)
    transport = CaseTransport()
    monkeypatch.setattr('app.routes.api.get_api_engine', lambda: ApiEngine(http_client=transport, default_reporters=[]))
    configured = {'method': 'GET', 'path': '/orders', 'base_url': 'https://example.test',
                  'params': {'page': 1}, 'headers': {'X-Version': '1'}, 'body': {'quantity': 2},
                  'assertions': [{'type': 'status_code', 'config': {'expected': 200}}],
                  'field_descriptions': DESCRIPTIONS}
    assert client.put(API_PATH, json=configured, headers=headers).status_code == 200
    case = create(client, headers, request={key: deepcopy(value) for key, value in configured.items() if key != 'field_descriptions'})
    with app.app_context():
        for spec in (ApiModelLoader().load_request(api_id=1, project_id=1), TestCaseLoader().load_request(case_id=case['id'])):
            assert 'field_descriptions' not in spec.to_dict()
    if entry == 'case':
        url, payload = f"{BASE}/{case['id']}/test", {}
    elif entry == 'draft':
        url, payload = '/api/projects/1/apis/test', configured
    else:
        url, payload = API_PATH + '/test', {}
    response = client.post(url, json=payload, headers=headers)
    assert response.status_code == 200 and response.json['data']['passed'], response.json
    assert len(transport.sent) == 1
    sent = transport.sent[0]
    assert sent.params == {'page': 1} and sent.headers == {'X-Version': '1'} and sent.body == {'quantity': 2}
    assert 'field_descriptions' not in response.json['data']['request']
