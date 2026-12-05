"""
API接口管理路由。

作者: yandc
创建时间: 2026-01-16
"""
from flask import request, jsonify, current_app
from uuid import uuid4
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.base import db
from app.models.env_variable import Environment, PrefixUrl
from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.utils.permission import login_required, check_project_permission, validate_project_reference
from app.engine.api_engine import (
    ApiEngineError,
    InvalidRequestSpecError,
    LoaderError,
    StepResult,
    get_api_engine,
)
from app.schemas.common import MessageResponseSchema
from app.services import api_engine_host as host
from app.services.api_field_descriptions import validate_field_descriptions

api_blp = Blueprint(
    "api", __name__,
    url_prefix="/api/projects/<int:project_id>/apis",
    description="API接口管理"
)

# 向后兼容
api_bp = api_blp


@api_blp.route('/script-database-connections')
class ScriptDatabaseConnectionsView(MethodView):
    @login_required
    @check_project_permission('read')
    def get(self, project_id):
        """List project connection labels without exposing deployment secrets."""
        from app.services.automation_plans import database_connections
        values = [{'id': key, 'name': value.get('name') if isinstance(value.get('name'), str) and value['name'].strip() else key}
                  for key, value in database_connections(project_id).items()
                  if isinstance(key, str) and key and isinstance(value, dict)
                  and isinstance(value.get('url'), str) and value['url'].strip()]
        return jsonify(code=0, data=values)


@api_blp.route("")
class ApisView(MethodView):
    """API接口列表与创建"""

    @api_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self, project_id):
        """获取项目的所有API接口。"""
        category = request.args.get('category')
        status = request.args.get('status', type=int)
        keyword = request.args.get('keyword')

        query = Api.query.filter_by(project_id=project_id)

        if category:
            query = query.filter_by(category=category)
        if status is not None:
            query = query.filter_by(status=status)
        if keyword:
            query = query.filter(
                db.or_(
                    Api.name.like(f'%{keyword}%'),
                    Api.path.like(f'%{keyword}%'),
                    Api.description.like(f'%{keyword}%')
                )
            )

        apis = query.order_by(Api.created_at.desc()).all()

        return jsonify({
            "code": 0,
            "data": [api.to_dict() for api in apis]
        })

    @api_blp.response(200, MessageResponseSchema)
    @api_blp.alt_response(500, schema=MessageResponseSchema, description="创建失败")
    @login_required
    @check_project_permission('create')
    def post(self, project_id):
        """创建新的API接口。"""
        data = request.get_json()
        from app.services.api_script_config import validate_execution_config
        validate_execution_config(data)
        descriptions = validate_field_descriptions(data.get('field_descriptions', {}))
        validate_project_reference(ApiFolder, data.get("folder_id"), project_id)
        validate_project_reference(PrefixUrl, data.get("prefix_url_id"), project_id,
                                   parent_model=Environment, parent_key="environment_id")

        try:
            api = Api(
                name=data.get("name"),
                description=data.get("description"),
                project_id=project_id,
                folder_id=data.get("folder_id"),
                method=data.get("method", "GET"),
                path=data.get("path"),
                base_url=data.get("base_url"),
                headers=data.get("headers", {}),
                params=data.get("params", {}),
                body=data.get("body", {}),
                body_type=data.get("body_type", "json"),
                field_descriptions=descriptions,
                response_example=data.get("response_example", {}),
                prefix_url_id=data.get("prefix_url_id"),
                status=data.get("status", 1),
                category=data.get("category"),
                tags=data.get("tags", []),
                # api_engine 引擎能力字段（Phase 2 新增）
                pre_script=data.get("pre_script") or None,
                post_script=data.get("post_script") or None,
                assertions=data.get("assertions") or None,
                extracts=data.get("extracts") or None,
                timeout=data.get("timeout"),
            )

            db.session.add(api)
            db.session.commit()

            return jsonify({
                "code": 0,
                "message": "创建成功",
                "data": api.to_dict()
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"创建失败: {str(e)}"
            }), 500


@api_blp.route("/<int:api_id>")
class ApiDetailView(MethodView):
    """API接口详情、更新与删除"""

    @api_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self, project_id, api_id):
        """获取单个API接口详情。"""
        api = Api.query.filter_by(
            id=api_id, project_id=project_id
        ).first_or_404()
        return jsonify({"code": 0, "data": api.to_dict()})

    @api_blp.response(200, MessageResponseSchema)
    @api_blp.alt_response(500, schema=MessageResponseSchema, description="更新失败")
    @login_required
    @check_project_permission('update')
    def put(self, project_id, api_id):
        """更新API接口。"""
        api = Api.query.filter_by(
            id=api_id, project_id=project_id
        ).first_or_404()
        data = request.get_json()
        from app.services.api_script_config import validate_execution_config
        validate_execution_config(data)
        if 'field_descriptions' in data:
            data['field_descriptions'] = validate_field_descriptions(data['field_descriptions'])
        validate_project_reference(ApiFolder, data.get("folder_id"), project_id)
        validate_project_reference(PrefixUrl, data.get("prefix_url_id"), project_id,
                                   parent_model=Environment, parent_key="environment_id")

        try:
            for field in [
                "name", "description", "folder_id", "method", "path",
                "base_url", "headers", "params", "body", "body_type", "field_descriptions",
                "response_example", "prefix_url_id", "status", "category", "tags",
                # api_engine 引擎能力字段（Phase 2 新增）
                "assertions", "extracts", "timeout", "pre_script", "post_script",
            ]:
                if field in data:
                    setattr(api, field, data[field])

            db.session.commit()

            return jsonify({
                "code": 0,
                "message": "更新成功",
                "data": api.to_dict()
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"更新失败: {str(e)}"
            }), 500

    @api_blp.response(200, MessageResponseSchema)
    @api_blp.alt_response(500, schema=MessageResponseSchema, description="删除失败")
    @login_required
    @check_project_permission('delete')
    def delete(self, project_id, api_id):
        """删除API接口。"""
        api = Api.query.filter_by(
            id=api_id, project_id=project_id
        ).first_or_404()

        try:
            from app.models.case import TestCase
            if TestCase.query.filter_by(api_id=api.id).first() is not None:
                return jsonify({"code": 1, "message": "接口下还有用例，请先删除用例"}), 409
            db.session.delete(api)
            db.session.commit()
            return jsonify({"code": 0, "message": "删除成功"})

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"删除失败: {str(e)}"
            }), 500


@api_blp.route("/categories")
class ApiCategoriesView(MethodView):
    """API分类列表"""

    @api_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self, project_id):
        """获取项目中所有的API分类。"""
        categories = db.session.query(Api.category).filter(
            Api.project_id == project_id,
            Api.category.isnot(None)
        ).distinct().all()

        return jsonify({
            "code": 0,
            "data": [cat[0] for cat in categories if cat[0]]
        })


@api_blp.route("/run-sequence")
class ApiSequenceRunView(MethodView):
    """多接口顺序执行（编排）。

    body:
        {
          "api_ids":        [1, 2, 3],            # 必填，按数组顺序执行
          "environment_id": 5,                    # 可选
          "fail_strategy":  "continue" | "fail_fast",   # 可选，默认 continue
          "name":           "登录到下单流程",       # 可选，仅用于日志/报告
          "per_api_overrides": {1: {...}, 2: {...}},   # 可选，按 api_id 局部覆盖
          "initial_variables": {"foo": "bar"},    # 可选，初始变量
        }

    返回 ``CollectionResult.to_dict()`` 完整结构（含每步 StepResult）。
    """

    @api_blp.response(200, MessageResponseSchema)
    @api_blp.alt_response(400, schema=MessageResponseSchema, description="参数非法")
    @api_blp.alt_response(404, schema=MessageResponseSchema, description="接口不存在")
    @api_blp.alt_response(500, schema=MessageResponseSchema, description="执行失败")
    @login_required
    @check_project_permission('read')
    def post(self, project_id):
        """按顺序执行多接口；前一步抽取的字段可被后续步骤通过 {{var}} 引用。"""
        data = request.get_json() or {}
        api_ids = data.get('api_ids') or []
        if not isinstance(api_ids, list) or not api_ids:
            return jsonify({
                "code": 1,
                "message": "api_ids 必填且为非空数组",
            }), 400

        # per_api_overrides 在 JSON 中 key 是字符串，转回 int
        raw_overrides = data.get('per_api_overrides') or {}
        per_api_overrides = {}
        if isinstance(raw_overrides, dict):
            for k, v in raw_overrides.items():
                try:
                    per_api_overrides[int(k)] = v
                except (TypeError, ValueError):
                    return jsonify({
                        "code": 1,
                        "message": f"per_api_overrides key 必须能转为 int: {k!r}",
                    }), 400

        try:
            actor = host.require_project_access(project_id, execute=True)
            environment_id = host.resolve_environment(project_id, data.get("environment_id", host.DEFAULT_ENVIRONMENT))
            per_api_overrides = {
                int(api_id): host.request_with_project_defaults(project_id, per_api_overrides.get(int(api_id), {}),
                    api=Api.query.filter_by(id=int(api_id), project_id=project_id).first())
                for api_id in api_ids
            }
            if current_app.config.get("API_ENGINE_V2_ENABLED", False):
                payload = host.payload_for_apis([int(i) for i in api_ids], project_id,
                    overrides=per_api_overrides, mode=data.get("mode", "verify"), name=data.get("name"),
                    initial_variables=data.get("initial_variables"), fail_strategy=data.get("fail_strategy"))
                operation = host.submit if data.get("execution_version") == "2.0" else host.run_sync
                record, created = operation(payload, project_id=project_id, actor_key=actor,
                    environment_id=environment_id, source={"type": "api_sequence", "ids": api_ids},
                    idempotency_key=request.headers.get("Idempotency-Key") or data.get("idempotency_key") or (None if data.get("execution_version") == "2.0" else uuid4().hex))
                value = record.to_dict(include_result=True) if data.get("execution_version") == "2.0" or record.state in host.ACTIVE else record.result
                return jsonify({"code": 0, "data": value}), 202 if record.state in host.ACTIVE else 200
            engine = get_api_engine()
            collection_result = engine.run_api_sequence(
                api_ids=[int(i) for i in api_ids],
                project_id=project_id,
                environment_id=environment_id,
                fail_strategy=str(data.get('fail_strategy') or "continue"),
                name=str(data.get('name') or "api-sequence"),
                per_api_overrides=per_api_overrides or None,
                initial_variables=data.get('initial_variables') or None,
            )
            return jsonify({"code": 0, "data": collection_result.to_dict()})

        except host.HostError:
            raise
        except LoaderError as exc:
            return jsonify({"code": 1, "message": exc.message, "details": exc.details}), 404
        except InvalidRequestSpecError as exc:
            return jsonify({
                "code": 1,
                "message": f"参数非法: {exc.message}",
                "details": exc.details,
            }), 400
        except ApiEngineError as exc:
            return jsonify({
                "code": 1,
                "message": f"引擎异常: {exc.message}",
                "details": exc.details,
            }), 500
        except Exception as e:
            return jsonify({
                "code": 1,
                "message": f"执行失败: {str(e)}"
            }), 500


@api_blp.route("/<int:api_id>/test")
class ApiTestView(MethodView):
    """API接口测试。

    内部委托给 ``app.engine.api_engine.ApiEngine.run_single_api``，再把
    引擎产出的 ``StepResult`` 翻译成与历史前端契约一致的 JSON 结构，
    并附加引擎独有字段（``assertions / extracts / warnings / run_id`` 等）。
    """

    @api_blp.response(200, MessageResponseSchema)
    @api_blp.alt_response(500, schema=MessageResponseSchema, description="测试失败")
    @login_required
    @check_project_permission('read')
    def post(self, project_id, api_id):
        """测试执行API接口。"""
        # 路径合法性校验保留（404 by 老语义）
        Api.query.filter_by(
            id=api_id, project_id=project_id
        ).first_or_404()
        return _test_api_request(project_id, request.get_json() or {}, api_id=api_id)


@api_blp.route("/test")
class ApiDraftTestView(MethodView):
    """Debug the editor's current request without creating an API or case."""

    @api_blp.response(200, MessageResponseSchema)
    @api_blp.alt_response(500, schema=MessageResponseSchema, description="测试失败")
    @login_required
    @check_project_permission('read')
    def post(self, project_id):
        return _test_api_request(project_id, request.get_json() or {})


def _validate_draft_environment(project_id, data):
    # The legacy inline adapter reads prefixes directly, so scope them before
    # either engine can resolve variables or send a request.
    environment_id = data.get("environment_id")
    if environment_id is not None:
        if isinstance(environment_id, bool) or not isinstance(environment_id, int) or environment_id <= 0:
            raise host.HostError("invalid_environment", "environment_id 必须为正整数", 422)
        environment = db.session.get(Environment, environment_id)
        if environment is None or environment.project_id != project_id:
            raise host.HostError("forbidden_environment", "环境不属于当前项目", 403)
    prefix_id = data.get("prefix_url_id")
    if prefix_id is not None:
        if isinstance(prefix_id, bool) or not isinstance(prefix_id, int) or prefix_id <= 0:
            raise host.HostError("invalid_prefix", "prefix_url_id 必须为正整数", 422)
        prefix = PrefixUrl.query.join(Environment).filter(
            PrefixUrl.id == prefix_id, Environment.project_id == project_id).first()
        if prefix is None or (environment_id is not None and prefix.environment_id != environment_id):
            raise host.HostError("forbidden_prefix", "前置 URL 不属于当前项目或所选环境", 403)


def _draft_request_payload(data):
    # Whitelist the same fields as saved-API debugging; never trust source IDs.
    payload = _extract_overrides(data)
    payload["url"] = payload.pop("path", "") or "/"
    payload["method"] = payload.get("method") or "GET"
    return payload


def _test_api_request(project_id, data, *, api_id=None):
    """Share execution, response evidence and errors for saved and draft APIs."""
    capture_request = _request_snapshot_requested(data)

    try:
        actor = host.require_project_access(project_id, execute=True)
        data = {**data, "environment_id": host.resolve_environment(
            project_id, data.get("environment_id", host.DEFAULT_ENVIRONMENT))}
        api = Api.query.filter_by(id=api_id, project_id=project_id).first() if api_id is not None else None
        data.update(host.request_with_project_defaults(project_id, _extract_overrides(data), api=api))
        draft = api_id is None
        if draft:
            _validate_draft_environment(project_id, data)
            inline = _draft_request_payload(data)
        if current_app.config.get("API_ENGINE_V2_ENABLED", False):
            if draft:
                from app.engine.api_engine.loaders.inline_request_loader import InlineRequestLoader
                item = InlineRequestLoader().load_request(inline).to_dict()
                item["step_id"] = "api-draft"
                payload = {"schema_version": "2.0", "name": "api-draft", "mode": data.get("mode", "debug"),
                           "requests": [item]}
            else:
                payload = host.payload_for_apis([api_id], project_id, mode=data.get("mode", "debug"),
                                               overrides={api_id: _extract_overrides(data)})
            asynchronous = data.get("execution_version") == "2.0" and not capture_request
            operation = host.submit if asynchronous else host.run_sync
            record, created = operation(payload, project_id=project_id, actor_key=actor,
                environment_id=data.get("environment_id"),
                source={"type": "api_draft"} if draft else {"type": "api", "id": api_id},
                idempotency_key=request.headers.get("Idempotency-Key") or data.get("idempotency_key") or (None if asynchronous else uuid4().hex),
                **({"capture_request": True} if capture_request else {}))
            if asynchronous or record.state in host.ACTIVE:
                result = record.to_dict(include_result=True)
                if capture_request:
                    result.update(_request_snapshot_fields(getattr(record, "_request_snapshot", None)))
                return jsonify({"code": 0, "data": result}), 202 if record.state in host.ACTIVE else 200
            return jsonify({"code": 0, "data": _managed_to_legacy_response(record, include_request_snapshot=capture_request)})
        engine = get_api_engine()
        if draft:
            step = engine.run_inline_request(payload=inline, project_id=project_id,
                                             environment_id=data.get("environment_id"))
        else:
            step = engine.run_single_api(
                api_id=api_id,
                project_id=project_id,
                environment_id=data.get('environment_id'),
                overrides=_extract_overrides(data),
            )
        return jsonify({"code": 0, "data": _step_to_legacy_response(step, include_request_snapshot=capture_request)})

    except host.HostError as exc:
        errors = exc.details.get("errors", [])
        if (data.get("mode", "debug") == "debug" and exc.code == "invalid_spec"
                and len(errors) == 1 and errors[0].get("code") == "missing_base_url"):
            return _missing_api_target_response(errors[0], include_request_snapshot=capture_request)
        raise
    except LoaderError as exc:
        return jsonify({"code": 1, "message": exc.message}), 404
    except InvalidRequestSpecError as exc:
        if data.get("mode", "debug") == "debug" and exc.details.get("code") == "missing_base_url":
            return _missing_api_target_response(exc.details, include_request_snapshot=capture_request)
        return jsonify({
            "code": 1,
            "message": f"接口配置非法: {exc.message}",
            "details": exc.details,
        }), 400
    except ApiEngineError as exc:
        return jsonify({
            "code": 1,
            "message": f"引擎异常: {exc.message}",
            "details": exc.details,
        }), 500
    except Exception as e:
        # 兜底：与老路由完全相同的错误格式
        return jsonify({
            "code": 1,
            "message": f"测试失败: {str(e)}"
        }), 500

# ----------------------------------------------------------------------
# 引擎结果 → 老前端响应结构的翻译层
# ----------------------------------------------------------------------

# 前端"调试时临时改 X"的字段白名单，转成 ApiModelLoader.overrides 的 key
_OVERRIDE_FIELDS = (
    "method", "path", "base_url", "headers", "params", "body", "body_type",
    "timeout", "allow_redirects", "prefix_url_id", "name", "assertions", "extracts", "pre_script", "post_script",
)


def _request_snapshot_requested(data):
    if not isinstance(data, dict):
        raise host.HostError("invalid_request", "请求体必须是 JSON 对象")
    enabled = data.get("include_request_snapshot", False)
    if not isinstance(enabled, bool):
        raise host.HostError("invalid_request_snapshot", "include_request_snapshot 必须为布尔值")
    return enabled


def _request_snapshot_fields(snapshot):
    return {"request_snapshot": snapshot, "request_snapshot_available": snapshot is not None}


def _missing_api_target_response(details, *, include_request_snapshot=False):
    """A debug operation completed without sending a request; it did not pass."""
    return jsonify({"code": 0, "data": {
        "execution_status": "not_executed", "success": False, "passed": False,
        "effective_mode": "debug", "verdict": "unverified", "gate": "blocked",
        "request": None, "response": None, "duration": 0,
        "assertions": [], "extracts": [], "warnings": [],
        "error": {
            "type": "configuration_error",
            "message": "未发送：请填写基础 URL，或选择已配置前置 URL 的环境。",
            "details": {key: details[key] for key in ("code", "phase", "field_path") if key in details},
        },
        **(_request_snapshot_fields(None) if include_request_snapshot else {}),
    }})


def _extract_overrides(data: dict) -> dict:
    """从前端请求体里挑出会覆盖 apis 表字段的部分。"""
    overrides: dict = {}
    for field in _OVERRIDE_FIELDS:
        if field in data:
            overrides[field] = data[field]
    return overrides


def _step_to_legacy_response(step: StepResult, *, include_request_snapshot=False) -> dict:
    """把 ``StepResult`` 翻译成老路由 ``ApiTestView.post`` 的响应字段。

    保证字段名/类型完全一致：``success / request / response / error / duration / timestamp``，
    再附加引擎独有的 ``assertions / extracts / warnings / passed / run_id``。
    """
    from app.engine.api_engine.security import Redactor

    # Keep the run's redaction context and JSON-safe byte representation when
    # adapting real transport evidence to the legacy HTTP response.
    redactor = getattr(step, "_redactor", None) or Redactor()
    snapshot = redactor.sanitize(step.to_dict())
    request_payload = snapshot["request"] if snapshot["request"] is not None else {
        "method": "", "url": "", "headers": {}, "params": {}, "body": None, "body_type": "json",
    }

    # 老 RequestFactory.execute 的 response 字段不含 elapsed_ms；为了向后兼容剔除掉
    response_payload = None
    if snapshot["response"] is not None:
        response_payload = dict(snapshot["response"])
        response_payload.pop("elapsed_ms", None)

    error_payload = None
    if snapshot["error"]:
        error_payload = {"type": snapshot["error_type"], "message": snapshot["error"]}

    legacy = {
        "success": snapshot["response"] is not None and snapshot["error"] is None,
        "request": request_payload,
        "response": response_payload,
        "error": error_payload,
        "duration": round(step.duration, 3),
        "timestamp": step.started_at.strftime("%Y-%m-%d %H:%M:%S"),
        # === 新引擎能力字段（前端可选消费）===
        "passed": step.passed,
        "scripts": snapshot["scripts"],
        "verdict": step.status,
        "assertions": snapshot["assertions"],
        "extracts": snapshot["extracts"],
        "warnings": snapshot["warnings"],
    }
    if include_request_snapshot:
        legacy.update(_request_snapshot_fields(step.request.to_snapshot() if step.request else None))
    return legacy


def _managed_to_legacy_response(record, *, include_request_snapshot=False):
    result = record.to_dict(include_result=True)["result"] or {}
    steps = result.get("steps", [])
    step = steps[0] if steps else {}
    value = {"success": step.get("response") is not None, "request": step.get("request"),
            "response": step.get("response"), "error": {"type": step.get("error_type"), "message": step.get("error")} if step.get("error") else None,
            "duration": step.get("duration"), "timestamp": step.get("started_at"),
            "passed": step.get("status") == "passed", "assertions": step.get("assertions", []),
            "extracts": step.get("extracts", []), "scripts": step.get("scripts", []), "run_id": record.run_id,
            "lifecycle": result.get("lifecycle"), "verdict": result.get("verdict"),
            "report_status": result.get("report_status"), "gate": result.get("gate"),
            "effective_mode": record.effective_mode}
    if include_request_snapshot:
        value.update(_request_snapshot_fields(getattr(record, "_request_snapshot", None)))
    return value


def _derived_case(project_id, api_id, case_id):
    from app.models.case import TestCase
    return TestCase.query.filter_by(id=case_id, api_id=api_id, project_id=project_id).first_or_404()


@api_blp.errorhandler(host.HostError)
def _api_host_error(error):
    return jsonify({"code": 1, "message": error.message, "error": error.to_dict()}), error.status


@api_blp.route("/<int:api_id>/cases")
class ApiCasesView(MethodView):
    @login_required
    @check_project_permission('read')
    def get(self, project_id, api_id):
        from app.models.case import TestCase
        from app.services.api_cases import serialize_case
        api = Api.query.filter_by(id=api_id, project_id=project_id).first_or_404()
        cases = TestCase.query.filter_by(api_id=api_id, project_id=project_id).order_by(TestCase.sort_order, TestCase.id).all()
        return jsonify({"code": 0, "data": [serialize_case(case, api) for case in cases]})

    @login_required
    @check_project_permission('create')
    def post(self, project_id, api_id):
        from app.services.api_cases import save_case, serialize_case
        api = Api.query.filter_by(id=api_id, project_id=project_id).with_for_update().first_or_404()
        case = save_case(api, request.get_json(silent=True))
        db.session.commit()
        return jsonify({"code": 0, "message": "用例保存成功", "data": serialize_case(case, api)}), 201


@api_blp.route("/<int:api_id>/cases/<int:case_id>")
class ApiCaseDetailView(MethodView):
    @login_required
    @check_project_permission('read')
    def get(self, project_id, api_id, case_id):
        return jsonify({"code": 0, "data": _derived_case(project_id, api_id, case_id).to_dict()})

    @login_required
    @check_project_permission('update')
    def put(self, project_id, api_id, case_id):
        from app.services.api_cases import save_case, serialize_case
        api = Api.query.filter_by(id=api_id, project_id=project_id).with_for_update().first_or_404()
        case = _derived_case(project_id, api_id, case_id)
        save_case(api, request.get_json(silent=True), case)
        db.session.commit()
        return jsonify({"code": 0, "message": "用例保存成功", "data": serialize_case(case, api)})

    @login_required
    @check_project_permission('delete')
    def delete(self, project_id, api_id, case_id):
        from app.services.api_cases import delete_case
        delete_case(_derived_case(project_id, api_id, case_id))
        db.session.commit()
        return jsonify({"code": 0, "message": "用例已删除"})


@api_blp.route("/<int:api_id>/cases/<int:case_id>/test")
class ApiCaseTestView(MethodView):
    @login_required
    @check_project_permission('read')
    def post(self, project_id, api_id, case_id):
        from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
        from app.services.api_cases import validate_request
        case = _derived_case(project_id, api_id, case_id)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise host.HostError("invalid_case", "请求体必须是 JSON 对象")
        capture_request = _request_snapshot_requested(data)
        actor = host.require_project_access(project_id, execute=True)
        data = {**data, "environment_id": host.resolve_environment(
            project_id, data.get("environment_id", host.DEFAULT_ENVIRONMENT))}
        overrides = validate_request(data.get("request", {}), project_id)
        effective = {**(case.request_overrides or {}), **overrides}
        defaults = host.request_with_project_defaults(project_id, effective,
            api=Api.query.filter_by(id=api_id, project_id=project_id).first())
        overrides.update(timeout=defaults["timeout"], allow_redirects=defaults["allow_redirects"])
        try:
            spec = TestCaseLoader().load_request(case=case, overrides=overrides)
            spec.step_id = f"case-{case.id}-0"
            payload = {"schema_version": "2.0", "name": case.name,
                       "mode": data.get("mode", "debug"), "requests": [spec.to_dict()]}
            if current_app.config.get("API_ENGINE_V2_ENABLED", False):
                asynchronous = data.get("execution_version") == "2.0" and not capture_request
                operation = host.submit if asynchronous else host.run_sync
                record, _ = operation(payload, project_id=project_id, actor_key=actor,
                    environment_id=data.get("environment_id"), source={"type": "test_cases", "id": case.id},
                    idempotency_key=request.headers.get("Idempotency-Key") or data.get("idempotency_key") or
                    (None if asynchronous else uuid4().hex), **({"capture_request": True} if capture_request else {}))
                if asynchronous or record.state in host.ACTIVE:
                    result = record.to_dict(include_result=True)
                    if capture_request:
                        result.update(_request_snapshot_fields(getattr(record, "_request_snapshot", None)))
                    return jsonify({"code": 0, "data": result}), 202 if record.state in host.ACTIVE else 200
                return jsonify({"code": 0, "data": _managed_to_legacy_response(record, include_request_snapshot=capture_request)})
            step = get_api_engine().run_case_request(case=case, overrides=overrides,
                                                    environment_id=data.get("environment_id"))
            return jsonify({"code": 0, "data": _step_to_legacy_response(step, include_request_snapshot=capture_request)})
        except host.HostError as exc:
            errors = exc.details.get("errors", [])
            if (data.get("mode", "debug") == "debug" and exc.code == "invalid_spec"
                    and len(errors) == 1 and errors[0].get("code") == "missing_base_url"):
                return _missing_api_target_response(errors[0], include_request_snapshot=capture_request)
            raise
        except LoaderError as exc:
            raise host.HostError("case_not_found", exc.message, 404) from exc
        except InvalidRequestSpecError as exc:
            if data.get("mode", "debug") == "debug" and exc.details.get("code") == "missing_base_url":
                return _missing_api_target_response(exc.details, include_request_snapshot=capture_request)
            raise host.HostError("invalid_spec", exc.message, 400, exc.details) from exc
        except ApiEngineError as exc:
            raise host.HostError("engine_error", exc.message, 500, exc.details) from exc
