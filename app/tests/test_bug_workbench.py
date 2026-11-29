"""Bug workbench HTTP contracts on isolated databases and authenticated sessions."""
from datetime import datetime
import json

from flask import Flask
from flask_smorest import Api
import pytest
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.base import db
from app.models.api_folder import ApiFolder
from app.models.bug import Bug
from app.models.bug_workbench import BugActivity, BugComment, BugCreateRequest, BugPersonalMark, BugView
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementRelation
from app.models.role import Permission, Role
from app.models.user import User
from app.routes.bug import bug_blp
from app.services.auth import init_auth
from app.services.auth.session import activate_policy
from app.tests.auth_helpers import seed_session

BASE = '/api/projects/1/bugs'


@pytest.fixture
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'bugs.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE='Bug tests', API_VERSION='v1',
                      OPENAPI_VERSION='3.0.3', AUTH_MODE='local', AUTH_COOKIE_SECURE=False)
    db.init_app(app)
    Api(app).register_blueprint(bug_blp)
    init_auth(app)
    with app.app_context():
        db.create_all()
        permissions = [Permission(name=f'project:{action}', resource='project', action=action)
                       for action in ['read', 'create', 'update', 'delete', 'manage_member']]
        db.session.add_all([
            Role(id=1, name='owner', permissions=permissions),
            Role(id=2, name='viewer', permissions=[permissions[0]]),
            Role(id=3, name='editor', permissions=permissions[:4]),
            User(id=1, username='owner'), User(id=2, username='editor'), User(id=3, username='viewer'),
            User(id=4, username='outside'), User(id=5, username='disabled', is_active=0),
            Project(id=1, name='Visible'), Project(id=2, name='Private'),
        ])
        db.session.flush()
        db.session.add_all([
            ProjectMember(project_id=1, user_id=1, role_id=1),
            ProjectMember(project_id=1, user_id=2, role_id=3),
            ProjectMember(project_id=1, user_id=3, role_id=2),
            ProjectMember(project_id=2, user_id=4, role_id=1),
            ProjectMember(project_id=1, user_id=5, role_id=1),
            ApiFolder(id=1, project_id=1, name='API folder'),
            ApiFolder(id=2, project_id=2, name='Private folder'),
            Requirement(id=1, project_id=1, creator_id=1, title='Linked requirement', req_number='ATP000001'),
            Requirement(id=2, project_id=2, creator_id=4, title='Private requirement', req_number='ATP000002'),
        ])
        db.session.flush()
        db.session.add_all([
            Bug(id=1, title='Login fails', project_id=1, reporter_id=1, assignee_id=2, verifier_id=1,
                category='业务', priority='critical', status='open'),
            Bug(id=2, title='Slow search', project_id=1, reporter_id=2, assignee_id=1,
                priority='medium', status='closed'),
            Bug(id=3, title='Terminated', project_id=1, reporter_id=2, status='terminated'),
            Bug(id=4, title='Private bug', project_id=2, reporter_id=4, status='open'),
        ])
        db.session.commit()
        activate_policy()
    app.config['HEADERS'] = {user: seed_session(app, user) for user in ['owner', 'editor', 'viewer', 'outside']}
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    client = app.test_client(use_cookies=False)
    headers = app.config['HEADERS']['owner']
    client.environ_base.update(HTTP_COOKIE=headers['Cookie'], HTTP_X_CSRF_TOKEN=headers['X-CSRF-Token'], HTTP_ORIGIN='http://localhost')
    return client


def get(client, path=BASE + '/1', **kwargs):
    response = client.get(path, **kwargs)
    assert response.status_code == 200, response.json
    return response.json['data']


def put(client, bug_id=1, **values):
    data = {'revision': get(client, BASE + f'/{bug_id}')['revision'], **values}
    response = client.put(BASE + f'/{bug_id}', json=data)
    assert response.status_code == 200, response.json
    return response.json['data']


def test_workbench_is_flat_paginated_and_folder_independent(app, client):
    data = get(client, BASE + '/workbench?per_page=1')
    assert len(data['items']) == 1 and data['total'] == 2
    assert data['stats']['total'] == 2 and data['stats']['completed'] == 1
    assert data['stats']['participants'] == 2 and data['stats']['mine'] == 2
    assert all(row['type'] == 'bug' for row in get(client, BASE + '/tree'))
    with app.app_context():
        folder = db.session.get(ApiFolder, 1)
        folder.name = 'Renamed API folder'
        db.session.commit()
    assert {row['title'] for row in get(client, BASE)} == {'Login fails', 'Slow search'}
    assert client.post(BASE, json={'title': 'Rejected', 'folder_id': 1}).status_code == 400
    assert client.put(BASE + '/1', json={'revision': 1, 'folder_id': 1}).status_code == 400
    assert client.get(BASE + '?folder_id=1').status_code == 400


def test_metadata_and_cross_project_permissions(app, client):
    data = get(client, BASE + '/metadata')
    assert len(data['statuses']) == 9 and data['priorities'][0] == {'value': 'critical', 'label': 'P0'}
    assert [row['id'] for row in data['members']] == [2, 1, 3]
    headers = app.config['HEADERS']['viewer']
    perms = get(client, BASE + '/metadata', headers=headers)['permissions']
    assert perms['read'] and not perms['edit'] and not perms['create']
    assert client.post(BASE, json={'title': 'Forbidden'}, headers=headers).status_code == 403
    assert client.put(BASE + '/1', json={'revision': 1, 'title': 'Forbidden'}, headers=headers).status_code == 403
    assert client.get('/api/projects/2/bugs/workbench').status_code == 403
    assert client.get(BASE + '/4').status_code == 404
    assert client.get(BASE, headers={**headers, 'Cookie': ''}).status_code == 401


def test_create_is_idempotent_and_keeps_existing_resource_identity(app, client):
    payload = {'title': 'Created', 'description': '<p>Steps</p><script>bad()</script>',
               'assignee_id': 2, 'verifier_id': 1, 'related_requirement_ids': [1],
               'client_request_id': 'create-test-1'}
    first = client.post(BASE, json=payload)
    assert first.status_code == 200, first.json
    record = first.json['data']
    assert record['folder_id'] is None and record['reporter_id'] == 1
    assert '<script' not in record['description']
    assert record['related_requirements'][0]['id'] == 1
    second = client.post(BASE, json=payload)
    assert second.json['data']['id'] == record['id']
    assert client.post(BASE, json={**payload, 'title': 'Changed payload'}).status_code == 409
    with app.app_context():
        assert Bug.query.count() == 5
        assert BugCreateRequest.query.count() == 1
    assert client.delete(BASE + f"/{record['id']}?revision={record['revision']}").status_code == 200
    assert client.post(BASE, json=payload).status_code == 410


@pytest.mark.parametrize('payload', [
    {'title': ''}, {'title': 'x' * 201}, {'title': 'x', 'status': 'closed'},
    {'title': 'x', 'priority': 'P9'}, {'title': 'x', 'assignee_id': 4},
    {'title': 'x', 'verifier_id': 5}, {'title': 'x', 'planned_start_date': 'invalid'},
    {'title': 'x', 'planned_start_date': '2026-12-02', 'planned_end_date': '2026-12-01'},
    {'title': 'x', 'tags': 'bad'}, {'title': 'x', 'extra': True},
])
def test_create_rejects_invalid_payloads(client, payload):
    response = client.post(BASE, json=payload)
    assert response.status_code == 400, response.json


def test_relations_reject_cross_project_and_preserve_partial_updates(app, client):
    assert client.post(BASE, json={'title': 'No', 'related_requirement_ids': [2]}).status_code == 403
    data = put(client, related_requirement_ids=[1], tags=['安全'], description='original')
    data = put(client, title='Rename only')
    assert data['tags'] == ['安全'] and data['description'] == 'original'
    assert data['related_requirements'][0]['id'] == 1
    assert get(client, BASE + '/workbench?requirement_id=1')['total'] == 1
    assert client.get(BASE + '/workbench?requirement_id=2').status_code == 403
    assert client.delete(BASE + f"/1?revision={data['revision']}").status_code == 200
    with app.app_context():
        assert RequirementRelation.query.filter_by(kind='bugs', target_id=1).count() == 0


def test_update_and_delete_require_current_revision(app, client):
    assert client.put(BASE + '/1', json={'title': 'No version'}).status_code == 428
    first = put(client, title='Edited')
    assert first['revision'] == 2
    assert client.put(BASE + '/1', json={'revision': 1, 'title': 'Stale'}).status_code == 409
    assert client.delete(BASE + '/1?revision=1').status_code == 409
    assert get(client)['title'] == 'Edited'
    with app.app_context():
        a, b = Session(db.engine), Session(db.engine)
        try:
            old_a, old_b = a.get(Bug, 1), b.get(Bug, 1)
            old_a.title = 'first writer'; a.commit()
            old_b.title = 'second writer'
            with pytest.raises(StaleDataError):
                b.commit()
            b.rollback()
        finally:
            a.close(); b.close()


def test_workflow_handoff_resolution_validation_and_audit(client):
    start = get(client)
    assert start['current_owner_id'] == 2
    assert client.put(BASE + '/1', json={'revision': 1, 'status': 'closed'}).status_code == 403
    assert client.put(BASE + '/1', json={'revision': 1, 'status': 'resolved'}).status_code == 400
    resolved = put(client, status='resolved', resolution_note='修复参数校验', developer_result='自测通过')
    assert resolved['current_owner_id'] == 1 and resolved['resolved_at'] and resolved['resolved_by'] == 1
    assert client.put(BASE + '/1', json={'revision': resolved['revision'], 'status': 'closed'}).status_code == 400
    closed = put(client, status='closed', verification_result='回归通过')
    assert closed['closed_at'] and closed['current_owner_id'] is None
    reopened = put(client, status='reopened', resolution_note='仍可复现，重新处理')
    assert reopened['resolved_at'] is None and reopened['resolution'] is None and reopened['closed_at'] is None
    assert reopened['current_owner_id'] == 2
    assert reopened['resolution_note'] == '仍可复现，重新处理'
    activity = get(client, BASE + '/1/activities?action=status')['items']
    assert len(activity) == 3
    change = next(c for c in activity[0]['changes'] if c['field'] == 'status')
    assert change == {'field': 'status', 'before': 'closed', 'after': 'reopened'}


def test_only_manager_can_terminate(app, client):
    headers = app.config['HEADERS']['editor']
    assert 'terminated' not in get(client, headers=headers)['allowed_transitions']
    assert client.put(BASE + '/1', json={'revision': 1, 'status': 'terminated'}, headers=headers).status_code == 403
    put(client, status='terminated')
    terminated = get(client, headers=headers)
    assert terminated['allowed_transitions'] == []
    assert client.put(BASE + '/1', json={'revision': terminated['revision'], 'status': 'reopened'}, headers=headers).status_code == 403
    assert get(client, BASE + '/workbench')['total'] == 1
    assert get(client, BASE + '/workbench?include_terminated=1')['total'] == 3


def test_browsing_personal_marks_does_not_change_bug_business_data(app, client):
    before = get(client)
    for endpoint in ['/workbench?sort_by=title&sort_order=asc', '/1', '/statistics', '/1/activities', '/views']:
        get(client, BASE + endpoint)
    assert get(client, BASE + '/workbench?scope=recent')['total'] == 0
    response = client.put(BASE + '/1/personal', json={'viewed': True, 'followed': True, 'favorited': True})
    assert response.status_code == 200, response.json
    after = get(client)
    assert after['revision'] == before['revision'] and after['updated_at'] == before['updated_at']
    for scope in ['recent', 'followed', 'favorited', 'created']:
        assert get(client, BASE + '/workbench?scope=' + scope)['total'] == 1
    assert get(client, BASE + '/workbench?scope=favorited', headers=app.config['HEADERS']['editor'])['total'] == 0
    with app.app_context():
        assert BugActivity.query.count() == 0


def test_filters_sort_group_counts_are_not_page_scoped(client):
    data = get(client, BASE + '/workbench?group_by=status&per_page=1')
    assert sum(group['count'] for group in data['stats']['groups']) == 2
    grouped = get(client, BASE + '/workbench?group_by=status&group_key=open&per_page=1')
    assert grouped['total'] == 1 and grouped['stats']['total'] == 1
    assert grouped['stats']['completed'] == 0
    assert sum(group['count'] for group in grouped['stats']['groups']) == 2
    assert get(client, BASE + '/workbench?keyword=BUG000001')['items'][0]['id'] == 1
    assert get(client, BASE + '/workbench?sort_by=priority&sort_order=desc')['items'][0]['priority'] == 'critical'
    assert get(client, BASE + '/workbench?sort_by=priority&sort_order=asc')['items'][0]['priority'] == 'medium'
    advanced = {'logic': 'and', 'conditions': [
        {'field': 'title', 'operator': 'contains', 'value': 'Login'},
        {'logic': 'or', 'conditions': [{'field': 'priority', 'operator': 'eq', 'value': 'critical'},
                                       {'field': 'assignee_id', 'operator': 'empty'}]},
    ]}
    assert get(client, BASE + '/workbench', query_string={'advanced_filter': json.dumps(advanced)})['total'] == 1
    assert get(client, BASE + '/workbench?current_owner_id=2')['total'] == 1


@pytest.mark.parametrize('query', ['page=0', 'per_page=101', 'scope=bad', 'sort_by=bad', 'sort_order=bad',
                                 'status=no', 'group_by=folder_id', 'group_key=x', 'advanced_filter=bad',
                                 'status=open&status=closed', 'unknown=yes'])
def test_invalid_queries_are_client_errors(client, query):
    assert client.get(BASE + '/workbench?' + query).status_code == 400


def test_comments_idempotency_and_permissions(app, client):
    payload = {'content': '第一行\n第二行', 'client_request_id': 'comment-request-1'}
    first = client.post(BASE + '/1/comments', json=payload)
    assert first.status_code == 200, first.json
    assert client.post(BASE + '/1/comments', json=payload).json['data']['id'] == first.json['data']['id']
    assert client.post(BASE + '/1/comments', json={**payload, 'content': 'Different'}).status_code == 409
    assert get(client, BASE + '/1/comments')['total'] == 1
    assert get(client, BASE + '/1/comments')['items'][0]['content'] == payload['content']
    assert client.post(BASE + '/1/comments', json=payload, headers=app.config['HEADERS']['viewer']).status_code == 403
    assert get(client)['revision'] == 1


def test_views_are_persistent_scoped_and_versioned(app, client):
    config = {'scope': 'all', 'status': 'open', 'sort_by': 'priority', 'sort_order': 'asc',
              'group_by': 'status', 'layout': 'board', 'density': 'standard', 'include_terminated': False}
    response = client.post(BASE + '/views', json={'name': '我的待处理', 'visibility': 'personal', 'config': config})
    assert response.status_code == 200, response.json
    view = response.json['data']
    path = BASE + f"/views/{view['id']}"
    assert get(client, path)['config'] == config
    assert get(client, BASE + '/views', headers=app.config['HEADERS']['editor']) == []
    assert client.get(path, headers=app.config['HEADERS']['editor']).status_code == 404
    updated = client.put(path, json={'revision': 1, 'name': '新版', 'visibility': 'project'})
    assert updated.status_code == 200 and updated.json['data']['revision'] == 2
    shared = get(client, BASE + '/views', headers=app.config['HEADERS']['viewer'])[0]
    assert not shared['can_edit']
    assert client.put(path, json={'revision': 2, 'name': 'Blocked'}, headers=app.config['HEADERS']['editor']).status_code == 403
    assert client.put(path, json={'revision': 1, 'name': 'Stale'}).status_code == 409
    assert client.delete(path + '?revision=2').status_code == 200
    assert get(client, BASE + '/views') == []


def test_view_validation_and_readonly_personal_views(app, client):
    headers = app.config['HEADERS']['viewer']
    assert client.post(BASE + '/views', json={'name': 'Mine'}, headers=headers).status_code == 200
    assert client.post(BASE + '/views', json={'name': 'Shared', 'visibility': 'project'}, headers=headers).status_code == 403
    for config in [{'page': 1}, {'status': 'bad'}, {'layout': 'unknown'}, {'row_height': 500}, {'columns': ['unknown']}]:
        assert client.post(BASE + '/views', json={'name': 'Bad', 'config': config}).status_code == 400


@pytest.mark.parametrize('condition', [
    {'field': [], 'operator': 'eq', 'value': 'x'},
    {'field': 'title', 'operator': {}, 'value': 'x'},
    {'logic': [], 'conditions': [{'field': 'title', 'operator': 'eq', 'value': 'x'}]},
    {'logic': 'and', 'conditions': []},
])
def test_malformed_advanced_conditions_return_client_errors(client, condition):
    response = client.get(BASE + '/workbench', query_string={'advanced_filter': json.dumps(condition)})
    assert response.status_code == 400


def test_text_group_keys_distinguish_literal_none_from_empty_and_merge_empty_values(app, client):
    with app.app_context():
        db.session.get(Bug, 1).category = 'none'
        db.session.get(Bug, 2).category = ''
        db.session.add(Bug(id=5, title='Empty classification', project_id=1, reporter_id=1, category=None))
        db.session.commit()
    groups = get(client, BASE + '/workbench?group_by=category')['stats']['groups']
    assert groups == [{'key': 'none', 'label': '未设置', 'count': 2}, {'key': 'value:none', 'label': 'none', 'count': 1}]
    literal = get(client, BASE + '/workbench?group_by=category&group_key=value:none')
    assert [row['id'] for row in literal['items']] == [1]
    empty = get(client, BASE + '/workbench?group_by=category&group_key=none')
    assert {row['id'] for row in empty['items']} == {2, 5}


def test_mysql_text_byte_limits_are_validated_before_persistence(client):
    response = client.post(BASE, json={'title': 'Emoji response', 'steps_to_reproduce': '🧪' * 16384})
    assert response.status_code == 400 and response.json['field'] == 'steps_to_reproduce'
    response = client.post(BASE, json={'title': 'Within storage limit', 'steps_to_reproduce': '🧪' * 16383})
    assert response.status_code == 200
    payload = {'client_request_id': 'comment-byte-limit', 'content': '🧪' * 16384}
    response = client.post(BASE + '/1/comments', json=payload)
    assert response.status_code == 400 and response.json['field'] == 'content'
    assert get(client, BASE + '/1/comments')['total'] == 0


def test_invalid_unicode_is_a_client_error_in_content_and_filters(client):
    assert client.post(BASE, json={'title': '\ud800'}).status_code == 400
    condition = {'field': 'title', 'operator': 'eq', 'value': '\ud800'}
    assert client.get(BASE + '/workbench', query_string={'advanced_filter': json.dumps(condition)}).status_code == 400


def test_another_manager_cannot_hide_an_owners_shared_view(app, client):
    view = client.post(BASE + '/views', json={'name': 'Shared', 'visibility': 'project'}).json['data']
    with app.app_context():
        ProjectMember.query.filter_by(project_id=1, user_id=2).one().role_id = 1
        db.session.commit()
    response = client.put(BASE + f"/views/{view['id']}", json={'revision': view['revision'], 'visibility': 'personal'},
                          headers=app.config['HEADERS']['editor'])
    assert response.status_code == 403
    assert get(client, BASE + f"/views/{view['id']}")['visibility'] == 'project'


def test_bug_update_schema_has_no_create_defaults():
    from app.schemas.bug import BugUpdateSchema, BugCreateSchema
    assert BugUpdateSchema().load({'revision': 1, 'title': 'Renamed'}) == {'revision': 1, 'title': 'Renamed'}
    assert 'folder_id' not in BugCreateSchema().fields


def test_create_retry_cannot_return_a_different_bug_reusing_deleted_id(app, client):
    payload = {'title': 'Original', 'client_request_id': 'creation-id-reuse'}
    original = client.post(BASE, json=payload).json['data']
    identifier = original['id']
    assert client.delete(BASE + f"/{identifier}?revision={original['revision']}").status_code == 200
    with app.app_context():
        db.session.add(Bug(id=identifier, project_id=1, reporter_id=1, title='Unrelated replacement'))
        db.session.commit()
    replay = client.post(BASE, json=payload)
    assert replay.status_code == 410
    assert get(client, BASE + f'/{identifier}')['title'] == 'Unrelated replacement'


@pytest.mark.parametrize('status', [None, 'done', 'pending', {}, [], True])
def test_invalid_lifecycle_values_do_not_mutate_existing_bug(client, status):
    response = client.put(BASE + '/1', json={'revision': 1, 'status': status})
    assert response.status_code == 400
    assert get(client)['revision'] == 1 and get(client)['status'] == 'open'


def test_excessively_nested_json_filter_is_a_client_error(client):
    raw = '[' * 1200 + '1' + ']' * 1200
    response = client.get(BASE + '/workbench', query_string={'advanced_filter': raw})
    assert response.status_code == 400


def test_activity_search_matches_chinese_and_escaped_json_content(client):
    put(client, title='修复登录时的 "失败" 提示')
    for keyword in ['登录', '"失败"']:
        activity = get(client, BASE + '/1/activities', query_string={'keyword': keyword})
        assert activity['total'] == 1
        assert activity['items'][0]['changes'][0]['field'] == 'title'
