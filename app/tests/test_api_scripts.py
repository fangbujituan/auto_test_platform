"""Persistence round trips and explicit additive schema upgrade."""
import pytest
from flask import Flask
from sqlalchemy import inspect, text
from app.models.base import db
from app.models.api import Api
from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
from app.migrations.api_scripts_migration import migrate_api_scripts_schema, run_migration
from app.tests.test_api_cases import app, client_for, create, BASE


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
