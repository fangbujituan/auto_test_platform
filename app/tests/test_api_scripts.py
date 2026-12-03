"""Persistence round trips and explicit additive schema upgrade."""
import sqlite3

import pytest
from flask import Flask
from sqlalchemy import inspect, text
from app.models.base import db
from app.models.api import Api
from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
from app.migrations.api_scripts_migration import migrate_api_scripts_schema, run_migration
from app.tests.test_api_cases import app, client_for, create, BASE
from app.tests.test_api_cases import CaseTransport
from app.engine.api_engine import ApiEngine


def test_editor_fields_survive_api_tree_case_and_loader(app):
    client, headers = client_for(app)
    fields = {'pre_script': {'language': 'python', 'code': 'ctx.variables.set("count", 2)', 'enabled': True},
              'post_script': {'language': 'python', 'code': 'assert ctx.response.status_code == 201', 'enabled': True},
              'assertions': [{'type': 'status_code', 'name': 'created', 'config': {'expected': 201}, 'enabled': True}]}
    response = client.put('/api/projects/1/apis/1', json=fields, headers=headers)
    assert response.status_code == 200, response.json
    assert all(response.json['data'][key] == value for key,value in fields.items())
    tree = client.get('/api/projects/1/folders/tree').json['data']
    node = next(n for n in tree if n['id'] == 'folder_1')['children'][0]
    assert node['pre_script'] == fields['pre_script']
    case = create(client, headers, request=fields)
    # API changes must not replace a case's explicitly saved execution config.
    response = client.put('/api/projects/1/apis/1', json={'pre_script': {}, 'assertions': []}, headers=headers)
    assert response.status_code == 200
    with app.app_context():
        spec = TestCaseLoader().load_request(case_id=case['id'])
        assert spec.pre_script == fields['pre_script']
        assert spec.post_script == fields['post_script']
        assert spec.assertions[0].name == 'created'
    changed = client.put(f"{BASE}/{case['id']}", json={'request': {'assertions': [], 'post_script': {}}}, headers=headers)
    assert changed.status_code == 200
    assert changed.json['data']['request']['assertions'] == []
    assert changed.json['data']['request']['post_script'] == {}


@pytest.mark.parametrize('bad', [
    {'pre_script': {'code': 'import os'}}, {'post_script': {'language': 'javascript', 'code': ''}},
    {'assertions': [{'type': 'status_code', 'config': {'expected': 999}}]},
    {'assertions': [{'type': 'json_path', 'config': {'path': '$.x', 'op': 'gt', 'value': '1'}}]},
])
def test_invalid_editor_configuration_is_not_saved(app, bad):
    client, headers = client_for(app)
    assert client.put('/api/projects/1/apis/1', json=bad, headers=headers).status_code == 422
    assert client.post(BASE, json={'name': 'bad', 'request': bad}, headers=headers).status_code == 422
    with app.app_context():
        assert db.session.get(Api,1).assertions[0]['config']['expected'] == 201


def test_script_database_choices_are_project_scoped_and_hide_configuration(app):
    app.config['API_ENGINE_PROJECT_POLICIES'] = {
        '1': {'database_connections': {
            'orders': {'name': 'Orders', 'url': 'mysql://user:secret@private-host/db', 'read_only': False},
            'reports': {'url': 'sqlite:///private-report.sqlite'},
            'invalid': {}, 'blank': {'url': ''}, 'bad': 'private-value',
        }},
        '2': {'database_connections': {'other': {'name': 'Other project', 'url': 'sqlite:///private.sqlite'}}},
    }
    client, headers = client_for(app)
    response = client.get('/api/projects/1/apis/script-database-connections', headers=headers)
    assert response.status_code == 200
    assert response.json == {'code': 0, 'data': [{'id': 'orders', 'name': 'Orders'}, {'id': 'reports', 'name': 'reports'}]}
    assert 'private' not in response.get_data(as_text=True) and 'secret' not in response.get_data(as_text=True)
    assert client.get('/api/projects/2/apis/script-database-connections', headers=headers).status_code == 403
    # The named route must coexist with normal API detail paths.
    assert client.get('/api/projects/1/apis/1', headers=headers).status_code == 200


def test_script_database_choices_use_existing_project_read_permission(app):
    path = '/api/projects/1/apis/script-database-connections'
    assert app.test_client().get(path).status_code == 401
    client, headers = client_for(app, 2)
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json == {'code': 0, 'data': []}
    assert client.get('/api/projects/2/apis/script-database-connections', headers=headers).status_code == 403


@pytest.mark.parametrize('entry', ['api', 'draft', 'case'])
def test_default_debug_entries_execute_database_template_with_project_connection(app, tmp_path, monkeypatch, entry):
    path = tmp_path / 'script-orders.sqlite'
    foreign_path = tmp_path / 'foreign-project.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE orders (id INTEGER)')
        connection.execute('INSERT INTO orders VALUES (42)')
    app.config['API_ENGINE_PROJECT_POLICIES'] = {
        '1': {'database_connections': {'orders': {'url': f'sqlite:///{path}'}}},
        '2': {'database_connections': {'foreign': {'url': f'sqlite:///{foreign_path}'},
                                      'orders': {'url': f'sqlite:///{foreign_path}'}}},
    }
    assert app.config.get('API_ENGINE_V2_ENABLED', False) is False
    transport = CaseTransport()
    monkeypatch.setattr('app.routes.api.get_api_engine', lambda: ApiEngine(http_client=transport, default_reporters=[]))
    client, headers = client_for(app)
    prepared = {'method': 'GET', 'path': '/orders', 'base_url': 'https://example.test',
                'params': {'id': '{{order_id}}'}, 'assertions': [{'type': 'status_code', 'config': {'expected': 200}}],
                'pre_script': {'language': 'python', 'enabled': True, 'code':
                    'result = ctx.db.query("orders", "SELECT id FROM orders")\nctx.variables.set("order_id", result["rows"][0]["id"])\nctx.wait(1)'}}
    if entry == 'api':
        saved = client.put('/api/projects/1/apis/1', json=prepared, headers=headers)
        assert saved.status_code == 200
        url, payload = '/api/projects/1/apis/1/test', {}
    elif entry == 'case':
        saved = create(client, headers, request=prepared)
        url, payload = f"{BASE}/{saved['id']}/test", {}
    else:
        url, payload = '/api/projects/1/apis/test', prepared
    response = client.post(url, json=payload, headers=headers)
    assert response.status_code == 200, response.json
    assert response.json['data']['passed'] is True, response.json
    assert len(transport.sent) == 1
    assert transport.sent[0].params == {'id': 42}
    assert str(path) not in response.get_data(as_text=True)

    forbidden = {**prepared, 'pre_script': {'code':
        'result = ctx.db.query("foreign", "SELECT 1")\nctx.variables.set("order_id", 1)'}}
    response = client.post(url, json={'request': forbidden} if entry == 'case' else forbidden, headers=headers)
    assert response.status_code == 200, response.json
    assert response.json['data']['passed'] is False
    assert '当前项目没有可用的该数据库连接' in str(response.json)
    assert len(transport.sent) == 1
    assert not foreign_path.exists()


def test_migration_preserves_data_and_can_repeat(tmp_path):
    application = Flask('script-migration')
    application.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{tmp_path / "old.db"}'
    db.init_app(application)
    with application.app_context():
        with db.engine.begin() as connection:
            connection.execute(text('CREATE TABLE apis (id INTEGER PRIMARY KEY, name TEXT, assertions JSON)'))
            connection.execute(text("INSERT INTO apis VALUES (1, 'old', '[]')"))
        migrate_api_scripts_schema()
        migrate_api_scripts_schema()
        assert {c['name'] for c in inspect(db.engine).get_columns('apis')} >= {'pre_script','post_script'}
        with db.engine.connect() as connection:
            assert tuple(connection.execute(text('SELECT name, assertions, pre_script, post_script FROM apis')).one()) == ('old','[]',None,None)
        db.engine.dispose()


def test_migration_cli_never_guesses_database(monkeypatch):
    monkeypatch.delenv('API_SCRIPT_DATABASE_URI', raising=False)
    with pytest.raises(SystemExit): run_migration()
