"""Lightweight full-query requirement projections for board, timeline and hierarchy."""
from flask import g, jsonify, request
from flask_smorest import Blueprint

from app.services.requirement_projection import projection
from app.services.requirement_service import RequirementInputError
from app.utils.permission import check_project_permission, login_required

requirement_projection_blp = Blueprint("requirement_projection", __name__,
    url_prefix="/api/requirements", description="需求完整查询视图")


@requirement_projection_blp.errorhandler(RequirementInputError)
def input_error(error):
    return jsonify(code=error.status, message=str(error), field=error.field), error.status


@requirement_projection_blp.route("/projection", methods=["GET"])
@login_required
@check_project_permission("read")
def get_projection():
    return jsonify(code=0, data=projection(request.args, request.args.get("project_id", type=int), g.current_user))
