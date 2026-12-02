"""Real session/CSRF, isolated SQLite and filesystem file-service acceptance."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import io
from pathlib import Path
import struct
import threading
import zipfile

from flask import Flask
from flask_smorest import Api
import pytest
from werkzeug.datastructures import FileStorage

from app.models.base import db
from app.models.file_asset import FileAsset, FileReference, utcnow
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Permission, Role
from app.models.user import User
from app.routes.files import files_blp
from app.services import file_service as service
from app.services.auth import init_auth
from app.tests.auth_helpers import seed_session


@pytest.fixture
def app(tmp_path):
    application = Flask("file-service-test")
    application.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'files.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Files", API_VERSION="v1", OPENAPI_VERSION="3.0.3",
        FILE_STORAGE_DIR=str(tmp_path / "blobs"), FILE_MAX_UPLOAD_BYTES=50 * service.MIB,
        FILE_TEMP_TTL_HOURS=24, FILE_TRASH_RETENTION_DAYS=7, AUTH_MODE="local", AUTH_COOKIE_SECURE=False)
    db.init_app(application)
    Api(application).register_blueprint(files_blp)
    init_auth(application)
    with application.app_context():
        db.create_all()
        permissions = [Permission(name=f"{resource}:{action}", resource=resource, action=action)
                      for resource, actions in {"project": ("read", "update", "manage_member"),
                                                "skill_evaluation": ("read", "write", "admin")}.items()
                      for action in actions]
        writer = Role(name="file-writer", permissions=[p for p in permissions if p.action in {"read", "update", "write"}])
        viewer = Role(name="file-viewer", permissions=[p for p in permissions if p.name == "project:read"])
        manager = Role(name="file-manager", permissions=permissions)
        db.session.add_all([writer, viewer, manager, Project(id=1, name="One"), Project(id=2, name="Two")])
        users = [User(username=name, password_hash="unused", is_platform_admin=name == "platform")
                 for name in ("alice", "bob", "viewer", "manager", "member", "platform")]
        db.session.add_all(users)
        db.session.flush()
        for user in users:
            if user.username != "platform":
                role = viewer if user.username == "viewer" else manager if user.username == "manager" else writer
                db.session.add(ProjectMember(project_id=2 if user.username == "bob" else 1,
                    user_id=user.id, role_id=role.id))
        db.session.commit()
    application.config["HEADERS"] = {name: seed_session(application, name) for name in
                                      ("alice", "bob", "viewer", "manager", "member", "platform")}
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client(use_cookies=False)


def request(app, client, method, path="", actor="alice", **kwargs):
    return getattr(client, method)("/api/files" + path, headers=app.config["HEADERS"][actor], **kwargs)


def upload(app, client, content=b"hello", name="note.txt", purpose="attachment", project=None, actor="alice"):
    data = {"file": (io.BytesIO(content), name, "application/x-client-lie"), "purpose": purpose}
    if project is not None:
        data["projectId"] = str(project)
    return request(app, client, "post", actor=actor, data=data)


def zipped(files=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in (files or {"SKILL.md": "# Sample skill"}).items():
            archive.writestr(name, content)
    return output.getvalue()


def xlsx():
    from openpyxl import Workbook
    output = io.BytesIO()
    workbook = Workbook()
    workbook.active.append(["name", "value"])
    workbook.active.append(["test", 3])
    workbook.save(output)
    return output.getvalue()


def xls_directory_fixture():
    """Bounded CFB directory fixture; no claim of Excel workbook evaluation."""
    header = bytearray(512)
    header[:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    header[28:30] = b"\xfe\xff"
    struct.pack_into("<H", header, 30, 9)
    struct.pack_into("<I", header, 44, 1)
    struct.pack_into("<I", header, 48, 0)
    struct.pack_into("<I", header, 68, 0xFFFFFFFE)
    struct.pack_into("<109I", header, 76, 2, *([0xFFFFFFFF] * 108))
    first, second = bytearray(512), bytearray(512)
    name = "Workbook\x00".encode("utf-16le")
    second[:len(name)] = name
    struct.pack_into("<H", second, 64, len(name))
    second[66] = 2
    fat = struct.pack("<128I", 1, 0xFFFFFFFE, 0xFFFFFFFD, *([0xFFFFFFFF] * 125))
    return bytes(header + first + second) + fat


def test_sessions_csrf_policy_and_private_isolation(app, client):
    assert client.get("/api/files").status_code == 401
    bad_headers = {k: v for k, v in app.config["HEADERS"]["alice"].items() if k != "X-CSRF-Token"}
    assert client.post("/api/files", headers=bad_headers).status_code == 403
    policy = request(app, client, "get", "/policy").get_json()["data"]
    assert policy["permissions"] == {"read": True, "upload": True}
    assert policy["purposes"]["skill_package"]["maxBytes"] == 50 * service.MIB
    assert request(app, client, "get", "/policy?project_id=999", actor="platform").status_code == 404
    response = upload(app, client, name="测试说明.txt")
    assert response.status_code == 201, response.get_json()
    row = response.get_json()["data"]
    assert len(row["id"]) == 32 and row["projectId"] is None and row["expiresAt"] is None
    assert row["contentType"] == "text/plain" and row["sha256"] == hashlib.sha256(b"hello").hexdigest()
    assert not any(key in row for key in ("storage_key", "storageKey", "path", "owner_id"))
    assert request(app, client, "get").get_json()["total"] == 1
    for actor in ("bob", "platform"):
        assert request(app, client, "get", actor=actor).get_json()["total"] == 0
        assert request(app, client, "get", "/" + row["id"], actor=actor).status_code == 404
        assert request(app, client, "get", "/" + row["id"] + "/download", actor=actor).status_code == 404
    download = request(app, client, "get", "/" + row["id"] + "/download")
    assert download.data == b"hello" and download.headers["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in download.headers["Content-Disposition"] and "no-store" in download.headers["Cache-Control"]


def test_project_rights_are_live_and_skill_permission_is_separate(app, client):
    row = upload(app, client, project=1).get_json()["data"]
    skill = upload(app, client, zipped(), "skill.zip", "skill_package", 1).get_json()["data"]
    assert request(app, client, "get", "/" + row["id"], actor="viewer").status_code == 200
    assert request(app, client, "get", "/" + skill["id"], actor="viewer").status_code == 404
    assert request(app, client, "get", "?project_id=1", actor="viewer").get_json()["total"] == 1
    assert upload(app, client, project=1, actor="viewer").status_code == 403
    assert request(app, client, "delete", "/" + row["id"], actor="member").status_code == 403
    assert request(app, client, "get", "?project_id=1", actor="bob").status_code == 403
    with app.app_context():
        alice = User.query.filter_by(username="alice").one()
        ProjectMember.query.filter_by(user_id=alice.id).delete()
        db.session.commit()
    assert request(app, client, "get", "/" + row["id"] + "/download").status_code == 404
    assert request(app, client, "delete", "/" + row["id"]).status_code == 404
    assert request(app, client, "delete", "/" + row["id"], actor="manager").status_code == 200
    assert request(app, client, "post", "/" + row["id"] + "/restore", actor="manager").status_code == 200


def test_skill_only_role_can_get_policy_and_upload_without_attachment_access(app, client):
    attachment = upload(app, client, project=1).get_json()["data"]
    with app.app_context():
        alice = User.query.filter_by(username="alice").one()
        role = Role(name="skill-only", permissions=Permission.query.filter_by(resource="skill_evaluation").all())
        db.session.add(role)
        db.session.flush()
        ProjectMember.query.filter_by(project_id=1, user_id=alice.id).one().role_id = role.id
        db.session.commit()
    response = request(app, client, "get", "/policy?project_id=1")
    assert response.status_code == 200
    policy = response.get_json()["data"]
    assert policy["permissions"] == {"read": False, "upload": False}
    assert policy["purposes"]["skill_package"]["permissions"] == {"read": True, "upload": True}
    assert upload(app, client, zipped(), "skill.zip", "skill_package", 1).status_code == 201
    assert upload(app, client, project=1).status_code == 403
    assert request(app, client, "get", "?project_id=1").status_code == 403
    assert request(app, client, "get", "?project_id=1&purpose=skill_package").get_json()["total"] == 1
    assert request(app, client, "get", "/" + attachment["id"]).status_code == 404


@pytest.mark.parametrize("name", ["../escape.txt", "a\\b.txt", "bad\x00.txt", "control\n.txt", "note.txt ", "a:", "."])
def test_invalid_names_never_become_storage_paths(app, name):
    with app.app_context():
        alice = User.query.filter_by(username="alice").one()
        with pytest.raises(service.FileServiceError) as error:
            service.upload_file(alice, FileStorage(stream=io.BytesIO(b"data"), filename=name), purpose="attachment")
        assert error.value.reason_code == "FILE_NAME_INVALID"
        assert FileAsset.query.count() == 0


def test_real_multipart_megabyte_upload_and_streamed_boundary(app, client):
    content = b"x" * (service.MIB + 37)
    row = upload(app, client, content).get_json()["data"]
    assert row["size"] == len(content)
    assert request(app, client, "get", "/" + row["id"] + "/download").data == content
    app.config["FILE_MAX_UPLOAD_BYTES"] = 64
    assert upload(app, client, b"x" * 64).status_code == 201
    assert upload(app, client, b"x" * 65).status_code == 413
    assert upload(app, client, b"x" * (service.MIB + 100)).status_code == 413
    # The WSGI equivalent of a terminated chunked request has no Content-Length.
    body = (b'--files\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nattachment\r\n'
            b'--files\r\nContent-Disposition: form-data; name="file"; filename="chunked.txt"\r\n'
            b'Content-Type: text/plain\r\n\r\n' + b"x" * 65 + b'\r\n--files--\r\n')
    response = request(app, client, "post", input_stream=io.BytesIO(body),
                       content_type="multipart/form-data; boundary=files",
                       environ_overrides={"CONTENT_LENGTH": "", "wsgi.input_terminated": True})
    assert response.status_code == 413
    with app.app_context():
        class UnknownLengthStream(io.BytesIO):
            def read(self, count=-1):
                assert 0 < count <= 65536
                return super().read(count)
        alice = User.query.filter_by(username="alice").one()
        with pytest.raises(service.FileServiceError) as error:
            service.upload_file(alice, FileStorage(stream=UnknownLengthStream(b"y" * 100), filename="stream.txt"), purpose="attachment")
        assert error.value.status_code == 413
    assert upload(app, client, b"").get_json()["reasonCode"] == "FILE_EMPTY"


@pytest.mark.parametrize("content,name,purpose", [(b"not zip", "a.zip", "skill_package"),
    (b"not xlsx", "a.xlsx", "excel_compare"), (zipped(), "a.xlsx", "excel_compare"),
    (b"not xls", "a.xls", "excel_compare"), (b"<script>", "a.html", "attachment")])
def test_content_and_extension_checks_reject_spoofed_uploads(app, client, content, name, purpose):
    response = upload(app, client, content, name, purpose, 1 if purpose == "skill_package" else None)
    assert response.status_code == 400
    with app.app_context():
        assert FileAsset.query.count() == 0
    assert not list(Path(app.config["FILE_STORAGE_DIR"]).glob("*.blob"))


def test_real_excel_zip_xls_and_lower_skill_limit(app, client):
    for content, name in ((xlsx(), "表格.xlsx"), (xls_directory_fixture(), "legacy.xls")):
        response = upload(app, client, content, name, "excel_compare")
        assert response.status_code == 201, response.get_json()
        assert response.get_json()["data"]["expiresAt"] is not None
    exaggerated_fat = bytearray(xls_directory_fixture())
    struct.pack_into("<I", exaggerated_fat, 44, 3)
    assert upload(app, client, exaggerated_fat, "invalid.xls", "excel_compare").status_code == 400
    assert upload(app, client, zipped(), "skill.zip", "skill_package").get_json()["reasonCode"] == "PROJECT_REQUIRED"
    app.config["SKILL_EVALUATION_MAX_UPLOAD_BYTES"] = 100
    assert upload(app, client, zipped(), "skill.zip", "skill_package", 1).status_code == 413
    assert request(app, client, "get", "/policy").get_json()["data"]["purposes"]["skill_package"]["maxBytes"] == 100
    bomb = zipped({"[Content_Types].xml": "x", "xl/workbook.xml": "A" * (2 * service.MIB)})
    assert upload(app, client, bomb, "bomb.xlsx", "excel_compare").get_json()["reasonCode"] == "FILE_ARCHIVE_LIMIT"


def test_scope_purpose_and_transactional_references(app, client):
    row = upload(app, client, zipped(), "skill.zip", "skill_package", 1).get_json()["data"]
    with app.app_context():
        alice = User.query.filter_by(username="alice").one()
        for kwargs, reason in (({"purpose": "attachment"}, "FILE_PURPOSE_MISMATCH"),
                               ({"project_id": None}, "FILE_SCOPE_MISMATCH"), ({"project_id": 2}, "FILE_SCOPE_MISMATCH")):
            with pytest.raises(service.FileServiceError) as error:
                service.get_file(alice, row["id"], **kwargs)
            assert error.value.reason_code == reason
        record = service.get_file(alice, row["id"], purpose="skill_package", project_id=1, with_for_update=True)
        expiry = record.expires_at
        reference = service.bind_file(record, "skill_version", 1)
        assert service.bind_file(record, "skill_version", 1).id == reference.id
        db.session.rollback()
        assert FileReference.query.count() == 0
        record = db.session.get(FileAsset, row["id"])
        assert record.expires_at == expiry
        service.bind_file(record, "skill_version", 1)
        db.session.commit()
    assert request(app, client, "delete", "/" + row["id"]).get_json()["reasonCode"] == "FILE_REFERENCED"
    assert request(app, client, "get", "/" + row["id"]).get_json()["data"]["referenceCount"] == 1


def test_recycle_bin_restore_expiry_and_pagination(app, client):
    first = upload(app, client).get_json()["data"]
    upload(app, client, b"second")
    listed = request(app, client, "get", "?page=1&page_size=1").get_json()
    assert listed["total"] == 2 and len(listed["data"]) == 1
    path = "/" + first["id"]
    assert request(app, client, "delete", path).get_json()["data"]["status"] == "trashed"
    assert request(app, client, "get", "?status=trashed").get_json()["total"] == 1
    assert request(app, client, "get", path + "/download").status_code == 410
    assert request(app, client, "post", path + "/restore").get_json()["data"]["status"] == "ready"
    assert request(app, client, "get", path + "/download").data == b"hello"
    request(app, client, "delete", path)
    with app.app_context():
        db.session.get(FileAsset, first["id"]).trashed_at = utcnow() - timedelta(days=8)
        db.session.commit()
    assert request(app, client, "post", path + "/restore").status_code == 410


def test_tamper_symlink_and_verified_copy_lifetime(app, client, monkeypatch):
    row = upload(app, client, b"x" * (2 * service.MIB)).get_json()["data"]
    original = service.verified_file_path
    copies = []
    @contextmanager
    def observe(record):
        with original(record) as path:
            copies.append(path)
            yield path
    monkeypatch.setattr(service, "verified_file_path", observe)
    response = request(app, client, "get", "/" + row["id"] + "/download", buffered=False)
    assert copies and copies[0].exists()
    response.close()
    assert not copies[0].exists()
    blob = Path(app.config["FILE_STORAGE_DIR"]) / f"{row['id']}.blob"
    blob.write_bytes(b"tampered")
    assert request(app, client, "get", "/" + row["id"] + "/download").get_json()["reasonCode"] == "FILE_INTEGRITY_FAILED"
    blob.unlink()
    outside = blob.parent.parent / "outside.txt"
    outside.write_bytes(b"x" * (2 * service.MIB))
    blob.symlink_to(outside)
    assert request(app, client, "get", "/" + row["id"] + "/download").status_code == 409
    assert outside.stat().st_size == 2 * service.MIB


def test_cleanup_only_expired_unbound_files_and_retries_missing_blobs(app, client):
    temporary = upload(app, client, xlsx(), "a.xlsx", "excel_compare").get_json()["data"]
    trashed = upload(app, client).get_json()["data"]
    linked = upload(app, client).get_json()["data"]
    request(app, client, "delete", "/" + trashed["id"])
    root = Path(app.config["FILE_STORAGE_DIR"])
    unrelated = root / "not-a-managed-file.txt"
    unrelated.write_text("keep")
    with app.app_context():
        db.session.get(FileAsset, temporary["id"]).expires_at = utcnow() - timedelta(hours=1)
        db.session.get(FileAsset, trashed["id"]).trashed_at = utcnow() - timedelta(days=8)
        bound = db.session.get(FileAsset, linked["id"])
        service.bind_file(bound, "bug", 3)
        bound.expires_at = utcnow() - timedelta(hours=1)  # Even stale TTLs cannot override references.
        db.session.commit()
        before = service.cleanup_files()
        assert before["eligible"] == 2 and before["purged"] == 0 and before["skipped"] == 1
        assert (root / f"{temporary['id']}.blob").exists()
        (root / f"{temporary['id']}.blob").unlink()  # Simulate unlink completed before failed DB commit.
        result = service.cleanup_files(dry_run=False)
        assert result["purged"] == 2 and result["errors"] == [] and result["skipped"] == 1
        assert service.cleanup_files(dry_run=False)["purged"] == 0
    assert unrelated.read_text() == "keep"
    assert (root / f"{linked['id']}.blob").exists()
    assert request(app, client, "get", "/" + temporary["id"]).status_code == 404


def test_bind_and_trash_share_a_transactional_mutex(app, client):
    row = upload(app, client).get_json()["data"]
    barrier = threading.Barrier(2)
    def operation(bind):
        with app.app_context():
            user = User.query.filter_by(username="alice").one()
            file = service.get_file(user, row["id"])
            barrier.wait(timeout=5)
            try:
                if bind:
                    service.bind_file(file, "bug", 1)
                    db.session.commit()
                else:
                    service.trash_file(user, row["id"])
                return "bound" if bind else "trashed"
            except service.FileServiceError as error:
                db.session.rollback()
                return error.reason_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(operation, [True, False]))
    assert set(results) in ({"bound", "FILE_REFERENCED"}, {"trashed", "FILE_TRASHED"}), results
    with app.app_context():
        file = db.session.get(FileAsset, row["id"])
        count = FileReference.query.filter_by(file_id=file.id).count()
        assert (file.status, count) in {("ready", 1), ("trashed", 0)}


def test_logging_failure_after_commit_never_deletes_saved_content(app, client, monkeypatch):
    def failing_log(*args, **kwargs):
        raise RuntimeError("Synthetic unavailable log sink")
    monkeypatch.setattr(app.logger, "info", failing_log)
    response = upload(app, client)
    assert response.status_code == 201
    row = response.get_json()["data"]
    with app.app_context():
        assert db.session.get(FileAsset, row["id"]) is not None
    assert (Path(app.config["FILE_STORAGE_DIR"]) / f"{row['id']}.blob").read_bytes() == b"hello"
