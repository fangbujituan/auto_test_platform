"""Workflow host integration: frozen origins, credential redaction and recovery."""
import json

from app.models.base import db
from app.models.automation import AutomationTask, AutomationTaskCase
from app.models.api_engine_run import ApiEngineAttempt, ApiEngineStep
from app.services import api_engine_host as host
from tests.api_engine.platform.test_host import app, spec


def test_saved_inline_origins_are_project_scoped_and_explicit_policy_wins(app):
    with app.app_context():
        db.session.add_all([
            AutomationTask(id=51, project_id=1, name='One', task_no='AT-1-0051'),
            AutomationTask(id=52, project_id=2, name='Two', task_no='AT-2-0052'),
        ])
        db.session.flush()
        db.session.add_all([
            AutomationTaskCase(task_id=51, step_type='http', config={'request': {'url': 'https://inline.example.test/one'}}),
            AutomationTaskCase(task_id=52, step_type='http', config={'request': {'url': 'https://foreign.example.test/two'}}),
        ])
        db.session.commit()
        app.config['API_ENGINE_PROJECT_POLICIES'] = {}
        origins = host.prepare(spec(), 1)['policy']['allowed_origins']
        assert 'https://inline.example.test' in origins
        assert 'https://foreign.example.test' not in origins
        app.config['API_ENGINE_PROJECT_POLICIES'] = {'1': {'allowed_origins': ['https://only.example.test']}}
        assert host.prepare(spec(), 1)['policy']['allowed_origins'] == ['https://only.example.test']


def test_database_password_and_url_are_redacted_without_exposing_policy(app):
    with app.app_context():
        url = 'mysql+pymysql://tester:workflow-test-secret@db.example.test/test'
        app.config['API_ENGINE_PROJECT_POLICIES']['1']['database_connections'] = {'warehouse': {'url': url}}
        envelope = host.prepare(spec(), 1)
        assert envelope['policy']['database_connections']['warehouse']['url'] == url
        public = host.context_for(envelope).redactor.sanitize({'error': f'failed {url}: workflow-test-secret'})
        assert 'workflow-test-secret' not in json.dumps(public)
        assert url not in json.dumps(public)


def test_recovery_keeps_dynamic_instances_and_does_not_invent_flat_steps(app):
    with app.app_context():
        payload = spec()
        payload['workflow'] = [{'id': 'loop', 'type': 'for', 'config': {'count': 3, 'index_variable': 'index'},
                                'children': [{'id': 'first', 'type': 'request', 'config': {'request_id': 'first'}}]}]
        record, _ = host.submit(payload, project_id=1, actor_key='user:1', idempotency_key='workflow-recovery')
        for index in range(2):
            identity = f'first/default/0/default/loop-{index}'
            db.session.add(ApiEngineStep(run_id=record.run_id, instance_id=identity, position=index, payload={
                'instance_id': identity, 'step_id': 'first', 'name': 'Observed request', 'status': 'passed',
                'role': 'main', 'workflow_path': ['loop', str(index)], 'assertions': []}))
        identity = 'first/default/0/default/loop-2'
        db.session.add(ApiEngineAttempt(run_id=record.run_id, instance_id=identity, attempt_id=identity + '/1', state='started', payload={
            'instance_id': identity, 'step_id': 'first', 'role': 'main', 'status': 'started'}))
        db.session.commit()
        value = host._interrupted_result(record, 'interrupted', 'outcome_unknown')
        assert len(value['steps']) == 3
        assert [row['status'] for row in value['steps']] == ['passed', 'passed', 'cancelled']
        assert all('loop-' in row['instance_id'] for row in value['steps'])
        assert value['verdict'] == 'incomplete' and value['outcome_unknown'] is True
