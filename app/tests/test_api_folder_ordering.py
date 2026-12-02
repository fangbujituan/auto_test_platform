"""Folder order is project-scoped, atomic and durable across fresh sessions."""
from datetime import datetime

import pytest
from flask import Flask
from flask_smorest import Api as OpenApi
from sqlalchemy import event, text

from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Permission, Role
from app.models.user import User
from app.routes.api_folder import folder_blp
from app.services.auth import init_auth
from app.services.auth.session import activate_policy
from app.tests.auth_helpers import seed_session


BASE = '/api/projects/1/folders'


@pytest.fixture
def app(tmp_path):
    app = Flask('api-folder-ordering-test')
    app.config.update(
        TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'folders.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE='Folder Order', API_VERSION='v1',
        OPENAPI_VERSION='3.0.3', AUTH_MODE='local', AUTH_COOKIE_SECURE=False, AUTH_SESSION_EPOCH=1,
    )
    db.init_app(app)
    OpenApi(app).register_blueprint(folder_blp)
    init_auth(app)
    with app.app_context():
        @event.listens_for(db.engine, 'connect')
        def foreign_keys(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')

        # Historical deployments can still contain NULL folder types.
        type_column = ApiFolder.__table__.c.type
        original_nullable = type_column.nullable
        try:
            type_column.nullable = True
            db.create_all()
        finally:
            type_column.nullable = original_nullable

        permissions = [Permission(name=f'project:{action}', resource='project', action=action)
                       for action in ('read', 'create', 'update', 'delete')]
        db.session.add_all([
            Role(id=1, name='owner', permissions=permissions),
            Role(id=2, name='viewer', permissions=[p for p in permissions if p.action == 'read']),
            User(id=1, username='owner', password_hash='unused'),
            User(id=2, username='viewer', password_hash='unused'),
            Project(id=1, name='Visible'), Project(id=2, name='Private'),
        ])
        db.session.flush()
        db.session.add_all([
            ProjectMember(project_id=1, user_id=1, role_id=1),
            ProjectMember(project_id=1, user_id=2, role_id=2),
            *[ApiFolder(id=folder_id, project_id=1, name=f'Root {folder_id}', sort_order=0,
                        created_at=datetime(2026, 1, 1)) for folder_id in (1, 2, 3)],
            ApiFolder(id=4, project_id=2, name='Private', sort_order=-50),
            ApiFolder(id=5, project_id=1, name='Automation', type='automation', sort_order=-50),
        ])
        db.session.flush()
        db.session.add_all([
            ApiFolder(id=6, project_id=1, parent_id=1, name='Child A', sort_order=0),
            ApiFolder(id=7, project_id=1, parent_id=1, name='Child B', sort_order=0),
            ApiFolder(id=8, project_id=1, parent_id=2, name='Other child', sort_order=0),
            Api(id=1, project_id=1, folder_id=1, name='API', path='/api'),
            Api(id=2, project_id=1, name='Uncategorized API', path='/unclassified'),
        ])
        db.session.commit()
        db.session.execute(text('UPDATE api_folders SET type = NULL, sort_order = NULL WHERE id = 3'))
        db.session.commit()
        activate_policy()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def client_for(app, user_id=1):
    client = app.test_client(use_cookies=False)
    client.environ_base.update({f'HTTP_{name.upper().replace("-", "_")}': value
                               for name, value in seed_session(app, user_id=user_id).items()})
    return client


def folder_ids(client, *, parent_id=None, tree=False):
    response = client.get(f'{BASE}{"/tree" if tree else ""}')
    assert response.status_code == 200, response.json
    nodes = response.json['data']
    id_key = 'raw_id' if tree else 'id'
    if parent_id is not None:
        nodes = next(node for node in nodes if node[id_key] == parent_id)['children']
    return [node[id_key] for node in nodes
            if not tree or (node['type'] == 'folder' and not node.get('is_virtual'))]


def stored_order(app):
    with app.app_context():
        return {folder.id: (folder.sort_order, folder.parent_id, folder.type)
                for folder in ApiFolder.query.order_by(ApiFolder.id).all()}


@pytest.mark.parametrize('parent_id,original_ids', [(None, [1, 2, 3]), (1, [6, 7])])
def test_new_api_folder_is_first_after_reorder_and_reload(app, parent_id, original_ids):
    client = client_for(app)
    order = list(reversed(original_ids))
    response = client.put(f'{BASE}/reorder', json={'parent_id': parent_id, 'type': 'api', 'folder_ids': order})
    assert response.status_code == 200, response.json
    response = client.post(BASE, json={'name': 'Newest', 'parent_id': parent_id})
    assert response.status_code == 200, response.json
    first_id = response.json['data']['id']
    response = client.post(BASE, json={'name': 'Even newer', 'parent_id': parent_id})
    assert response.status_code == 200, response.json
    newest_id = response.json['data']['id']
    expected = [newest_id, first_id, *order]
    fresh_client = client_for(app)
    assert folder_ids(fresh_client, parent_id=parent_id) == expected
    assert folder_ids(fresh_client, parent_id=parent_id, tree=True) == expected


def test_new_folder_precedes_historical_null_order_and_explicit_order_is_preserved(app):
    client = client_for(app)
    assert folder_ids(client) == [1, 2, 3]
    explicit = client.post(BASE, json={'name': 'Explicit', 'sort_order': -30})
    assert explicit.status_code == 200, explicit.json
    assert explicit.json['data']['sort_order'] == -30
    newest = client.post(BASE, json={'name': 'Newest'})
    assert newest.status_code == 200, newest.json
    assert folder_ids(client, tree=True) == [newest.json['data']['id'], explicit.json['data']['id'], 1, 2, 3]
    other_type = client.post(BASE, json={'name': 'Automation default', 'type': 'automation'})
    assert other_type.status_code == 200, other_type.json
    assert other_type.json['data']['sort_order'] == 0


@pytest.mark.parametrize('parent_id,order', [(None, [3, 1, 2]), (1, [7, 6])])
def test_reorder_persists_in_database_and_both_tree_endpoints(app, parent_id, order):
    client = client_for(app)
    original = stored_order(app)
    response = client.put(f'{BASE}/reorder', json={'type': 'api', 'parent_id': parent_id, 'folder_ids': order})
    assert response.status_code == 200, response.json
    assert response.json['code'] == 0
    # Read through a new SQLAlchemy session and a separate authenticated client.
    persisted = stored_order(app)
    for folder_id, (position, parent, folder_type) in persisted.items():
        if folder_id in order:
            assert position == order.index(folder_id)
            assert parent == parent_id
        else:
            assert (position, parent, folder_type) == original[folder_id]
    fresh_client = client_for(app)
    assert folder_ids(fresh_client, parent_id=parent_id) == order
    assert folder_ids(fresh_client, parent_id=parent_id, tree=True) == order
    api_tree = fresh_client.get(f'{BASE}/tree').json['data']
    assert api_tree[-1]['is_virtual'] is True
    assert next(node for node in api_tree if node['raw_id'] == 1)['children'][-1]['id'] == 'api_1'


def test_same_position_and_timestamp_have_stable_id_order(app):
    client = client_for(app)
    with app.app_context():
        ApiFolder.query.filter(ApiFolder.id.in_([6, 7])).update({'created_at': datetime(2026, 1, 1)})
        db.session.commit()
        assert [child['id'] for child in db.session.get(ApiFolder, 1).to_dict(include_children=True)['children']] == [6, 7]
    assert folder_ids(client) == [1, 2, 3]
    assert folder_ids(client, tree=True) == [1, 2, 3]
    assert folder_ids(client, parent_id=1, tree=True) == [6, 7]


@pytest.mark.parametrize('payload,status', [
    ([], 400), (None, 400), ({}, 400), ({'folder_ids': []}, 400),
    ({'folder_ids': [1, 1, 3]}, 400), ({'folder_ids': [1, True, 3]}, 400),
    ({'folder_ids': [1, 2.0, 3]}, 400), ({'folder_ids': [1, '2', 3]}, 400),
    ({'folder_ids': [1, 0, 3]}, 400), ({'folder_ids': [1, -2, 3]}, 400),
    ({'folder_ids': {'1': 0, '2': 1, '3': 2}}, 400),
    ({'folder_ids': [1, 2, 3], 'parent_id': 0}, 400),
    ({'folder_ids': [1, 2, 3], 'parent_id': True}, 400),
    ({'folder_ids': [1, 2, 3], 'parent_id': '1'}, 400),
    ({'folder_ids': [1, 2, 3], 'type': 'invalid'}, 400),
    ({'folder_ids': [1, 2, 3], 'type': []}, 400),
    ({'folder_ids': [1, 2]}, 409),
    ({'folder_ids': [1, 2, 999]}, 409),
    ({'folder_ids': [1, 2, 4]}, 409),
    ({'folder_ids': [1, 2, 5]}, 409),
    ({'folder_ids': [1, 2, 6]}, 409),
    ({'folder_ids': [7, 8], 'parent_id': 1}, 409),
    ({'folder_ids': [6, 7], 'parent_id': 4}, 400),
    ({'folder_ids': [6, 7], 'parent_id': 5}, 400),
    ({'folder_ids': [6, 7], 'parent_id': 999}, 400),
])
def test_invalid_scope_or_payload_does_not_change_any_order(app, payload, status):
    client = client_for(app)
    original = stored_order(app)
    response = client.put(f'{BASE}/reorder', json=payload)
    assert response.status_code == status, response.json
    assert stored_order(app) == original


def test_stale_sibling_list_does_not_overwrite_new_folder(app):
    client = client_for(app)
    response = client.post(BASE, json={'name': 'Added by another user'})
    assert response.status_code == 200, response.json
    original = stored_order(app)
    response = client.put(f'{BASE}/reorder', json={'folder_ids': [3, 2, 1]})
    assert response.status_code == 409, response.json
    assert stored_order(app) == original


def test_reorder_requires_authentication_and_project_update_permission(app):
    payload = {'folder_ids': [3, 2, 1]}
    original = stored_order(app)
    assert app.test_client().put(f'{BASE}/reorder', json=payload).status_code == 401
    assert client_for(app, 2).put(f'{BASE}/reorder', json=payload).status_code == 403
    assert client_for(app).put('/api/projects/2/folders/reorder', json={'folder_ids': [4]}).status_code == 403
    assert stored_order(app) == original


def test_failed_write_rolls_back_the_entire_order(app):
    client = client_for(app)
    original = stored_order(app)
    writes = []

    def fail_after_update(_conn, _cursor, statement, *_args):
        if statement.startswith('UPDATE api_folders'):
            writes.append(statement)
            raise RuntimeError('Simulated storage failure after UPDATE')

    with app.app_context():
        engine = db.engine
    event.listen(engine, 'after_cursor_execute', fail_after_update)
    try:
        response = client.put(f'{BASE}/reorder', json={'folder_ids': [3, 2, 1]})
    finally:
        event.remove(engine, 'after_cursor_execute', fail_after_update)
    assert writes
    assert response.status_code == 500, response.json
    assert stored_order(app) == original
