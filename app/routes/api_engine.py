"""Versioned platform/Agent contract for managed API runs."""
from flask import request, jsonify
from flask_smorest import Blueprint

from app.services import api_engine_host as host
from app.utils.permission import login_required

api_engine_blp = Blueprint("api_engine", __name__, url_prefix="/api/api-engine", description="API 引擎 v2")


@api_engine_blp.errorhandler(host.HostError)
def host_error(error):
    return jsonify({"code": 1, "error": error.to_dict(), "message": error.message}), error.status


def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise host.HostError("invalid_body", "请求体必须为 JSON 对象")
    unknown = set(value) - {"project_id", "environment_id", "spec", "idempotency_key"}
    if unknown:
        raise host.HostError("unknown_fields", "存在未知宿主字段", details={"fields": sorted(unknown)})
    return value


@api_engine_blp.get("/capabilities")
@login_required
def capabilities():
    return jsonify({"code": 0, "data": host.capabilities()})


@api_engine_blp.post("/validate")
@login_required
def validate():
    data = body()
    host.require_project_access(data.get("project_id"))
    return jsonify({"code": 0, "data": host.inspect_spec(data.get("spec"), data["project_id"], data.get("environment_id", host.DEFAULT_ENVIRONMENT))})


@api_engine_blp.post("/preview")
@login_required
def preview():
    data = body()
    host.require_project_access(data.get("project_id"))
    return jsonify({"code": 0, "data": host.inspect_spec(data.get("spec"), data["project_id"], data.get("environment_id", host.DEFAULT_ENVIRONMENT), preview=True)})


def _submit(sync=False):
    data = body()
    actor = host.require_project_access(data.get("project_id"), execute=True)
    operation = host.run_sync if sync else host.submit
    record, created = operation(data.get("spec"), project_id=data["project_id"], actor_key=actor,
                               environment_id=data.get("environment_id", host.DEFAULT_ENVIRONMENT),
                               idempotency_key=request.headers.get("Idempotency-Key") or data.get("idempotency_key"),
                               source={"type": "inline"})
    accepted = record.state in host.ACTIVE
    return jsonify({"code": 0, "data": {**record.to_dict(include_result=True), "accepted": accepted,
                                        "reused": not created}}), 202 if accepted else 200


@api_engine_blp.post("/submit")
@login_required
def submit():
    return _submit()


@api_engine_blp.post("/run")
@login_required
def run():
    return _submit(sync=True)


@api_engine_blp.get("/runs/<run_id>")
@login_required
def status(run_id):
    record = host.get_run(run_id)
    host.require_project_access(record.project_id)
    return jsonify({"code": 0, "data": record.to_dict()})


@api_engine_blp.get("/runs/<run_id>/result")
@login_required
def result(run_id):
    record = host.get_run(run_id)
    host.require_project_access(record.project_id)
    return jsonify({"code": 0, "data": record.to_dict(include_result=True)})


@api_engine_blp.post("/runs/<run_id>/cancel")
@login_required
def cancel(run_id):
    record = host.get_run(run_id)
    host.require_project_access(record.project_id, execute=True)
    record = host.cancel(run_id)
    return jsonify({"code": 0, "data": record.to_dict(),
                    "message": "取消请求已接受" if record.state == "cancelling" else "运行已停止"})
