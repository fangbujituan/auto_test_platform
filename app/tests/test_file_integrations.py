"""Business consumers use shared uploads and retain their own validation rules."""
import io
import zipfile

from flask import Flask
from flask_smorest import Api
from openpyxl import Workbook
import pytest

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Permission, Role
from app.models.user import User
from app.models.file_asset import FileAsset, FileReference
from app.routes.files import files_blp
from app.routes.skill_evaluation import skill_evaluation_blp
from app.routes.toolbox import toolbox_blp
from app.tests.auth_helpers import seed_session


@pytest.fixture
def app(tmp_path):
    application = Flask(__name__)
    application.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'integration.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE='File integration', API_VERSION='v1', OPENAPI_VERSION='3.0.3',
        FILE_STORAGE_DIR=str(tmp_path / 'files'), SKILL_EVALUATION_STORAGE_DIR=str(tmp_path / 'skills'))
    db.init_app(application)
    api = Api(application)
    for blueprint in (files_blp, skill_evaluation_blp, toolbox_blp):
        api.register_blueprint(blueprint)
    with application.app_context():
        db.create_all()
        permissions = [Permission(name=f'{resource}:{action}', resource=resource, action=action)
            for resource, action in [('skill_evaluation', 'read'), ('skill_evaluation', 'write'),
                                     ('project', 'read'), ('project', 'update')]]
        role = Role(name='file-author', permissions=permissions)
        db.session.add_all([role, Project(id=1, name='A'), Project(id=2, name='B')])
        db.session.add_all([User(id=1, username='author', password_hash='unused', is_active=1),
                            User(id=2, username='other', password_hash='unused', is_active=1)])
        db.session.flush()
        db.session.add_all([ProjectMember(project_id=1, user_id=1, role_id=role.id),
                            ProjectMember(project_id=2, user_id=1, role_id=role.id)])
        db.session.commit()
    application.config['HEADERS'] = {name: seed_session(application, name) for name in ('author', 'other')}
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client(use_cookies=False)


def skill_zip():
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('SKILL.md', '---\nname: sample\ndescription: A sample skill.\n---\nWrite the report.')
    return output.getvalue()


def excel_bytes():
    output = io.BytesIO()
    book = Workbook()
    book.active.append(['id', 'value'])
    book.active.append([1, 'one'])
    book.save(output)
    book.close()
    return output.getvalue()


def upload(app, client, contents, name, purpose, project=None, actor='author'):
    data = {'file': (io.BytesIO(contents), name), 'purpose': purpose}
    if project is not None:
        data['projectId'] = str(project)
    response = client.post('/api/files', data=data, headers=app.config['HEADERS'][actor])
    assert response.status_code == 201, response.json
    return response.json['data']['id']


def make_skill(app, client):
    response = client.post('/api/skill-evaluation/skills?project_id=1', json={'name': 'sample'}, headers=app.config['HEADERS']['author'])
    assert response.status_code == 201, response.json
    return response.json['data']['id']


def test_skill_consumes_file_id_and_protects_original_archive(app, client):
    original = skill_zip()
    file_id = upload(app, client, original, '技能.zip', 'skill_package', 1)
    skill_id = make_skill(app, client)
    path = f'/api/skill-evaluation/skills/{skill_id}/versions?project_id=1'
    first = client.post(path, json={'fileId': file_id}, headers=app.config['HEADERS']['author'])
    assert first.status_code == 201, first.json
    assert first.json['data']['sourceRef'] == f'file:{file_id}'
    second = client.post(path, json={'fileId': file_id}, headers=app.config['HEADERS']['author'])
    assert second.status_code == 200 and second.json['data']['id'] == first.json['data']['id']
    with app.app_context():
        assert FileReference.query.filter_by(file_id=file_id).count() == 1
        assert db.session.get(FileAsset, file_id).expires_at is None
    denied = client.delete(f'/api/files/{file_id}', headers=app.config['HEADERS']['author'])
    assert denied.status_code == 409
    download = client.get(f'/api/files/{file_id}/download', headers=app.config['HEADERS']['author'])
    assert download.status_code == 200 and download.data == original


@pytest.mark.parametrize('purpose,project', [('skill_package', 2), ('attachment', 1), ('attachment', None)])
def test_skill_rejects_wrong_file_project_or_purpose(app, client, purpose, project):
    file_id = upload(app, client, skill_zip(), 'sample.zip', purpose, project)
    skill_id = make_skill(app, client)
    response = client.post(f'/api/skill-evaluation/skills/{skill_id}/versions?project_id=1',
                           json={'fileId': file_id}, headers=app.config['HEADERS']['author'])
    assert response.status_code == 409, response.json
    expected = 'FILE_PURPOSE_MISMATCH' if project == 1 else 'FILE_SCOPE_MISMATCH'
    assert response.json['reasonCode'] == expected
    with app.app_context():
        assert FileReference.query.count() == 0


def test_legacy_skill_multipart_also_uses_shared_service(app, client):
    skill_id = make_skill(app, client)
    response = client.post(f'/api/skill-evaluation/skills/{skill_id}/versions?project_id=1',
        data={'file': (io.BytesIO(skill_zip()), 'old-client.zip')}, headers=app.config['HEADERS']['author'])
    assert response.status_code == 201, response.json
    with app.app_context():
        assert FileAsset.query.filter_by(purpose='skill_package').count() == 1
        assert FileReference.query.count() == 1


def test_skill_does_not_silently_choose_between_file_and_git(app, client):
    skill_id = make_skill(app, client)
    file_id = upload(app, client, skill_zip(), 'sample.zip', 'skill_package', 1)
    response = client.post(f'/api/skill-evaluation/skills/{skill_id}/versions?project_id=1',
        json={'fileId': file_id, 'source': {'type': 'git', 'url': 'https://github.com/o/r', 'commit': 'a' * 40}},
        headers=app.config['HEADERS']['author'])
    assert response.status_code == 400
    with app.app_context():
        assert FileReference.query.count() == 0


def comparison(file_id=None):
    result = {'sql': "SELECT 1 AS id, 'one' AS value", 'mappings': [
        {'excel_column': 'id', 'db_column': 'id', 'is_key': True},
        {'excel_column': 'value', 'db_column': 'value', 'compare': True}]}
    if file_id:
        result['fileId'] = file_id
    return result


def test_excel_uploaded_once_can_be_compared_repeatedly(app, client):
    file_id = upload(app, client, excel_bytes(), '账单.xlsx', 'excel_compare')
    for _ in range(2):
        response = client.post('/api/toolbox/compare-excel-db', json=comparison(file_id), headers=app.config['HEADERS']['author'])
        assert response.status_code == 200, response.json
        assert response.json['data']['report']['summary']['matched_count'] == 1
        assert response.json['report'] == response.json['data']['report']
    with app.app_context():
        assert FileAsset.query.count() == 1
        assert db.session.get(FileAsset, file_id).expires_at is not None


def test_excel_does_not_accept_another_users_file_or_a_general_attachment(app, client):
    private = upload(app, client, excel_bytes(), 'other.xlsx', 'excel_compare', actor='other')
    attachment = upload(app, client, excel_bytes(), 'generic.xlsx', 'attachment')
    for file_id, status, reason in ((private, 404, 'NOT_FOUND'), (attachment, 409, 'FILE_PURPOSE_MISMATCH')):
        response = client.post('/api/toolbox/compare-excel-db', json=comparison(file_id), headers=app.config['HEADERS']['author'])
        assert response.status_code == status and response.json['reasonCode'] == reason


def test_excel_legacy_multipart_uses_shared_upload_and_preserves_response(app, client):
    import json
    data = comparison()
    data['mappings'] = json.dumps(data['mappings'])
    data['file'] = (io.BytesIO(excel_bytes()), '历史.xlsx')
    response = client.post('/api/toolbox/compare-excel-db', data=data, headers=app.config['HEADERS']['author'])
    assert response.status_code == 200, response.json
    assert response.json['success'] is True
    assert response.json['data']['report']['summary']['matched_count'] == 1
    with app.app_context():
        assert FileAsset.query.filter_by(purpose='excel_compare').count() == 1


def test_missing_excel_reader_has_actionable_failure(app, client, monkeypatch):
    from app.routes.toolbox import ExcelDBComparator
    def unavailable(*args, **kwargs):
        raise ImportError('reader missing')
    monkeypatch.setattr(ExcelDBComparator, 'run_compare', unavailable)
    file_id = upload(app, client, excel_bytes(), 'book.xlsx', 'excel_compare')
    response = client.post('/api/toolbox/compare-excel-db', json=comparison(file_id), headers=app.config['HEADERS']['author'])
    assert response.status_code == 503 and response.json['reasonCode'] == 'EXCEL_READER_UNAVAILABLE'


def test_file_cleanup_cli_defaults_to_preview_and_reports_partial_failure(app, client, monkeypatch, capsys, tmp_path):
    from datetime import timedelta
    from pathlib import Path
    from app.models.file_asset import utcnow
    from app.services import file_maintenance
    file_id = upload(app, client, b'cleanup fixture', 'sample.txt', 'attachment')
    with app.app_context():
        row = db.session.get(FileAsset, file_id)
        row.status, row.trashed_at = 'trashed', utcnow() - timedelta(days=8)
        storage = Path(app.config['FILE_STORAGE_DIR']) / row.storage_key
        db.session.commit()
    monkeypatch.setattr(file_maintenance, 'maintenance_app', lambda: app)
    monkeypatch.setattr('sys.argv', ['file_maintenance'])
    file_maintenance.main()
    assert '"dryRun": true' in capsys.readouterr().out
    assert storage.read_bytes() == b'cleanup fixture'
    target = tmp_path / 'untouchable.txt'
    target.write_text('preserve me')
    storage.unlink()
    storage.symlink_to(target)
    monkeypatch.setattr('sys.argv', ['file_maintenance', '--apply'])
    with pytest.raises(SystemExit) as error:
        file_maintenance.main()
    assert error.value.code == 1
    assert 'FILE_STORAGE_UNSAFE' in capsys.readouterr().out
    assert target.read_text() == 'preserve me'


def test_file_migration_is_additive_and_idempotent(app):
    from app.migrations.file_service_migration import migrate_file_service_schema
    with app.app_context():
        before = {role.id: [p.id for p in role.permissions] for role in Role.query.all()}
        assert migrate_file_service_schema(dry_run=True)['tablesToCreate'] == []
        assert migrate_file_service_schema()['tablesCreated'] == []
        assert before == {role.id: [p.id for p in role.permissions] for role in Role.query.all()}
