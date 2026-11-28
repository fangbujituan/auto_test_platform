"""Read requirements linked to any supported case or bug entry point."""
from flask import jsonify, request
from flask_smorest import Blueprint

from app.services.requirement_links import linked_requirements
from app.services.requirement_service import RequirementInputError
from app.utils.permission import login_required


requirement_links_blp = Blueprint("requirement_links", __name__, url_prefix="/api/requirement-links")


@requirement_links_blp.errorhandler(RequirementInputError)
def input_error(error):
    return jsonify(code=error.status, message=str(error), field=error.field), error.status


@requirement_links_blp.route("/<string:kind>/<int:target_id>", methods=["GET"])
@login_required
def requirements_for_target(kind, target_id):
    return jsonify(code=0, data=linked_requirements(kind, target_id, request.args))
