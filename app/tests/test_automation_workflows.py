"""Real SQLite transactions exercise workflow ownership, trees and snapshots."""
from copy import deepcopy
import pytest
from sqlalchemy import text, inspect
from app.tests.test_automation_workspace import workspace
from app.tests.test_api_cases import app, client_for
from app.models.base import db
from app.models.automation import AutomationTask, AutomationTaskCase
from app.models.case import TestCase as Case
from app.services import automation_plans as plans, api_engine_host as host
from app.migrations.automation_steps_migration import migrate_automation_steps_schema

BASE = '/api/projects/1/automations/1'
REQUEST = {'method': 'GET', 'url': 'https://example.test/health',
           'assertions': [{'type': 'status_code', 'config': {'expected': 200}}]}


@pytest.fixture
def flows(workspace):
    workspace.config['API_ENGINE_PROJECT_POLICIES'] = {'1': {
        'database_connections': {'reports': {'name': 'Reports', 'url': 'sqlite:///private-secret.db', 'read_only': True}}}}
    with workspace.app_context():
        db.session.add_all([
            AutomationTask(id=10, project_id=1, name='Reusable', task_no='AT-1-0010'),
            AutomationTask(id=11, project_id=2, name='Private flow', task_no='AT-2-0011'),
            AutomationTask(id=12, project_id=1, name='Inactive flow', task_no='AT-1-0012', status=0),
        ])
        db.session.commit()
    return workspace


def create(client, headers, kind, config=None, **extra):
    result = client.post(BASE + '/steps', json={'step_type': kind, 'config': config or {}, **extra}, headers=headers)
    assert result.status_code == 201, result.json
    return result.json['data']


@pytest.mark.parametrize('kind,config', [
    ('http', {'request': REQUEST}), ('group', {}),
    ('if', {'left': '{{status}}', 'operator': 'eq', 'right': 'ok'}),
    ('for', {'count': 2, 'index_variable': 'i'}),
    ('foreach', {'items': [1, 2], 'item_variable': 'item', 'index_variable': 'i'}),
    ('script', {'script': {'enabled': True, 'language': 'python', 'code': 'ctx.variables.set("ready", True)'}}),
    ('database', {'connection_id': 'reports', 'sql': 'SELECT :id', 'params': {'id': 1}, 'output_variable': 'rows'}),
    ('wait', {'seconds': 0}), ('scenario', {'task_id': 10}),
])
def test_create_and_edit_all_supported_nodes(flows, kind, config):
    client, headers = client_for(flows)
    row = create(client, headers, kind, config)
    assert row['step_type'] == kind and row['branch'] == 'children' and row['parent_id'] is None
    assert row['ref']['kind'] == kind
    if kind == 'scenario':
        assert row['name'] == 'Reusable'
    changed = client.patch(BASE + f"/cases/{row['id']}", json={
        'step_type': kind, 'name': 'Named step', 'config': row['config'], 'enabled': False}, headers=headers)
    assert changed.status_code == 200, changed.json
    assert changed.json['data']['name'] == 'Named step'
    assert changed.json['data']['enabled'] is False
    fetched = client.get(BASE + '/cases', headers=headers).json['data']
    assert fetched[0]['step_type'] == kind
    assert 'private-secret.db' not in str(fetched)


def test_nested_import_reparent_and_cascade_delete_preserve_other_roots(flows):
    client, headers = client_for(flows)
    parent = create(client, headers, 'if', {'left': 1, 'operator': 'eq', 'right': 1})
    nested = create(client, headers, 'group', parent_id=parent['id'], branch='else')
    imported = client.post(BASE + '/cases', json={'items': [{'kind': 'api', 'id': 1}, {'kind': 'case', 'id': 1}],
        'parent_id': nested['id']}, headers=headers)
    assert imported.status_code == 200
    assert all(row['parent_id'] == nested['id'] for row in imported.json['data'])
    wait = create(client, headers, 'wait', {'seconds': 0})
    moved = client.patch(BASE + f"/cases/{nested['id']}", json={'parent_id': parent['id'], 'branch': 'children'}, headers=headers)
    assert moved.status_code == 200
    result = client.delete(BASE + f"/cases/{parent['id']}", headers=headers)
    assert result.status_code == 200
    assert [row['id'] for row in client.get(BASE + '/cases', headers=headers).json['data']] == [wait['id']]


def test_parent_cycles_cross_task_and_invalid_branches_never_mutate(flows):
    client, headers = client_for(flows)
    group = create(client, headers, 'group')
    child = create(client, headers, 'group', parent_id=group['id'])
    leaf = create(client, headers, 'wait', {'seconds': 0})
    with flows.app_context():
        foreign_parent = plans.create_step(db.session.get(AutomationTask, 10), {'step_type': 'group', 'config': {}})
        db.session.commit()
        foreign_id = foreign_parent.id
    for changes in ({'parent_id': child['id']}, {'parent_id': foreign_id}, {'parent_id': leaf['id']},
                    {'branch': 'else'}, {'step_type': 'http'}, {'enabled': 'false'}):
        response = client.patch(BASE + f"/cases/{group['id']}", json={'name': 'Must not persist', **changes}, headers=headers)
        assert response.status_code == 422, response.json
    assert client.post(BASE + '/steps', json={'step_type': 'wait', 'config': {'seconds': 0}, 'parent_id': child['id'], 'branch': 'else'}, headers=headers).status_code == 422
    with flows.app_context():
        original = db.session.get(AutomationTaskCase, group['id'])
        assert original.name is None and original.parent_id is None


@pytest.mark.parametrize('kind,config', [
    ('http', {'request': {'method': 'GET'}}), ('http', {'request': {**REQUEST, 'api_id': 2}}),
    ('for', {'count': True}), ('for', {'count': -1}), ('for', {'count': 1.5}),
    ('foreach', {'items': 'not a variable', 'item_variable': 'item'}),
    ('foreach', {'items': [], 'item_variable': 'same', 'index_variable': 'same'}),
    ('wait', {'seconds': 'Infinity'}), ('if', {'left': 1, 'operator': 'eval', 'right': 1}),
    ('script', {'script': {'code': 'import os'}}), ('database', {'connection_id': 'unknown', 'sql': 'SELECT 1'}),
    ('scenario', {'task_id': 11}), ('scenario', {'task_id': 12}), ('scenario', {'task_id': 1}),
])
def test_invalid_config_and_foreign_sources_are_rejected(flows, kind, config):
    client, headers = client_for(flows)
    response = client.post(BASE + '/steps', json={'step_type': kind, 'config': config}, headers=headers)
    assert response.status_code == 422, response.json
    with flows.app_context():
        assert plans.ordered_steps(1) == []


def test_read_only_user_cannot_create_or_import(flows):
    client, headers = client_for(flows, 2)
    assert client.post(BASE + '/steps', json={'step_type': 'group', 'config': {}}, headers=headers).status_code == 403
    assert client.post(BASE + '/steps/import-scenario', json={'source_task_id': 10}, headers=headers).status_code == 403


def test_selector_scopes_scenarios_hides_credentials_and_excludes_debug_cases(flows):
    client, headers = client_for(flows)
    result = client.get('/api/projects/1/automations/sources?kind=scenario&exclude_task_id=1', headers=headers)
    assert [row['id'] for row in result.json['data']] == [10]
    assert set(result.json['data'][0]) == {'id', 'kind', 'name', 'description', 'task_no'}
    result = client.get('/api/projects/1/automations/database-connections', headers=headers)
    assert result.json['data'] == [{'id': 'reports', 'name': 'Reports'}]
    with flows.app_context():
        db.session.add(Case(id=9, project_id=1, name='Standalone debug', url='/debug'))
        db.session.commit()
    choices = client.get('/api/projects/1/automations/sources?kind=case', headers=headers).json['data']
    assert [row['id'] for row in choices] == [1]
    assert client.post(BASE + '/cases', json={'items': [{'kind': 'case', 'id': 9}]}, headers=headers).status_code == 422


def test_workflow_compilation_keeps_branches_and_effective_enablement(flows):
    with flows.app_context():
        task = db.session.get(AutomationTask, 1)
        group = plans.create_step(task, {'step_type': 'group', 'config': {}, 'enabled': False})
        condition = plans.create_step(task, {'step_type': 'if', 'config': {'left': True, 'operator': 'truthy'}})
        db.session.flush()
        disabled = plans.import_steps(task, [{'kind': 'api', 'id': 1}], parent_id=group.id)[0]
        primary = plans.import_steps(task, [{'kind': 'api', 'id': 1}], parent_id=condition.id)[0]
        alternate = plans.create_step(task, {'step_type': 'http', 'config': {'request': REQUEST}, 'parent_id': condition.id, 'branch': 'else'})
        db.session.commit()
        plan = plans.build_plan(task)
        assert plan['source']['planned_steps'] is None
        assert len(plan['workflow']) == 1
        node = plan['workflow'][0]
        assert node['type'] == 'if'
        assert node['children'][0]['config']['request_id'] == f'task-{primary.id}'
        assert node['else_children'][0]['config']['request_id'] == f'task-{alternate.id}'
        evidence = next(row for row in plan['source']['steps'] if row['id'] == disabled.id)
        assert evidence['enabled'] is True and evidence['effective_enabled'] is False
        assert evidence['parent_step_id'] == f'task-{group.id}'
        assert len(plan['requests']) == 2


def test_reference_freezes_current_children_with_unique_ids_and_rejects_cycles(flows):
    with flows.app_context():
        target, reusable = db.session.get(AutomationTask, 1), db.session.get(AutomationTask, 10)
        child = plans.create_step(reusable, {'step_type': 'http', 'config': {'request': REQUEST}})
        db.session.flush()
        references = [plans.create_step(target, {'step_type': 'scenario', 'config': {'task_id': 10}}) for _ in range(2)]
        db.session.commit()
        frozen = plans.build_plan(target)
        assert [r['step_id'] for r in frozen['requests']] == [f'task-{r.id}/task-{child.id}' for r in references]
        changed = deepcopy(child.config)
        changed['request']['url'] = 'https://example.test/new'
        child.config = changed
        db.session.commit()
        assert frozen['requests'][0]['url'] == REQUEST['url']
        assert plans.build_plan(target)['requests'][0]['url'].endswith('/new')
        with pytest.raises(host.HostError, match='循环'):
            plans.create_step(reusable, {'step_type': 'scenario', 'config': {'task_id': 1}})
        db.session.commit()
        assert len(plans.ordered_steps(10)) == 1


def test_import_scenario_deep_copies_tree_and_rejects_cross_project(flows):
    with flows.app_context():
        reusable = db.session.get(AutomationTask, 10)
        group = plans.create_step(reusable, {'step_type': 'group', 'name': 'Source group', 'config': {}})
        db.session.flush()
        child = plans.create_step(reusable, {'step_type': 'http', 'config': {'request': REQUEST}, 'parent_id': group.id, 'enabled': False})
        db.session.commit()
        source_ids = {group.id, child.id}
    client, headers = client_for(flows)
    parent = create(client, headers, 'if', {'left': 1, 'operator': 'eq', 'right': 1})
    response = client.post(BASE + '/steps/import-scenario', json={'source_task_id': 10, 'parent_id': parent['id'], 'branch': 'else'}, headers=headers)
    assert response.status_code == 201, response.json
    clone_group, clone_child = response.json['data']
    assert clone_group['parent_id'] == parent['id'] and clone_group['branch'] == 'else'
    assert clone_child['parent_id'] == clone_group['id'] and clone_child['enabled'] is False
    assert not source_ids & {clone_group['id'], clone_child['id']}
    client.patch(BASE + f"/cases/{clone_group['id']}", json={'name': 'Changed clone'}, headers=headers)
    with flows.app_context():
        assert db.session.get(AutomationTaskCase, group.id).name == 'Source group'
    assert client.post(BASE + '/steps/import-scenario', json={'source_task_id': 11}, headers=headers).status_code == 422


def test_depth_rejection_happens_before_copying_any_row(flows):
    with flows.app_context():
        target, reusable = db.session.get(AutomationTask, 1), db.session.get(AutomationTask, 10)
        source_parent = plans.create_step(reusable, {'step_type': 'group', 'config': {}})
        db.session.flush()
        plans.create_step(reusable, {'step_type': 'wait', 'config': {'seconds': 0}, 'parent_id': source_parent.id})
        parent_id = None
        for _ in range(plans.MAX_DEPTH - 1):
            row = plans.create_step(target, {'step_type': 'group', 'config': {}, 'parent_id': parent_id})
            db.session.flush()
            parent_id = row.id
        db.session.commit()
        with pytest.raises(host.HostError, match='层级'):
            plans.import_scenario(target, 10, parent_id)
        db.session.commit()
        assert len(plans.ordered_steps(1)) == plans.MAX_DEPTH - 1


def test_additive_workflow_migration_preserves_legacy_disabled_associations(flows):
    with flows.app_context():
        row = plans.import_steps(db.session.get(AutomationTask, 1), [{'kind': 'api', 'id': 1}])[0]
        row.enabled = False
        db.session.commit()
        row_id = row.id
        db.session.remove()
        with db.engine.begin() as connection:
            connection.execute(text('DROP INDEX ix_automation_task_cases_parent_id'))
            for field in ('step_type', 'name', 'config', 'parent_id', 'branch'):
                connection.execute(text(f'ALTER TABLE automation_task_cases DROP COLUMN {field}'))
        migrate_automation_steps_schema()
        migrate_automation_steps_schema()
        columns = {column['name'] for column in inspect(db.engine).get_columns('automation_task_cases')}
        assert {'step_type', 'name', 'config', 'parent_id', 'branch'} <= columns
        restored = db.session.get(AutomationTaskCase, row_id)
        assert restored.enabled is False and restored.api_id == 1
        assert restored.step_type is None and restored.branch == 'children' and restored.parent_id is None


def test_compiled_nested_scenario_runs_through_host_with_frozen_http_and_shared_script_outputs(flows):
    from app.engine.api_engine import ApiEngine
    from app.models.api import Api
    from tests.api_engine.unit.test_core_execution import FakeTransport
    flows.config['API_ENGINE_PROJECT_POLICIES']['1']['allowed_methods'] = ['GET', 'POST']
    with flows.app_context():
        target, reusable = db.session.get(AutomationTask, 1), db.session.get(AutomationTask, 10)
        target.interval_seconds = 0
        db.session.get(Api, 1).assertions = [{'type': 'status_code', 'config': {'expected': 200}}]
        source = plans.import_steps(reusable, [{'kind': 'api', 'id': 1}])[0]
        plans.create_step(target, {'step_type': 'script', 'config': {'script': {'enabled': True, 'language': 'python',
            'code': 'ctx.variables.set("ready", True)\nctx.variables.set("items", ["one", "two"])'}}})
        group = plans.create_step(target, {'step_type': 'group', 'config': {}})
        db.session.flush()
        condition = plans.create_step(target, {'step_type': 'if', 'config': {'left': '{{ready}}', 'operator': 'truthy'}, 'parent_id': group.id})
        db.session.flush()
        loop = plans.create_step(target, {'step_type': 'for', 'config': {'count': 2, 'index_variable': 'outer'}, 'parent_id': condition.id})
        db.session.flush()
        each = plans.create_step(target, {'step_type': 'foreach', 'config': {'items': '{{items}}', 'item_variable': 'item', 'index_variable': 'position'}, 'parent_id': loop.id})
        db.session.flush()
        plans.create_step(target, {'step_type': 'http', 'parent_id': each.id, 'config': {'request': {
            **REQUEST, 'url': 'https://example.test/items/{{item}}', 'body': {'outer': '{{outer}}', 'position': '{{position}}'}}}})
        plans.create_step(target, {'step_type': 'http', 'parent_id': condition.id, 'branch': 'else',
            'config': {'request': {**REQUEST, 'url': 'https://example.test/never'}}})
        referenced = plans.create_step(target, {'step_type': 'scenario', 'config': {'task_id': reusable.id}})
        plans.create_step(target, {'step_type': 'script', 'config': {'script': {'enabled': True, 'language': 'python',
            'code': 'ctx.assert_equal(ctx.variables.get("ready"), True)'}}})
        db.session.commit()
        payload = plans.build_plan(target)
        assert host.inspect_spec(payload, 1)['valid'] is True
        envelope = host.prepare(payload, 1)
        db.session.get(Api, 1).path = '/edited-after-freeze'
        db.session.commit()
        transport = FakeTransport()
        result = ApiEngine(http_client=transport, default_reporters=[]).run(envelope['payload'], context=host.context_for(envelope))
        assert result.gate == 'passed', result.to_dict()
        assert [request.url for request in transport.sent] == [
            'https://example.test/items/one', 'https://example.test/items/two',
            'https://example.test/items/one', 'https://example.test/items/two', 'https://example.test/orders']
        assert [request.body for request in transport.sent[:4]] == [
            {'outer': 0, 'position': 0}, {'outer': 0, 'position': 1},
            {'outer': 1, 'position': 0}, {'outer': 1, 'position': 1}]
        assert any(step.step_id == f'task-{referenced.id}/task-{source.id}' for step in result.steps)
        assert len({step.instance_id for step in result.steps}) == len(result.steps)
        assert any(step.reason == 'condition_not_met' for step in result.steps)


def test_database_crud_plan_and_host_execute_only_against_explicit_temporary_connection(flows, tmp_path):
    import sqlite3
    from app.engine.api_engine import ApiEngine
    path = tmp_path / 'workflow-data.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE sample (id INTEGER, value TEXT)')
        connection.execute('INSERT INTO sample VALUES (1, ?)', ('expected',))
    flows.config['API_ENGINE_PROJECT_POLICIES']['1']['database_connections']['reports']['url'] = f'sqlite:///{path}'
    client, headers = client_for(flows)
    create(client, headers, 'wait', {'seconds': 0})
    create(client, headers, 'database', {'connection_id': 'reports', 'sql': 'SELECT value FROM sample WHERE id = :id', 'params': {'id': 1}, 'output_variable': 'query'})
    create(client, headers, 'script', {'script': {'enabled': True, 'language': 'python',
        'code': 'ctx.assert_equal(ctx.variables.get("query")["rows"][0]["value"], "expected")'}})
    for sql in ('DELETE FROM sample', 'SELECT 1; DELETE FROM sample', 'DROP TABLE sample'):
        response = client.post(BASE + '/steps', json={'step_type': 'database', 'config': {'connection_id': 'reports', 'sql': sql}}, headers=headers)
        assert response.status_code == 422
    with flows.app_context():
        payload = plans.build_plan(db.session.get(AutomationTask, 1))
        inspection = host.inspect_spec(payload, 1)
        assert inspection['valid'] is True, inspection
        envelope = host.prepare(payload, 1)
        result = ApiEngine(default_reporters=[]).run(envelope['payload'], context=host.context_for(envelope))
        assert result.gate == 'passed', result.to_dict()
        assert [step.step_type for step in result.steps] == ['wait', 'database', 'script']
        assert 'workflow-data.sqlite' not in str(result.to_dict())
