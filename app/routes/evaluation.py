"""Evaluation APIs shared by the Skill, Agent and CLI pages."""
from pathlib import Path

from flask import current_app, g, jsonify, request, send_file
from flask_smorest import Blueprint
from marshmallow import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.models.base import db
from app.schemas.evaluation import EvaluationCreateSchema, EvaluationListSchema, EvaluationTypeSchema
from app.services.evaluation_service import (
    EvaluationError, cancel_evaluation, create_evaluation, delete_evaluation,
    get_evaluation, list_agents, list_evaluations, list_suites, start_evaluation,
)
from app.utils.permission import login_required


evaluation_blp = Blueprint("evaluation", __name__, url_prefix="/api", description="Skill、Agent、CLI 测评")


@evaluation_blp.errorhandler(EvaluationError)
def evaluation_error(error):
    return jsonify({"code": error.status_code, "message": str(error)}), error.status_code


@evaluation_blp.errorhandler(ValidationError)
def validation_error(error):
    return jsonify({"code": 400, "message": "请求参数无效", "errors": error.messages}), 400


@evaluation_blp.errorhandler(SQLAlchemyError)
def database_error(error):
    db.session.rollback()
    current_app.logger.exception("Evaluation database operation failed")
    return jsonify({"code": 500, "message": "测评数据暂不可用，请稍后重试"}), 500


@evaluation_blp.route("/evaluation-suites", methods=["GET"])
@login_required
def evaluation_suites():
    args = EvaluationTypeSchema().load(request.args.to_dict())
    return jsonify({"code": 0, "data": list_suites(current_app.config, args["evaluation_type"])})


@evaluation_blp.route("/evaluation-agents", methods=["GET"])
@login_required
def evaluation_agents():
    return jsonify({"code": 0, "data": list_agents(current_app.config)})


@evaluation_blp.route("/evaluations", methods=["GET"])
@login_required
def evaluation_list():
    args = EvaluationListSchema().load(request.args.to_dict())
    return jsonify(list_evaluations(g.current_user.id, **args))


@evaluation_blp.route("/evaluations", methods=["POST"])
@login_required
def evaluation_create():
    args = EvaluationCreateSchema().load(request.get_json(silent=True))
    record = create_evaluation(current_app.config, g.current_user.id, **args)
    return jsonify({"code": 0, "data": record.to_dict(include_details=True)}), 201


@evaluation_blp.route("/evaluations/<int:evaluation_id>", methods=["GET"])
@login_required
def evaluation_detail(evaluation_id):
    record = get_evaluation(evaluation_id, g.current_user.id)
    return jsonify({"code": 0, "data": record.to_dict(include_details=True)})


@evaluation_blp.route("/evaluations/<int:evaluation_id>", methods=["DELETE"])
@login_required
def evaluation_delete(evaluation_id):
    delete_evaluation(evaluation_id, g.current_user.id)
    return jsonify({"code": 0, "message": "删除成功"})


@evaluation_blp.route("/evaluations/<int:evaluation_id>/start", methods=["POST"])
@login_required
def evaluation_start(evaluation_id):
    record = start_evaluation(current_app.config, evaluation_id, g.current_user.id)
    return jsonify({"code": 0, "data": record.to_dict(include_details=True)}), 202


@evaluation_blp.route("/evaluations/<int:evaluation_id>/cancel", methods=["POST"])
@login_required
def evaluation_cancel(evaluation_id):
    record = cancel_evaluation(evaluation_id, g.current_user.id)
    return jsonify({"code": 0, "data": record.to_dict(include_details=True)})


@evaluation_blp.route("/evaluations/<int:evaluation_id>/artifacts/<path:artifact_path>", methods=["GET"])
@login_required
def evaluation_artifact(evaluation_id, artifact_path):
    record = get_evaluation(evaluation_id, g.current_user.id)
    artifact = next((item for stage in record.stages or [] for item in stage.get("artifacts", [])
                     if item.get("path") == artifact_path), None)
    if artifact is None:
        raise EvaluationError("产物不存在", 404)
    root_value = current_app.config.get("EVALUATION_RESULTS_DIR")
    if not root_value:
        raise EvaluationError("产物目录尚未配置", 503)
    root = Path(root_value).resolve()
    directory = (root / str(record.id)).resolve()
    path = (directory / artifact_path).resolve()
    if (not directory.is_relative_to(root) or not path.is_relative_to(directory)
            or Path(artifact_path).is_absolute() or not path.is_file()):
        raise EvaluationError("产物不存在", 404)
    response = send_file(path, as_attachment=True, download_name=path.name, mimetype="application/octet-stream")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-store"
    return response
