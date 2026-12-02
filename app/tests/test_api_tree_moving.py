"""Drag operations preserve ownership and commit the entire tree change once."""
import pytest
from flask import Flask
from sqlalchemy import event, inspect, text

from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.base import db
from app.models.case import TestCase as Case
from app.migrations.api_tree_ordering_migration import migrate_api_tree_ordering_schema
from app.tests.test_api_folder_ordering import app, client_for, folder_ids


BASE = '/api/projects/1/folders'


@pytest.fixture
def tree_app(app):
    with app.app_context():
        db.session.add_all([
            Api(id=3, project_id=1, folder_id=1, name='Other API', path='/other', sort_order=1),
            Api(id=4, project_id=1, folder_id=2, name='Target API', path='/target'),
            Api(id=5, project_id=2, folder_id=4, name='Private API', path='/private'),
        ])
        db.session.flush()
        db.session.add_all([
            Case(id=1, project_id=1, api_id=1, name='Case 1', url='/api', sort_order=0),
            Case(id=2, project_id=1, api_id=1, name='Case 2', url='/api', sort_order=1),
            Case(id=3, project_id=1, api_id=1, name='Case 3', url='/api', sort_order=2),
            Case(id=4, project_id=1, api_id=4, name='Foreign source', url='/target'),
            Case(id=5, project_id=2, api_id=5, name='Private case', url='/private'),
            Case(id=6, project_id=1, name='Standalone debug', url='/debug'),
        ])
        db.session.commit()
    return app


def move(client, kind, identity, target_kind, target_id, position='inner'):
    return client.put(BASE + '/tree/move', json={
        'kind': kind, 'id': identity, 'target_kind': target_kind,
        'target_id': target_id, 'position': position,
    })


def snapshot(application):
    with application.app_context():
        return {
            'folders': [(r.id, r.parent_id, r.sort_order, r.updated_at) for r in ApiFolder.query.order_by(ApiFolder.id)],
            'apis': [(r.id, r.folder_id, r.sort_order, r.updated_at) for r in Api.query.order_by(Api.id)],
            'cases': [(r.id, r.api_id, r.sort_order, r.updated_at) for r in Case.query.order_by(Case.id)],
        }


def tree(client):
    response = client.get(BASE + '/tree')
    assert response.status_code == 200, response.json
    nodes = {}
    def visit(rows):
        for row in rows:
            nodes[row['id']] = row
            visit(row.get('children', []))
    visit(response.json['data'])
    return nodes


def test_folder_move_preserves_subtree_and_can_return_to_root(tree_app):
    client = client_for(tree_app)
    response = move(client, 'folder', 1, 'folder', 2)
    assert response.status_code == 200 and response.json['data']['changed'] is True
    nodes = tree(client_for(tree_app))
    assert nodes['folder_1']['parent_id'] == 2
    assert [row['id'] for row in nodes['folder_1']['children']] == ['folder_6', 'folder_7', 'api_1', 'api_3']
    assert nodes['folder_1'] in nodes['folder_2']['children']
    assert move(client, 'folder', 1, 'folder', 2, 'before').status_code == 200
    assert folder_ids(client_for(tree_app), tree=True) == [1, 2, 3]
    assert move(client, 'folder', 3, 'folder', 1, 'before').status_code == 200
    assert folder_ids(client_for(tree_app), tree=True) == [3, 1, 2]


def test_api_can_move_sort_and_become_uncategorized_with_cases_intact(tree_app):
    client = client_for(tree_app)
    response = move(client, 'api', 1, 'api', 4, 'before')
    assert response.status_code == 200 and response.json['data']['changed'] is True
    nodes = tree(client_for(tree_app))
    assert [row['id'] for row in nodes['folder_2']['children']] == ['folder_8', 'api_1', 'api_4']
    assert nodes['api_1']['folder_id'] == 2
    assert [case['id'] for case in nodes['api_1']['children']] == ['api_case_1', 'api_case_2', 'api_case_3']
    assert all(case['api_id'] == 1 and case['folder_id'] == 2 for case in nodes['api_1']['children'])
    assert move(client, 'api', 1, 'folder', None).status_code == 200
    nodes = tree(client_for(tree_app))
    assert [row['id'] for row in nodes['folder_uncategorized']['children']] == ['api_2', 'api_1']
    assert nodes['api_1']['folder_id'] is None
    assert move(client, 'api', 3, 'folder', 2).status_code == 200
    assert tree(client)['api_3']['folder_id'] == 2


def test_case_reorders_only_inside_source_api(tree_app):
    client = client_for(tree_app)
    response = move(client, 'api_case', 3, 'api_case', 1, 'before')
    assert response.status_code == 200 and response.json['data']['changed'] is True
    assert [row['raw_id'] for row in tree(client_for(tree_app))['api_1']['children']] == [3, 1, 2]
    response = move(client, 'api_case', 3, 'api', 1)
    assert response.status_code == 200 and response.json['data']['changed'] is True
    assert [row['raw_id'] for row in tree(client_for(tree_app))['api_1']['children']] == [1, 2, 3]


def test_empty_uncategorized_folder_remains_available_as_drop_target(tree_app):
    client = client_for(tree_app)
    assert move(client, 'api', 2, 'folder', 1).status_code == 200
    nodes = tree(client_for(tree_app))
    assert nodes['folder_uncategorized']['is_virtual'] is True
    assert nodes['folder_uncategorized']['children'] == []
    assert move(client, 'api', 1, 'folder', None).status_code == 200
    assert [row['raw_id'] for row in tree(client)['folder_uncategorized']['children']] == [1]


@pytest.mark.parametrize('target_kind,target_id,position', [
    ('folder', 1, 'inner'), ('folder', None, 'inner'), ('api', 4, 'inner'),
    ('api', 1, 'before'), ('api_case', 4, 'before'), ('api_case', 4, 'after'),
    ('api_case', 2, 'inner'), ('api_case', 1, 'after'),
])
def test_case_invalid_drop_is_complete_noop(tree_app, target_kind, target_id, position):
    client = client_for(tree_app)
    original = snapshot(tree_app)
    response = move(client, 'api_case', 1, target_kind, target_id, position)
    assert response.status_code == 200, response.json
    assert response.json['data']['changed'] is False
    assert snapshot(tree_app) == original


@pytest.mark.parametrize('kind,identity,target_kind,target_id,position,status', [
    ('folder', 1, 'folder', 6, 'inner', 400),
    ('folder', 1, 'folder', 6, 'before', 400),
    ('folder', 1, 'folder', None, 'inner', 400),
    ('folder', 1, 'folder', 5, 'inner', 404),
    ('folder', 1, 'folder', 4, 'inner', 404),
    ('folder', 1, 'api', 1, 'inner', 400),
    ('api', 1, 'api', 4, 'inner', 400),
    ('api', 1, 'folder', 2, 'before', 400),
    ('api', 1, 'folder', 5, 'inner', 404),
    ('api', 1, 'api', 5, 'after', 404),
    ('api_case', 1, 'api_case', 5, 'before', 404),
    ('api_case', 6, 'api_case', 1, 'before', 404),
    ('api', 5, 'folder', 1, 'inner', 404),
])
def test_invalid_moves_never_partially_change_tree(tree_app, kind, identity, target_kind, target_id, position, status):
    original = snapshot(tree_app)
    response = move(client_for(tree_app), kind, identity, target_kind, target_id, position)
    assert response.status_code == status, response.json
    assert snapshot(tree_app) == original


@pytest.mark.parametrize('changes', [
    {'kind': []}, {'kind': 'unknown'}, {'id': True}, {'id': 0}, {'id': '1'},
    {'target_kind': {}}, {'target_id': False}, {'target_id': '2'},
    {'target_kind': 'api', 'target_id': None}, {'position': []}, {'position': 'middle'},
])
def test_malformed_move_payloads_are_rejected(tree_app, changes):
    client = client_for(tree_app)
    original = snapshot(tree_app)
    payload = {'kind': 'folder', 'id': 1, 'target_kind': 'folder', 'target_id': 2, 'position': 'inner', **changes}
    response = client.put(BASE + '/tree/move', json=payload)
    assert response.status_code == 400, response.json
    assert snapshot(tree_app) == original


@pytest.mark.parametrize('parent_id,status', [(1, 400), (6, 400), (4, 404), (5, 400), (True, 400)])
def test_regular_folder_edit_also_rejects_cycles_and_foreign_types(tree_app, parent_id, status):
    original = snapshot(tree_app)
    response = client_for(tree_app).put(BASE + '/1', json={'parent_id': parent_id, 'name': 'Must not persist'})
    assert response.status_code == status, response.json
    assert snapshot(tree_app) == original
    with tree_app.app_context():
        assert db.session.get(ApiFolder, 1).name == 'Root 1'


def test_move_requires_project_update_permission(tree_app):
    original = snapshot(tree_app)
    assert move(tree_app.test_client(), 'api', 1, 'folder', 2).status_code == 401
    assert move(client_for(tree_app, 2), 'api', 1, 'folder', 2).status_code == 403
    assert snapshot(tree_app) == original


def test_failed_storage_rolls_back_parent_and_both_orders(tree_app):
    client = client_for(tree_app)
    original = snapshot(tree_app)
    with tree_app.app_context():
        engine = db.engine
    def fail_update(_conn, _cursor, statement, *_args):
        if statement.startswith('UPDATE apis'):
            raise RuntimeError('Simulated failure after UPDATE')
    event.listen(engine, 'after_cursor_execute', fail_update)
    try:
        response = move(client, 'api', 1, 'api', 4, 'before')
    finally:
        event.remove(engine, 'after_cursor_execute', fail_update)
    assert response.status_code == 500, response.json
    assert snapshot(tree_app) == original


def test_ordering_migration_is_additive_and_repeatable(tmp_path):
    application = Flask('tree-migration-test')
    application.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{tmp_path / 'old.sqlite'}"
    db.init_app(application)
    with application.app_context():
        with db.engine.begin() as connection:
            for table in ('apis', 'test_cases'):
                connection.execute(text(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT NOT NULL)'))
                connection.execute(text(f"INSERT INTO {table} (id, name) VALUES (7, 'Preserved')"))
        migrate_api_tree_ordering_schema()
        migrate_api_tree_ordering_schema()
        with db.engine.connect() as connection:
            for table in ('apis', 'test_cases'):
                assert connection.execute(text(f'SELECT id, name, sort_order FROM {table}')).all() == [(7, 'Preserved', 0)]
                column = next(item for item in inspect(connection).get_columns(table) if item['name'] == 'sort_order')
                assert column['nullable'] is False
        db.engine.dispose()

