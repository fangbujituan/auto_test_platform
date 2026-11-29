"""Authenticated file catalog, upload, download and recycle bin."""
import unicodedata
from urllib.parse import quote

from flask import Response, g, jsonify, request
from flask_smorest import Blueprint
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.http import dump_options_header

from app.models.base import db
from app.services import file_service as service
from app.utils.permission import login_required


files_blp = Blueprint("files", __name__, url_prefix="/api/files", description="统一文件服务")


@files_blp.errorhandler(service.FileServiceError)
def file_error(error):
    db.session.rollback()
    return jsonify(code=error.status_code, message=str(error), reasonCode=error.reason_code), error.status_code


@files_blp.errorhandler(RequestEntityTooLarge)
def upload_too_large(error):
    return jsonify(code=413, message="上传请求超过大小限制", reasonCode="FILE_TOO_LARGE"), 413


@files_blp.errorhandler(SQLAlchemyError)
def storage_error(error):
    db.session.rollback()
    return jsonify(code=503, message="文件数据暂不可用，请检查部署迁移", reasonCode="FILE_STORAGE_UNAVAILABLE"), 503


def _positive(value, name):
    try:
        parsed = int(value)
        if str(parsed) != str(value) or parsed < 1:
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        raise service.FileServiceError(f"{name} 必须为正整数")
    return parsed


def _project(form=False):
    values = request.args.getlist("project_id")
    if form:
        values += request.form.getlist("projectId")
    if not values:
        return None
    parsed = [_positive(value, "project_id") for value in values]
    if len(set(parsed)) != 1:
        raise service.FileServiceError("请求中的项目 ID 不一致", 400, "PROJECT_MISMATCH")
    return parsed[0]


@files_blp.route("/policy", methods=["GET"])
@login_required
def policy():
    return jsonify(code=0, data=service.file_policy(g.current_user, _project()))


@files_blp.route("", methods=["GET", "POST"])
@login_required
def files():
    if request.method == "GET":
        page = _positive(request.args.get("page", "1"), "page")
        page_size = _positive(request.args.get("page_size", "30"), "page_size")
        rows, total = service.list_files(g.current_user, project_id=_project(), purpose=request.args.get("purpose"),
            status=request.args.get("status", "ready"), page=page, page_size=page_size)
        return jsonify(code=0, data=[row.to_dict() for row in rows], total=total, page=page, pageSize=page_size)
    # Enforce both the HTTP envelope and streamed file length, including clients
    # without a reliable Content-Length. Allow bounded multipart overhead.
    request.max_content_length = service.upload_limit("attachment") + 1024 * 1024
    request.max_form_memory_size = 512 * 1024
    request.max_form_parts = 8
    if request.content_length is not None and request.content_length > request.max_content_length:
        raise service.FileServiceError("上传请求超过大小限制", 413, "FILE_TOO_LARGE")
    if request.mimetype != "multipart/form-data":
        raise service.FileServiceError("上传须使用 multipart/form-data", 415, "FILE_MULTIPART_REQUIRED")
    if (set(request.files) != {"file"} or len(request.files.getlist("file")) != 1
            or set(request.form) - {"purpose", "projectId"} or len(request.form.getlist("purpose")) != 1
            or len(request.form.getlist("projectId")) > 1):
        raise service.FileServiceError("上传仅接受一个 file、purpose 和可选 projectId")
    row = service.upload_file(g.current_user, request.files["file"], purpose=request.form["purpose"], project_id=_project(form=True))
    return jsonify(code=0, data=row.to_dict()), 201


@files_blp.route("/<string:file_id>", methods=["GET", "DELETE"])
@login_required
def file_detail(file_id):
    if request.method == "DELETE":
        row = service.trash_file(g.current_user, file_id)
    else:
        row = service.get_file(g.current_user, file_id, include_trashed=True)
    return jsonify(code=0, data=row.to_dict())


@files_blp.route("/<string:file_id>/restore", methods=["POST"])
@login_required
def restore(file_id):
    return jsonify(code=0, data=service.restore_file(g.current_user, file_id).to_dict())


@files_blp.route("/<string:file_id>/download", methods=["GET"])
@login_required
def download(file_id):
    row = service.get_file(g.current_user, file_id)
    verified = service.verified_file_path(row)
    path = verified.__enter__()  # Verify before committing a successful status.
    closed = False
    def close():
        nonlocal closed
        if not closed:
            closed = True
            verified.__exit__(None, None, None)
    def chunks():
        try:
            with path.open("rb") as source:
                yield from iter(lambda: source.read(65536), b"")
        finally:
            close()
    try:
        # Normal Response.close (direct_passthrough=False) also cleans up when
        # the client disconnects or closes without consuming the iterator.
        response = Response(chunks(), mimetype=row.content_type)
        response.call_on_close(close)
        fallback = unicodedata.normalize("NFKD", row.name).encode("ascii", "ignore").decode() or "download"
        response.headers["Content-Disposition"] = dump_options_header("attachment", {
            "filename": fallback, "filename*": "UTF-8''" + quote(row.name, safe="")})
        response.headers["Content-Length"] = str(row.size)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        service._log("file.download id=%s actor=%s", row.id, g.current_user.id)
        return response
    except Exception:
        close()
        raise
