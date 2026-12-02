"""Automation boundaries use real transactions, with no business network IO."""
from types import SimpleNamespace
import pytest
from app.tests.test_api_cases import app, client_for
from app.models.base import db
from app.models.automation import AutomationTask, AutomationTaskCase
from app.models.api import Api
from app.models.case import TestCase as Case
from app.models.role import Role, Permission
from app.models.api_engine_run import ApiEngineRun
from app.routes.automation import automation_blp
from app.routes.api_engine import host_error
from app.services import automation_plans as plans, api_engine_host as host
from app.migrations.automation_steps_migration import migrate_automation_steps_schema


@pytest.fixture
def workspace(app):
    # Existing test fixture creates a real SQLite schema and two isolated projects.
    app.extensions['flask-smorest']['apis']['']['ext_obj'].register_blueprint(automation_blp)
    app.register_error_handler(host.HostError, host_error)
    app.extensions['automation_scheduler'] = SimpleNamespace(scheduler=SimpleNamespace(timezone='Asia/Shanghai'))
    with app.app_context():
        owner = db.session.get(Role, 1)
        owner.permissions.extend([Permission(name=f'automation:{a}', resource='automation', action=a)
                                  for a in ('read', 'update', 'execute')])
        db.session.add(AutomationTask(id=1, project_id=1, name='Flow', task_no='AT-1-0001', interval_seconds=1))
        db.session.add(Case(id=1, project_id=1, api_id=1, name='Variant', url='', request_overrides={}))
        db.session.commit()
    return app


def test_atomic_replacement_and_foreign_source(workspace):
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        original = plans.import_steps(task, [{'kind': 'api', 'id': 1}])[0]
        db.session.commit()
        original_id = original.id
        with pytest.raises(host.HostError):
            plans.import_steps(task, [{'kind': 'api', 'id': 3}, {'kind': 'api', 'id': 2}], False)
        # Even a later commit cannot accidentally persist a partially validated batch.
        db.session.commit()
        assert [r.id for r in plans.ordered_steps(1)] == [original_id]


def test_duplicate_sources_stable_identity_and_disabled_snapshot(workspace):
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        rows = plans.import_steps(task, [{'kind': 'api', 'id': 1}, {'kind': 'api', 'id': 1}, {'kind': 'case', 'id': 1}])
        db.session.commit()
        before = plans.build_plan(task)
        assert len({r['step_id'] for r in before['requests']}) == 3
        rows[1].enabled = False
        plans.reorder_steps(task, [{'id': row.id, 'sort_order': 3-i} for i, row in enumerate(rows)])
        db.session.commit()
        after = plans.build_plan(task)
        assert [r['step_id'] for r in after['requests']] == [before['requests'][2]['step_id'], before['requests'][0]['step_id']]
        assert after['requests'][-1]['delay_ms'] == 0
        assert after['requests'][0]['delay_ms'] == 1000
        assert len(after['source']['steps']) == 3
        assert after['mode'] == 'verify'


@pytest.mark.parametrize('order', [[{'id': 999, 'sort_order': 1}], [], [{'id': 1, 'sort_order': 0}]])
def test_invalid_reorder_changes_nothing(workspace, order):
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        plans.import_steps(task, [{'kind': 'api', 'id': 1}])
        db.session.commit()
        with pytest.raises(host.HostError): plans.reorder_steps(task, order)
        db.session.commit()
        assert plans.ordered_steps(1)[0].sort_order == 1


def test_disabled_and_inactive_sources(workspace):
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        row = plans.import_steps(task, [{'kind': 'case', 'id': 1}])[0]
        db.session.commit()
        db.session.get(Api, 1).status = 0
        with pytest.raises(host.HostError): plans.build_plan(task)
        row.enabled = False
        with pytest.raises(host.HostError, match='至少'): plans.build_plan(task)


def test_sources_are_scoped_paginated_summaries(workspace):
    client, headers = client_for(workspace)
    response = client.get('/api/projects/1/automations/sources?kind=case&per_page=1', headers=headers)
    assert response.status_code == 200
    item = response.json['data'][0]
    assert item['name'] == 'Variant' and item['method'] == 'POST'
    assert 'headers' not in item and 'body' not in item
    assert client.get('/api/projects/2/automations/sources', headers=headers).status_code == 403


def test_preflight_never_submits_or_transports(workspace, monkeypatch):
    from app.engine.api_engine import ApiEngine
    monkeypatch.setattr(host, 'submit', lambda *a, **k: pytest.fail('preflight must not submit'))
    monkeypatch.setattr(ApiEngine, 'run', lambda *a, **k: pytest.fail('preflight must not run'))
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        plans.import_steps(task, [{'kind': 'api', 'id': 1}])
        db.session.commit()
    client, headers = client_for(workspace)
    response = client.post('/api/projects/1/automations/1/validate', json={}, headers=headers)
    assert response.status_code == 200
    assert isinstance(response.json['data']['valid'], bool)
    with workspace.app_context(): assert ApiEngineRun.query.count() == 0


def test_steps_patch_requires_permission_and_boolean(workspace):
    with workspace.app_context():
        plans.import_steps(db.session.get(AutomationTask, 1), [{'kind': 'api', 'id': 1}])
        db.session.commit()
        row_id = plans.ordered_steps(1)[0].id
    path = f'/api/projects/1/automations/1/cases/{row_id}'
    client, headers = client_for(workspace)
    assert client.patch(path, json={'enabled': 'false'}, headers=headers).status_code == 422
    assert client.patch(path, json={'enabled': False}, headers=headers).json['data']['enabled'] is False
    viewer, viewer_headers = client_for(workspace, 2)
    assert viewer.patch(path, json={'enabled': True}, headers=viewer_headers).status_code == 403


def test_migration_is_repeatable(workspace):
    from sqlalchemy import text
    with workspace.app_context():
        plans.import_steps(db.session.get(AutomationTask, 1), [{'kind': 'api', 'id': 1}])
        db.session.commit()
        db.session.remove()
        with db.engine.begin() as connection:
            connection.execute(text('ALTER TABLE automation_task_cases DROP COLUMN enabled'))
        migrate_automation_steps_schema()
        migrate_automation_steps_schema()
        assert plans.ordered_steps(1)[0].enabled is True


@pytest.mark.parametrize('field,value', [('loop_count', True), ('loop_count', 1.5), ('interval_seconds', 'Infinity'), ('trigger_type', 'invalid'), ('status', False)])
def test_invalid_configuration_rejected(workspace, field, value):
    client, headers = client_for(workspace)
    response = client.put('/api/projects/1/automations/1', json={field: value}, headers=headers)
    assert response.status_code in (400, 422)


def test_frozen_snapshot_redaction_overlap_and_environment_scope(workspace):
    from cryptography.fernet import Fernet
    from app.models.api_engine_run import ApiEngineHostState
    from app.models.env_variable import Environment
    workspace.config.update(API_ENGINE_V2_ENABLED=True, API_ENGINE_STORAGE_KEY=Fernet.generate_key().decode(),
                            API_ENGINE_DOMAIN='automation-test', API_ENGINE_PROJECT_POLICIES={'1': {'allowed_methods': ['POST']}})
    with workspace.app_context():
        db.session.add(ApiEngineHostState(domain='automation-test', inflight=0, running=0))
        db.session.add(Environment(id=99, project_id=2, name='Foreign'))
        task = db.session.get(AutomationTask, 1)
        api = db.session.get(Api, 1)
        api.headers = {'Authorization': 'Bearer automation-secret-value'}
        plans.import_steps(task, [{'kind': 'api', 'id': 1}])
        db.session.commit()
        payload = plans.build_plan(task)
        with pytest.raises(host.HostError, match='环境'):
            host.prepare(payload, 1, 99)
        run, created = host.submit(payload, project_id=1, actor_key='user:1', idempotency_key='first', task_id=1, source=payload['source'])
        run_id = run.run_id
        assert created
        duplicate, created = host.submit(payload, project_id=1, actor_key='user:1', idempotency_key='first', task_id=1)
        assert not created and duplicate.run_id == run_id
        with pytest.raises(host.HostError, match='活动运行'):
            host.submit(payload, project_id=1, actor_key='user:1', idempotency_key='second', task_id=1)
        task = db.session.get(AutomationTask, 1)
        task.name = 'Changed after submission'
        db.session.get(Api, 1).path = '/changed'
        db.session.commit()
    client, headers = client_for(workspace)
    response = client.get(f'/api/projects/1/automations/1/runs/{run_id}/snapshot', headers=headers)
    assert response.status_code == 200
    assert response.json['data']['name'] == 'Flow'
    assert response.json['data']['requests'][0]['url'] == '/orders'
    assert 'automation-secret-value' not in response.get_data(as_text=True)
    assert client.get('/api/projects/1/automations/1/runs/active', headers=headers).json['data'][0]['run_id'] == run_id


def test_detail_uses_effective_case_and_no_tokens_in_list(workspace):
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        task.trigger_type, task.webhook_token = 'webhook', 'private-webhook-token'
        plans.import_steps(task, [{'kind': 'case', 'id': 1}])
        db.session.commit()
    client, headers = client_for(workspace)
    response = client.get('/api/projects/1/automations/1', headers=headers)
    assert response.status_code == 200
    assert response.json['data']['cases'][0]['ref']['method'] == 'POST'
    assert response.json['data']['webhook_token'] == 'private-webhook-token'
    assert 'private-webhook-token' not in client.get('/api/projects/1/automations', headers=headers).get_data(as_text=True)


def test_disabling_cron_removes_job_and_enabling_uses_committed_config(workspace):
    calls = []
    workspace.extensions['automation_scheduler'].remove_job = lambda task_id: calls.append(('remove', task_id))
    workspace.extensions['automation_scheduler'].add_cron_job = lambda task_id, expression: calls.append(('add', task_id, expression))
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        task.trigger_type, task.cron_expression = 'cron', '0 9 * * *'
        db.session.commit()
    client, headers = client_for(workspace)
    assert client.put('/api/projects/1/automations/1', json={'status': 0}, headers=headers).status_code == 200
    assert calls == [('remove', 1)]
    assert client.put('/api/projects/1/automations/1', json={'status': 1}, headers=headers).status_code == 200
    assert calls[-1] == ('add', 1, '0 9 * * *')
    assert client.put('/api/projects/1/automations/1', json={'cron_expression': ''}, headers=headers).status_code == 400


def test_case_picker_searches_effective_inherited_path(workspace):
    client, headers = client_for(workspace)
    response = client.get('/api/projects/1/automations/sources?kind=case&keyword=orders', headers=headers)
    assert response.json['total'] == 1
    with workspace.app_context():
        db.session.get(Case, 1).request_overrides = {'path': '/overridden', 'method': 'PUT'}
        db.session.commit()
    response = client.get('/api/projects/1/automations/sources?kind=case&keyword=overridden', headers=headers)
    assert response.json['data'][0]['method'] == 'PUT'
    assert response.json['data'][0]['path'] == '/overridden'


def test_legacy_adapter_uses_the_same_frozen_verify_plan(workspace, monkeypatch):
    from app.services.automation_executor import AutomationExecutor
    from app.services import automation_executor
    captured = {}
    class AdapterEngine:
        def run_automation_task(self, **kwargs):
            captured.update(kwargs)
            return 'legacy-result'
    monkeypatch.setattr(automation_executor, 'get_api_engine', lambda: AdapterEngine())
    workspace.config['API_ENGINE_PROJECT_POLICIES'] = {'1': {'allowed_methods': ['POST']}}
    with workspace.app_context():
        task = db.session.get(AutomationTask, 1)
        rows = plans.import_steps(task, [{'kind': 'api', 'id': 1}, {'kind': 'api', 'id': 3}])
        db.session.flush()
        rows[1].enabled = False
        db.session.commit()
        assert AutomationExecutor().execute_task(1) == 'legacy-result'
        assert captured['prepared_payload']['mode'] == 'verify'
        assert len(captured['prepared_payload']['requests']) == 1
        assert captured['prepared_context'].project_id == 1


def test_automation_flag_does_not_enable_unrelated_entrypoints(workspace):
    from cryptography.fernet import Fernet
    from app.models.api_engine_run import ApiEngineHostState
    workspace.config.update(AUTOMATION_ENGINE_ENABLED=True, API_ENGINE_V2_ENABLED=False,
                            API_ENGINE_STORAGE_KEY=Fernet.generate_key().decode(), API_ENGINE_DOMAIN='isolated',
                            API_ENGINE_PROJECT_POLICIES={'1': {'allowed_methods': ['POST']}})
    with workspace.app_context():
        db.session.add(ApiEngineHostState(domain='isolated', inflight=0, running=0))
        plans.import_steps(db.session.get(AutomationTask, 1), [{'kind': 'api', 'id': 1}])
        db.session.commit()
        payload = plans.build_plan(db.session.get(AutomationTask, 1))
        assert host.capabilities()['host']['automation_enabled'] is True
        assert host.capabilities()['host']['enabled'] is False
        with pytest.raises(host.HostError, match='尚未启用'):
            host.submit(payload, project_id=1, actor_key='user:1', idempotency_key='generic', source={'type': 'inline'})
        run, created = host.submit(payload, project_id=1, actor_key='user:1', idempotency_key='automation',
                                   task_id=1, source=payload['source'])
        assert created and run.state == 'queued'
