"""Local file storage with live authorization, verified reads and fenced cleanup.

Business callers must resolve a file with the intended purpose and exact scope
before binding it. Binding and business writes share the caller's transaction.
"""
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
import unicodedata
import uuid
import zipfile
import zlib

from flask import current_app
from sqlalchemy import or_, and_, update

from app.models.base import db
from app.models.file_asset import FileAsset, FileReference, utcnow
from app.models.project import Project
from app.utils.permission import has_project_permission


MIB = 1024 * 1024
UNSPECIFIED = object()
PURPOSE_EXTENSIONS = {
    "skill_package": {"zip"}, "excel_compare": {"xlsx", "xls"},
    "attachment": {"txt", "log", "md", "csv", "json", "yaml", "yml", "pdf", "png", "jpg", "jpeg",
                   "gif", "webp", "zip", "xlsx", "xls", "doc", "docx", "ppt", "pptx"},
}
MIME_TYPES = {"zip": "application/zip", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "doc": "application/msword", "ppt": "application/vnd.ms-powerpoint", "pdf": "application/pdf",
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
    "txt": "text/plain", "log": "text/plain", "md": "text/markdown", "csv": "text/csv",
    "json": "application/json", "yaml": "application/yaml", "yml": "application/yaml"}


class FileServiceError(Exception):
    def __init__(self, message, status_code=400, reason_code="INVALID_REQUEST"):
        super().__init__(message)
        self.status_code, self.reason_code = status_code, reason_code


def _fail(message, status=400, code="INVALID_REQUEST"):
    raise FileServiceError(message, status, code)


def _log(message, *values):
    # An unavailable log sink must never undo or destroy a committed file.
    try:
        current_app.logger.info(message, *values)
    except Exception:
        pass


def _config_int(key, default):
    value = current_app.config.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        _fail("文件服务配置无效", 503, "FILE_CONFIG_INVALID")
    return value


def upload_limit(purpose):
    if purpose not in PURPOSE_EXTENSIONS:
        _fail("不支持的文件用途", 400, "FILE_PURPOSE_INVALID")
    configured = _config_int("FILE_MAX_UPLOAD_BYTES", 50 * MIB)
    return min(configured, _config_int("SKILL_EVALUATION_MAX_UPLOAD_BYTES", 20 * MIB), 20 * MIB) if purpose == "skill_package" else configured


def _active(user):
    return bool(user and user.is_active == 1)


def _project_permission(user, project_id, purpose, action):
    if purpose == "skill_package":
        from app.services.skill_evaluation_service import has_permission
        return has_permission(user, project_id, {"read": "read", "upload": "write", "manage": "admin"}[action])
    return has_project_permission(user, project_id,
        {"read": "project:read", "upload": "project:update", "manage": "project:manage_member"}[action])


def _scope(project_id):
    if project_id is not None and (isinstance(project_id, bool) or not isinstance(project_id, int) or project_id <= 0):
        _fail("项目 ID 必须为正整数", 400, "PROJECT_REQUIRED")


def _authorize_scope(user, project_id, purpose, action):
    _scope(project_id)
    if not _active(user):
        _fail("请先登录", 401, "AUTH_REQUIRED")
    if project_id is not None:
        if not _project_permission(user, project_id, purpose, action):
            _fail("无权访问该项目的文件", 403, "PROJECT_PERMISSION_DENIED")
        if db.session.get(Project, project_id) is None:
            _fail("项目不存在", 404, "NOT_FOUND")


def file_policy(user, project_id=None):
    _scope(project_id)
    if not _active(user):
        _fail("请先登录", 401, "AUTH_REQUIRED")
    purpose_permissions = {
        purpose: {action: ((purpose != "skill_package") if project_id is None else
                          _project_permission(user, project_id, purpose, action)) for action in ("read", "upload")}
        for purpose in PURPOSE_EXTENSIONS}
    permissions = purpose_permissions["attachment"]
    if project_id is not None and not any(any(values.values()) for values in purpose_permissions.values()):
        _fail("无权访问该项目的文件", 403, "PROJECT_PERMISSION_DENIED")
    if project_id is not None and db.session.get(Project, project_id) is None:
        _fail("项目不存在", 404, "NOT_FOUND")
    return {"maxUploadBytes": upload_limit("attachment"), "allowedExtensions": sorted(PURPOSE_EXTENSIONS["attachment"]),
            "purposes": {purpose: {"maxBytes": upload_limit(purpose), "extensions": sorted(extensions),
                                    "permissions": purpose_permissions[purpose]}
                         for purpose, extensions in PURPOSE_EXTENSIONS.items()},
            "permissions": permissions}


def _filename(value):
    if (not isinstance(value, str) or not value or value != value.strip() or len(value.encode("utf-8")) > 255
            or value in {".", ".."} or any(c in value for c in '/\\:')
            or any(unicodedata.category(c).startswith("C") for c in value)
            or value.endswith(".") or "." not in value):
        _fail("文件名无效", 400, "FILE_NAME_INVALID")
    return value, value.rsplit(".", 1)[1].lower()


def _root():
    root = Path(current_app.config.get("FILE_STORAGE_DIR") or Path(current_app.instance_path) / "files")
    if root.is_symlink():
        _fail("文件存储目录无效", 503, "FILE_STORAGE_UNSAFE")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not root.is_dir() or root.is_symlink():
        _fail("文件存储目录无效", 503, "FILE_STORAGE_UNSAFE")
    return root.resolve()


@contextmanager
def _directory():
    try:
        root = _root()
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise FileServiceError("文件存储暂不可用", 503, "FILE_STORAGE_UNAVAILABLE") from exc
    try:
        yield root, descriptor
    finally:
        os.close(descriptor)


def _key(row):
    if not re.fullmatch(r"[0-9a-f]{32}", row.id or "") or row.storage_key != f"{row.id}.blob":
        _fail("文件存储记录无效", 409, "FILE_INTEGRITY_FAILED")
    return row.storage_key


def _inspect_zip(path, extension, maximum):
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 10000 or sum(item.file_size for item in entries) > min(200 * MIB, maximum * 20):
                _fail("压缩文件展开后过大", 400, "FILE_ARCHIVE_LIMIT")
            if any(item.flag_bits & 1 or item.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                   or item.file_size > max(item.compress_size, 1) * 1000 for item in entries):
                _fail("不支持加密或异常压缩文件", 400, "FILE_ARCHIVE_LIMIT")
            names = {item.filename for item in entries}
            required = {"xlsx": {"[Content_Types].xml", "xl/workbook.xml"},
                        "docx": {"[Content_Types].xml", "word/document.xml"},
                        "pptx": {"[Content_Types].xml", "ppt/presentation.xml"}}.get(extension, set())
            if not required <= names or archive.testzip() is not None:
                _fail("文件内容与扩展名不匹配或已损坏", 400, "FILE_TYPE_INVALID")
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise FileServiceError("压缩文件格式无效", 400, "FILE_TYPE_INVALID") from exc


def _inspect_xls(path, header):
    # Read bounded CFB directory/FAT chains so legitimate workbooks whose stream
    # entry is after the first directory sector are accepted as well.
    if (len(header) < 512 or header[:8] != bytes.fromhex("d0cf11e0a1b11ae1")
            or header[28:30] != b"\xfe\xff" or struct.unpack_from("<H", header, 30)[0] not in {9, 12}):
        _fail("XLS 文件头无效", 400, "FILE_TYPE_INVALID")
    sector_size = 1 << struct.unpack_from("<H", header, 30)[0]
    sector_count = path.stat().st_size // sector_size - 1
    fat_count = struct.unpack_from("<I", header, 44)[0]
    entries_per_sector = sector_size // 4
    maximum_fat = (sector_count + entries_per_sector - 1) // entries_per_sector
    if not 0 < fat_count <= maximum_fat:
        _fail("XLS 文件分配表无效", 400, "FILE_TYPE_INVALID")
    with path.open("rb") as source:
        def sector_data(index):
            if not 0 <= index < sector_count:
                _fail("XLS 文件扇区越界", 400, "FILE_TYPE_INVALID")
            source.seek((index + 1) * sector_size)
            value = source.read(sector_size)
            if len(value) != sector_size:
                _fail("XLS 文件扇区不完整", 400, "FILE_TYPE_INVALID")
            return value
        fat_ids = [value for value in struct.unpack_from("<109I", header, 76) if value < 0xFFFFFFFA]
        difat, seen = struct.unpack_from("<I", header, 68)[0], set()
        while len(fat_ids) < fat_count:
            if difat in seen:
                _fail("XLS 分配表存在循环", 400, "FILE_TYPE_INVALID")
            seen.add(difat)
            entries = struct.unpack(f"<{sector_size // 4}I", sector_data(difat))
            fat_ids.extend(value for value in entries[:-1] if value < 0xFFFFFFFA)
            difat = entries[-1]
        fat = []
        if len(set(fat_ids[:fat_count])) != fat_count:
            _fail("XLS 文件分配表重复", 400, "FILE_TYPE_INVALID")
        for index in fat_ids[:fat_count]:
            fat.extend(struct.unpack(f"<{sector_size // 4}I", sector_data(index)))
        sector, seen = struct.unpack_from("<I", header, 48)[0], set()
        while sector != 0xFFFFFFFE:
            if sector in seen or sector >= len(fat):
                _fail("XLS 目录链无效", 400, "FILE_TYPE_INVALID")
            seen.add(sector)
            directory = sector_data(sector)
            for offset in range(0, len(directory), 128):
                name_length = struct.unpack_from("<H", directory, offset + 64)[0]
                if 2 <= name_length <= 64 and name_length % 2 == 0 and directory[offset + 66] == 2:
                    name = directory[offset:offset + name_length - 2].decode("utf-16le", "replace")
                    if name in {"Workbook", "Book"}:
                        return
            sector = fat[sector]
    _fail("OLE 文件中没有 Excel 工作簿", 400, "FILE_TYPE_INVALID")


def _content_type(path, extension, maximum):
    with path.open("rb") as stream:
        header = stream.read(512)
    if extension in {"zip", "xlsx", "docx", "pptx"}:
        if not header.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            _fail("ZIP 文件头无效", 400, "FILE_TYPE_INVALID")
        _inspect_zip(path, extension, maximum)
    elif extension == "xls":
        _inspect_xls(path, header)
    elif extension in {"doc", "ppt"} and header[:8] != bytes.fromhex("d0cf11e0a1b11ae1"):
        _fail("Office 文件头无效", 400, "FILE_TYPE_INVALID")
    elif extension == "pdf" and not header.startswith(b"%PDF-"):
        _fail("PDF 文件头无效", 400, "FILE_TYPE_INVALID")
    elif extension == "png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
        _fail("PNG 文件头无效", 400, "FILE_TYPE_INVALID")
    elif extension in {"jpg", "jpeg"} and not header.startswith(b"\xff\xd8\xff"):
        _fail("JPEG 文件头无效", 400, "FILE_TYPE_INVALID")
    elif extension == "gif" and not header.startswith((b"GIF87a", b"GIF89a")):
        _fail("GIF 文件头无效", 400, "FILE_TYPE_INVALID")
    elif extension == "webp" and not (header.startswith(b"RIFF") and header[8:12] == b"WEBP"):
        _fail("WebP 文件头无效", 400, "FILE_TYPE_INVALID")
    return MIME_TYPES[extension]


def upload_file(user, upload, *, purpose, project_id=None):
    maximum = upload_limit(purpose)
    if purpose == "skill_package" and project_id is None:
        _fail("Skill 包必须属于项目", 400, "PROJECT_REQUIRED")
    _authorize_scope(user, project_id, purpose, "upload")
    name, extension = _filename(getattr(upload, "filename", None))
    if extension not in PURPOSE_EXTENSIONS[purpose]:
        _fail("此用途不支持该扩展名", 400, "FILE_EXTENSION_NOT_ALLOWED")
    identifier = uuid.uuid4().hex
    actor_id = user.id
    key = f"{identifier}.blob"
    size, digest = 0, hashlib.sha256()
    with _directory() as (root, descriptor):
        created, committed = False, False
        try:
            file_descriptor = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=descriptor)
            created = True
            with os.fdopen(file_descriptor, "wb") as target:
                while True:
                    chunk = upload.stream.read(min(65536, maximum + 1 - size))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > maximum:
                        _fail("文件超过上传大小限制", 413, "FILE_TOO_LARGE")
                    digest.update(chunk)
                    target.write(chunk)
            if not size:
                _fail("不能上传空文件", 400, "FILE_EMPTY")
            content_type = _content_type(root / key, extension, maximum)
            expires = utcnow() + timedelta(hours=_config_int("FILE_TEMP_TTL_HOURS", 24)) if purpose != "attachment" else None
            row = FileAsset(id=identifier, owner_id=user.id, project_id=project_id, name=name, size=size,
                sha256=digest.hexdigest(), content_type=content_type, purpose=purpose, storage_key=key, expires_at=expires)
            db.session.add(row)
            db.session.commit()
            committed = True
            _log("file.upload id=%s actor=%s", identifier, actor_id)
            return row
        except Exception:
            db.session.rollback()
            if created and not committed:
                os.unlink(key, dir_fd=descriptor)
            raise


def _lock(row):
    # A row write is also a real mutex on SQLite, where SELECT FOR UPDATE is a
    # no-op. Every bind/trash/restore/cleanup operation takes this same lock.
    db.session.execute(update(FileAsset).where(FileAsset.id == row.id).values(lock_revision=FileAsset.lock_revision + 1))
    return FileAsset.query.filter_by(id=row.id).populate_existing().with_for_update().one()


def _check_ready(row, *, include_trashed=False):
    if row.purged_at is not None:
        _fail("文件不存在", 404, "NOT_FOUND")
    if row.status == "trashed":
        if not include_trashed:
            _fail("文件已移入回收站", 410, "FILE_TRASHED")
    elif row.status != "ready":
        _fail("文件不可用", 409, "FILE_NOT_READY")
    elif row.expires_at is not None and row.expires_at <= utcnow():
        _fail("临时文件已过期", 410, "FILE_EXPIRED")


def get_file(user, id, *, purpose=None, project_id=UNSPECIFIED, with_for_update=False, include_trashed=False):
    if not isinstance(id, str) or not re.fullmatch(r"[0-9a-f]{32}", id):
        _fail("文件不存在", 404, "NOT_FOUND")
    row = db.session.get(FileAsset, id)
    if (row is None or not _active(user)
            or (row.project_id is None and row.owner_id != user.id)
            or (row.project_id is not None and not _project_permission(user, row.project_id, row.purpose, "read"))):
        _fail("文件不存在或无权访问", 404, "NOT_FOUND")
    if project_id is not UNSPECIFIED:
        _scope(project_id)
        if row.project_id != project_id:
            _fail("文件不属于目标范围", 409, "FILE_SCOPE_MISMATCH")
    if purpose is not None and row.purpose != purpose:
        _fail("文件用途与当前操作不匹配", 409, "FILE_PURPOSE_MISMATCH")
    if with_for_update:
        row = _lock(row)
    _check_ready(row, include_trashed=include_trashed)
    return row


@contextmanager
def verified_file_path(row):
    """Yield a disposable verified copy, so callers never parse live storage."""
    _check_ready(row)
    key = _key(row)
    with tempfile.TemporaryDirectory(prefix="atp-file-") as temporary:
        target = Path(temporary) / ("input" + Path(row.name).suffix.lower())
        digest, size = hashlib.sha256(), 0
        try:
            with _directory() as (_, directory):
                descriptor = os.open(key, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
                with os.fdopen(descriptor, "rb") as source, target.open("wb") as output:
                    if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                        _fail("存储对象不是普通文件", 409, "FILE_INTEGRITY_FAILED")
                    for chunk in iter(lambda: source.read(65536), b""):
                        size += len(chunk)
                        if size > row.size:
                            _fail("文件大小已变化", 409, "FILE_INTEGRITY_FAILED")
                        digest.update(chunk)
                        output.write(chunk)
            if size != row.size or digest.hexdigest() != row.sha256:
                _fail("文件内容完整性校验失败", 409, "FILE_INTEGRITY_FAILED")
        except OSError as exc:
            raise FileServiceError("文件不可读取或存储路径无效", 409, "FILE_INTEGRITY_FAILED") from exc
        yield target


def bind_file(row, resource_type, resource_id):
    if not isinstance(resource_type, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", resource_type):
        _fail("文件引用类型无效")
    if isinstance(resource_id, bool) or not isinstance(resource_id, (str, int)) or not 1 <= len(str(resource_id)) <= 128:
        _fail("文件引用标识无效")
    row = _lock(row)
    _check_ready(row)
    reference = FileReference.query.filter_by(file_id=row.id, resource_type=resource_type,
                                              resource_id=str(resource_id)).with_for_update().first()
    if reference is None:
        reference = FileReference(file_id=row.id, resource_type=resource_type, resource_id=str(resource_id))
        db.session.add(reference)
    row.expires_at = None
    db.session.flush()
    _log("file.reference_staged id=%s resourceType=%s", row.id, resource_type)
    return reference


def _manage(user, row):
    if row.owner_id != user.id and (row.project_id is None or not _project_permission(user, row.project_id, row.purpose, "manage")):
        _fail("仅上传者或项目管理员可以管理此文件", 403, "FILE_MANAGE_DENIED")


def trash_file(user, id):
    row = get_file(user, id, with_for_update=True, include_trashed=True)
    _manage(user, row)
    if FileReference.query.filter_by(file_id=id).with_for_update().first() is not None:
        _fail("文件仍被业务记录引用，不能删除", 409, "FILE_REFERENCED")
    if row.status != "trashed":
        row.status, row.trashed_at = "trashed", utcnow()
    db.session.commit()
    _log("file.trash id=%s actor=%s", row.id, user.id)
    return row


def restore_file(user, id):
    row = get_file(user, id, with_for_update=True, include_trashed=True)
    _manage(user, row)
    if row.status == "trashed":
        if not row.trashed_at or row.trashed_at <= utcnow() - timedelta(days=_config_int("FILE_TRASH_RETENTION_DAYS", 7)):
            _fail("文件已超过回收站保留期", 410, "FILE_EXPIRED")
        if row.expires_at is not None and row.expires_at <= utcnow():
            _fail("临时文件已过期", 410, "FILE_EXPIRED")
        row.status, row.trashed_at = "ready", None
    db.session.commit()
    _log("file.restore id=%s actor=%s", row.id, user.id)
    return row


def list_files(user, *, project_id=None, purpose=None, status="ready", page=1, page_size=30):
    if status not in {"ready", "trashed"} or isinstance(page, bool) or not isinstance(page, int) or page < 1 \
            or isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
        _fail("文件状态或分页参数无效")
    if purpose is not None and purpose not in PURPOSE_EXTENSIONS:
        _fail("文件用途无效", 400, "FILE_PURPOSE_INVALID")
    _authorize_scope(user, project_id, purpose or "attachment", "read")
    query = FileAsset.query.filter_by(project_id=project_id, status=status, purged_at=None)
    if project_id is None:
        query = query.filter_by(owner_id=user.id)
    elif not _project_permission(user, project_id, "skill_package", "read"):
        query = query.filter(FileAsset.purpose != "skill_package")
    if purpose:
        query = query.filter_by(purpose=purpose)
    if status == "ready":
        query = query.filter(or_(FileAsset.expires_at.is_(None), FileAsset.expires_at > utcnow()))
    else:
        query = query.filter(FileAsset.trashed_at > utcnow() - timedelta(days=_config_int("FILE_TRASH_RETENTION_DAYS", 7)))
    total = query.count()
    rows = query.order_by(FileAsset.created_at.desc(), FileAsset.id).offset((page - 1) * page_size).limit(page_size).all()
    return rows, total


def cleanup_files(dry_run=True, limit=100):
    """Delete only known, unreferenced expired blobs; retry missing blobs safely."""
    if not isinstance(dry_run, bool) or isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        _fail("清理参数无效")
    now = utcnow()
    cutoff = now - timedelta(days=_config_int("FILE_TRASH_RETENTION_DAYS", 7))
    candidate = or_(and_(FileAsset.status == "ready", FileAsset.expires_at <= now),
                    and_(FileAsset.status == "trashed", FileAsset.trashed_at <= cutoff))
    ids = [row.id for row in FileAsset.query.filter(FileAsset.purged_at.is_(None), candidate)
           .order_by(FileAsset.created_at).limit(limit).all()]
    result = {"dryRun": dry_run, "scanned": len(ids), "eligible": 0, "purged": 0, "skipped": 0, "errors": []}
    for id in ids:
        try:
            row = db.session.get(FileAsset, id)
            if not dry_run:
                row = _lock(row)
            references = FileReference.query.filter_by(file_id=id).with_for_update().first()
            expired = row.status == "ready" and row.expires_at is not None and row.expires_at <= now
            retained = row.status == "trashed" and row.trashed_at is not None and row.trashed_at <= cutoff
            if row.purged_at is not None or references is not None or not (expired or retained):
                result["skipped"] += 1
                if not dry_run:
                    db.session.rollback()
                continue
            result["eligible"] += 1
            key = _key(row)
            if not dry_run:
                with _directory() as (_, descriptor):
                    try:
                        info = os.stat(key, dir_fd=descriptor, follow_symlinks=False)
                        if not stat.S_ISREG(info.st_mode):
                            _fail("清理目标不是普通文件", 409, "FILE_STORAGE_UNSAFE")
                        os.unlink(key, dir_fd=descriptor)
                    except FileNotFoundError:
                        pass  # A prior attempt may have deleted the blob before commit.
                row.purged_at = utcnow()
                db.session.commit()
                _log("file.purge id=%s actor=maintenance", id)
                result["purged"] += 1
        except Exception as exc:
            db.session.rollback()
            result["errors"].append({"id": id, "reasonCode": getattr(exc, "reason_code", "FILE_CLEANUP_FAILED")})
    return result
