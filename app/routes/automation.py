"""
自动化任务管理路由。

作者: yandc
创建时间: 2026-01-20
"""
import secrets
import math
from app.services import automation_plans

from flask import request, jsonify
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.base import db
from app.models.automation import (
    AutomationTask,
    AutomationTaskCase,
    generate_task_no,
)
from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.env_variable import Environment
from app.utils.permission import check_project_permission, require_permission, get_current_user, has_project_permission
from app.services.scheduler_service import SchedulerService
from app.services.automation_executor import AutomationExecutor, DuplicateExecutionError
from app.schemas.common import MessageResponseSchema

automation_blp = Blueprint(
    "automation",
    __name__,
    url_prefix="/api/projects/<int:project_id>/automations",
    description="自动化任务管理",
)

automation_exec_blp = Blueprint(
    "automation_exec",
    __name__,
    url_prefix="/api/automations",
    description="自动化任务执行",
)

# 向后兼容
automation_bp = automation_blp

from flask import current_app
from werkzeug.local import LocalProxy
from app.services import api_engine_host

# Route CRUD and startup restoration operate on the same application instance.
scheduler = LocalProxy(lambda: current_app.extensions["automation_scheduler"])


# =============================================================
# 工具函数
# =============================================================

def _body():
    value = request.get_json(silent=True)
    if value is None and not request.data:
        return {}
    if not isinstance(value, dict):
        raise automation_plans.invalid('请求体必须为 JSON 对象')
    return value


_VALID_FAIL_STRATEGY = {"continue", "stop"}


def _validate_folder(project_id, folder_id):
    """校验 folder 归属与 type=automation。返回 (ok, error_msg)。"""
    if folder_id is None:
        return True, None
    folder = ApiFolder.query.filter_by(
        id=folder_id, project_id=project_id
    ).first()
    if not folder:
        return False, "目录不存在"
    folder_type = folder.type or ApiFolder.TYPE_API
    if folder_type != ApiFolder.TYPE_AUTOMATION:
        return False, f"目录类型不匹配：期望 automation，实际 {folder_type}"
    return True, None


def _coerce_loop_count(value):
    """循环次数：>=1 的整数，缺省为 1。"""
    if value is None or value == "":
        return 1
    if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
        return None
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n >= 1 else None


def _coerce_interval(value):
    """间隔时间：>=0 的浮点，缺省为 0。"""
    if value is None or value == "":
        return 0.0
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) and v >= 0 and not isinstance(value, bool) else None


def _enrich_task_case(tc):
    base = tc.to_dict()
    kind = automation_plans.kind_of(tc)
    if kind not in {'api', 'case', 'case_mgmt'}:
        config = tc.config or {}
        labels = {'http': 'HTTP 请求', 'group': '步骤分组', 'if': '条件判断', 'for': '次数循环',
                  'foreach': '遍历循环', 'script': 'Python 脚本', 'database': '数据库操作', 'wait': '等待', 'scenario': '引用场景'}
        ref = {'kind': kind, 'name': tc.name or labels.get(kind, '步骤')}
        if kind == 'http':
            spec = config.get('request', {})
            ref.update(method=spec.get('method'), path=spec.get('url'),
                       assertions=sum(rule.get('enabled', True) is not False for rule in spec.get('assertions', [])),
                       pre_script=bool(spec.get('pre_script', {}).get('code')), post_script=bool(spec.get('post_script', {}).get('code')))
        elif kind == 'scenario':
            target = AutomationTask.query.filter_by(id=config.get('task_id'), project_id=tc.task.project_id,
                                                   status=1, is_deleted=0).first()
            ref.update(id=config.get('task_id'), missing=target is None)
            if target is not None:
                ref['name'] = tc.name or target.name
        base['ref'] = ref
        return base
    ref = {"kind": tc.ref_type, "id": getattr(tc, f"{tc.ref_type}_id", None)}
    from app.engine.api_engine.exceptions import LoaderError
    try:
        row = automation_plans.source(tc.ref_type, ref['id'], tc.task.project_id)
        spec = automation_plans.request_spec(tc.ref_type, row, tc.task.project_id)
        ref.update(name=tc.name or row.name, method=spec.method, path=spec.url,
                   api_id=row.id if tc.ref_type == "api" else row.api_id,
                   assertions=sum(rule.enabled for rule in spec.assertions),
                   pre_script=bool(spec.pre_script and spec.pre_script.get('enabled', True)),
                   post_script=bool(spec.post_script and spec.post_script.get('enabled', True)))
    except (api_engine_host.HostError, LoaderError, ValueError):
        ref.update(missing=True)
    base['ref'] = ref
    return base


@automation_blp.route("")
class AutomationsView(MethodView):
    """自动化任务列表与创建"""

    @automation_blp.response(200, MessageResponseSchema)
    @require_permission("automation:read")
    @check_project_permission('read')
    def get(self, project_id):
        """获取项目自动化任务列表（分页，按创建时间倒序）。

        支持 query 参数：
        - ``page`` / ``per_page``
        - ``keyword``：模糊匹配 name / task_no
        - ``folder_id``：精确过滤目录；传 ``"null"`` 表示未分类
        """
        page = request.args.get("page", 1, type=int)
        per_page = request.args.get("per_page", 20, type=int)
        keyword = (request.args.get("keyword") or "").strip()
        folder_id_raw = request.args.get("folder_id")

        query = AutomationTask.query.filter_by(
            project_id=project_id, is_deleted=0
        )

        if keyword:
            like = f"%{keyword}%"
            query = query.filter(
                (AutomationTask.name.ilike(like))
                | (AutomationTask.task_no.ilike(like))
            )

        if folder_id_raw is not None and folder_id_raw != "":
            if folder_id_raw in ("null", "0"):
                query = query.filter(AutomationTask.folder_id.is_(None))
            else:
                try:
                    fid = int(folder_id_raw)
                    query = query.filter(AutomationTask.folder_id == fid)
                except ValueError:
                    pass

        query = query.order_by(AutomationTask.created_at.desc())

        pagination = query.paginate(
            page=page, per_page=per_page, error_out=False
        )

        return jsonify({
            "code": 0,
            "data": [t.to_dict() for t in pagination.items],
            "total": pagination.total,
            "page": pagination.page,
            "per_page": pagination.per_page,
        })

    @automation_blp.response(200, MessageResponseSchema)
    @automation_blp.alt_response(
        500, schema=MessageResponseSchema, description="创建失败"
    )
    @require_permission("automation:create")
    @check_project_permission('create')
    def post(self, project_id):
        """创建自动化任务。"""
        data = _body()

        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            return jsonify({
                "code": 1,
                "message": "任务名称不能为空"
            }), 400

        # 校验名称唯一性
        existing = AutomationTask.query.filter_by(
            project_id=project_id, name=name, is_deleted=0
        ).first()
        if existing:
            return jsonify({
                "code": 1,
                "message": "任务名称已存在"
            }), 400

        # 校验环境存在性
        environment_id = data.get("environment_id")
        if environment_id is not None:
            env = Environment.query.get(environment_id)
            if not env or env.project_id != project_id:
                return jsonify({
                    "code": 1,
                    "message": "环境不存在"
                }), 404

        # 校验目录存在性 + 类型
        folder_id = data.get("folder_id")
        ok, msg = _validate_folder(project_id, folder_id)
        if not ok:
            return jsonify({"code": 1, "message": msg}), 400

        # 执行配置校验
        loop_count = _coerce_loop_count(data.get("loop_count"))
        if loop_count is None:
            return jsonify({
                "code": 1, "message": "循环次数必须为 >=1 的整数"
            }), 400

        interval_seconds = _coerce_interval(data.get("interval_seconds"))
        if interval_seconds is None:
            return jsonify({
                "code": 1, "message": "间隔时间必须为 >=0 的数字"
            }), 400

        fail_strategy = data.get("fail_strategy") or "continue"
        if fail_strategy not in _VALID_FAIL_STRATEGY:
            return jsonify({
                "code": 1,
                "message": f"失败策略不合法: {fail_strategy}",
            }), 400

        trigger_type = data.get("trigger_type", "manual")
        if trigger_type not in {"manual", "cron", "webhook"} or type(data.get("status", 1)) is not int or data.get("status", 1) not in (0, 1):
            raise automation_plans.invalid("触发方式或启用状态不合法")

        # Cron 表达式校验
        cron_expression = data.get("cron_expression")
        if trigger_type == "cron":
            if not cron_expression:
                return jsonify({
                    "code": 1,
                    "message": "Cron 表达式不能为空"
                }), 400
            if not SchedulerService.validate_cron(cron_expression):
                return jsonify({
                    "code": 1,
                    "message": "Cron 表达式格式无效"
                }), 400

        # Webhook 令牌生成
        webhook_token = None
        if trigger_type == "webhook":
            webhook_token = secrets.token_urlsafe(32)

        try:
            task = AutomationTask(
                task_no=generate_task_no(project_id),
                name=name,
                description=data.get("description"),
                project_id=project_id,
                folder_id=folder_id,
                trigger_type=trigger_type,
                cron_expression=cron_expression,
                webhook_token=webhook_token,
                environment_id=environment_id,
                loop_count=loop_count,
                fail_strategy=fail_strategy,
                interval_seconds=interval_seconds,
                status=data.get("status", 1),
            )
            db.session.add(task)
            db.session.commit()

            # 注册 cron 调度
            if task.status == 1 and trigger_type == "cron" and cron_expression:
                scheduler.add_cron_job(task.id, cron_expression)

            return jsonify({
                "code": 0,
                "message": "创建成功",
                "data": task.to_dict(),
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"创建失败: {str(e)}"
            }), 500


@automation_blp.route("/<int:task_id>")
class AutomationDetailView(MethodView):
    """自动化任务详情、更新与删除"""

    @automation_blp.response(200, MessageResponseSchema)
    @require_permission("automation:read")
    @check_project_permission('read')
    def get(self, project_id, task_id):
        """获取任务详情（含关联用例/接口信息）。"""
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).first()
        if not task:
            return jsonify({
                "code": 1,
                "message": "自动化任务不存在"
            }), 404

        task_dict = task.to_dict()
        task_dict['permissions'] = {action: has_project_permission(get_current_user(), project_id, f'automation:{action}')
                                    for action in ('read', 'update', 'execute', 'delete')}
        if task_dict['permissions']['update'] and task.trigger_type == 'webhook':
            task_dict['webhook_token'] = task.webhook_token
        task_dict['scheduler_timezone'] = str(scheduler.scheduler.timezone)

        # 附带关联用例/接口信息
        task_cases = AutomationTaskCase.query.filter_by(
            task_id=task.id
        ).order_by(AutomationTaskCase.sort_order.asc(), AutomationTaskCase.id.asc()).all()
        task_dict["cases"] = [_enrich_task_case(tc) for tc in task_cases]

        return jsonify({"code": 0, "data": task_dict})

    @automation_blp.response(200, MessageResponseSchema)
    @automation_blp.alt_response(
        500, schema=MessageResponseSchema, description="更新失败"
    )
    @require_permission("automation:update")
    @check_project_permission('update')
    def put(self, project_id, task_id):
        """更新自动化任务。"""
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).first()
        if not task:
            return jsonify({
                "code": 1,
                "message": "自动化任务不存在"
            }), 404

        data = _body()

        # 名称唯一性校验（如果更新了名称）
        new_name = data.get("name")
        if "name" in data and (not isinstance(new_name, str) or not new_name.strip() or len(new_name) > 200):
            raise automation_plans.invalid("任务名称必须为 1～200 个字符")
        if new_name and new_name != task.name:
            dup = AutomationTask.query.filter_by(
                project_id=project_id, name=new_name, is_deleted=0
            ).first()
            if dup:
                return jsonify({
                    "code": 1,
                    "message": "任务名称已存在"
                }), 400

        # 校验环境存在性
        environment_id = data.get("environment_id")
        if "environment_id" in data and environment_id is not None:
            env = Environment.query.get(environment_id)
            if not env or env.project_id != project_id:
                return jsonify({
                    "code": 1,
                    "message": "环境不存在"
                }), 404

        # 校验目录归属
        if "folder_id" in data:
            ok, msg = _validate_folder(project_id, data.get("folder_id"))
            if not ok:
                return jsonify({"code": 1, "message": msg}), 400

        # 执行配置校验
        if "loop_count" in data:
            lc = _coerce_loop_count(data.get("loop_count"))
            if lc is None:
                return jsonify({
                    "code": 1, "message": "循环次数必须为 >=1 的整数",
                }), 400
            data["loop_count"] = lc

        if "interval_seconds" in data:
            iv = _coerce_interval(data.get("interval_seconds"))
            if iv is None:
                return jsonify({
                    "code": 1, "message": "间隔时间必须为 >=0 的数字",
                }), 400
            data["interval_seconds"] = iv

        if "fail_strategy" in data:
            fs = data.get("fail_strategy") or "continue"
            if fs not in _VALID_FAIL_STRATEGY:
                return jsonify({
                    "code": 1,
                    "message": f"失败策略不合法: {fs}",
                }), 400
            data["fail_strategy"] = fs

        new_trigger = data.get("trigger_type")
        new_cron = data.get("cron_expression")

        # Cron 表达式校验
        effective_trigger = new_trigger if new_trigger is not None else task.trigger_type
        if effective_trigger not in {"manual", "cron", "webhook"} or ("status" in data and (type(data["status"]) is not int or data["status"] not in (0, 1))):
            raise automation_plans.invalid("触发方式或启用状态不合法")
        if effective_trigger == "cron":
            effective_cron = (
                new_cron if new_cron is not None
                else task.cron_expression
            )
            if not effective_cron or not SchedulerService.validate_cron(
                effective_cron
            ):
                return jsonify({
                    "code": 1,
                    "message": "Cron 表达式格式无效"
                }), 400

        try:
            old_trigger = task.trigger_type

            # 更新简单字段
            for field in [
                "name", "description", "trigger_type",
                "cron_expression", "environment_id", "status",
                "folder_id", "loop_count", "fail_strategy",
                "interval_seconds",
            ]:
                if field in data:
                    setattr(task, field, data[field])

            # Webhook 令牌：切换到 webhook 时生成
            if (
                new_trigger == "webhook"
                and old_trigger != "webhook"
            ):
                task.webhook_token = secrets.token_urlsafe(32)

            db.session.commit()

            # 调度器只读取已经提交的任务配置
            effective_trigger = task.trigger_type
            if task.status == 1 and effective_trigger == "cron" and task.cron_expression:
                scheduler.add_cron_job(
                    task.id, task.cron_expression
                )
            elif old_trigger == "cron":
                scheduler.remove_job(task.id)

            return jsonify({
                "code": 0,
                "message": "更新成功",
                "data": task.to_dict(),
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"更新失败: {str(e)}"
            }), 500

    @automation_blp.response(200, MessageResponseSchema)
    @automation_blp.alt_response(
        500, schema=MessageResponseSchema, description="删除失败"
    )
    @require_permission("automation:delete")
    @check_project_permission('delete')
    def delete(self, project_id, task_id):
        """软删除任务，保留历史执行证据。"""
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).first()
        if not task:
            return jsonify({
                "code": 1,
                "message": "自动化任务不存在"
            }), 404

        try:
            task.is_deleted = 1
            db.session.commit()

            # 保留历史执行证据；删除任务只阻止未来执行。

            # 如果是 cron 类型，移除调度
            if task.trigger_type == "cron":
                scheduler.remove_job(task.id)

            db.session.commit()
            return jsonify({
                "code": 0,
                "message": "删除成功"
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"删除失败: {str(e)}"
            }), 500


# ---- 用例/接口关联管理 ----


@automation_blp.route("/<int:task_id>/cases")
class AutomationCasesView(MethodView):
    """自动化任务关联用例/接口列表与导入"""

    @automation_blp.response(200, MessageResponseSchema)
    @require_permission("automation:read")
    @check_project_permission('read')
    def get(self, project_id, task_id):
        """获取关联的接口/用例列表（按 sort_order）。"""
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).first()
        if not task:
            return jsonify({"code": 1, "message": "自动化任务不存在"}), 404

        task_cases = AutomationTaskCase.query.filter_by(
            task_id=task.id
        ).order_by(AutomationTaskCase.sort_order.asc(), AutomationTaskCase.id.asc()).all()

        return jsonify({
            "code": 0,
            "data": [_enrich_task_case(tc) for tc in task_cases],
        })

    @automation_blp.response(200, MessageResponseSchema)
    @automation_blp.alt_response(
        400, schema=MessageResponseSchema, description="参数错误"
    )
    @require_permission("automation:update")
    @check_project_permission('update')
    def post(self, project_id, task_id):
        """批量导入接口/用例到任务。

        请求体示例：
        ```json
        {
          "items": [
            {"kind": "api", "id": 12},
            {"kind": "case", "id": 8}
          ],
          "append": true
        }
        ```
        - ``append=true``（默认）：追加到末尾
        - ``append=false``：先清空再写入
        """
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).with_for_update().first()
        if not task:
            return jsonify({"code": 1, "message": "自动化任务不存在"}), 404

        data = _body()
        try:
            created = automation_plans.import_steps(task, data.get("items"), data.get("append", True),
                                                    data.get('parent_id'), data.get('branch', 'children'))
            db.session.commit()
            return jsonify({"code": 0, "data": [_enrich_task_case(row) for row in created]})
        except Exception:
            db.session.rollback()
            raise


@automation_blp.route("/<int:task_id>/cases/order")
class AutomationCasesOrderView(MethodView):
    """重新设置任务关联用例的执行顺序"""

    @automation_blp.response(200, MessageResponseSchema)
    @require_permission("automation:update")
    @check_project_permission('update')
    def put(self, project_id, task_id):
        """批量调整 sort_order。

        请求体：``{"order": [{"id": 1, "sort_order": 1}, ...]}``
        """
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).with_for_update().first()
        if not task:
            return jsonify({"code": 1, "message": "自动化任务不存在"}), 404

        data = _body()
        try:
            automation_plans.reorder_steps(task, data.get("order"))
            db.session.commit()
            return jsonify({"code": 0, "message": "排序已更新"})
        except Exception:
            db.session.rollback()
            raise


@automation_blp.route("/<int:task_id>/cases/<int:case_row_id>")
class AutomationCaseDetailView(MethodView):
    """删除单条任务关联用例"""

    @require_permission("automation:update")
    @check_project_permission('update')
    def patch(self, project_id, task_id, case_row_id):
        task = AutomationTask.query.filter_by(id=task_id, project_id=project_id, is_deleted=0).with_for_update().first_or_404()
        row = AutomationTaskCase.query.filter_by(task_id=task.id, id=case_row_id).first_or_404()
        data = _body()
        try:
            automation_plans.update_step(task, row, data)
            db.session.commit()
            return jsonify(code=0, data=_enrich_task_case(row))
        except Exception:
            db.session.rollback()
            raise

    @automation_blp.response(200, MessageResponseSchema)
    @require_permission("automation:update")
    @check_project_permission('update')
    def delete(self, project_id, task_id, case_row_id):
        """删除一条任务关联记录。"""
        task = AutomationTask.query.filter_by(
            id=task_id, project_id=project_id, is_deleted=0
        ).with_for_update().first()
        if not task:
            return jsonify({"code": 1, "message": "自动化任务不存在"}), 404

        tc = AutomationTaskCase.query.filter_by(
            id=case_row_id, task_id=task.id
        ).first()
        if not tc:
            return jsonify({"code": 1, "message": "关联记录不存在"}), 404

        try:
            automation_plans.delete_step(task, tc)
            db.session.commit()
            return jsonify({"code": 0, "message": "删除成功"})
        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1, "message": f"删除失败: {str(e)}",
            }), 500


# ---- 执行相关路由 (automation_exec_blp) ----

executor = AutomationExecutor()


@automation_exec_blp.route("/<int:task_id>/execute")
class AutomationExecuteView(MethodView):
    """手动触发自动化任务执行"""

    @automation_exec_blp.response(200, MessageResponseSchema)
    @require_permission("automation:execute")
    def post(self, task_id):
        """手动触发执行自动化任务。"""
        task = AutomationTask.query.filter_by(
            id=task_id, is_deleted=0
        ).first()
        if not task:
            return jsonify({
                "code": 1,
                "message": "自动化任务不存在"
            }), 404

        actor = api_engine_host.require_project_access(task.project_id, execute=True)
        data = _body()
        environment_id = data.get("environment_id")

        try:
            if data.get("execution_version") == "2.0":
                record, created = executor.submit_task(task_id, environment_id=environment_id,
                    actor_key=actor, idempotency_key=request.headers.get("Idempotency-Key") or data.get("idempotency_key"))
                return jsonify({"code": 0, "message": "执行已接受", "data": {
                    **record.to_dict(include_result=True), "accepted": record.state in api_engine_host.ACTIVE,
                    "reused": not created}}), 202 if record.state in api_engine_host.ACTIVE else 200
            execution = executor.execute_task(
                task_id, environment_id=environment_id, actor_key=actor,
                idempotency_key=request.headers.get("Idempotency-Key") or data.get("idempotency_key")
            )
            return jsonify({
                "code": 0,
                "message": "执行结果已返回",
                "data": api_engine_host.legacy_execution_data(execution),
            })
        except DuplicateExecutionError:
            return jsonify({
                "code": 1,
                "message": "任务正在执行中，请勿重复触发"
            }), 409


@automation_exec_blp.route("/<int:task_id>/cancel")
class AutomationCancelView(MethodView):
    """取消自动化任务执行"""

    @automation_exec_blp.response(200, MessageResponseSchema)
    @require_permission("automation:execute")
    def post(self, task_id):
        """取消正在执行的自动化任务。"""
        task = AutomationTask.query.filter_by(
            id=task_id
        ).first()
        if not task:
            return jsonify({
                "code": 1,
                "message": "自动化任务不存在"
            }), 404

        api_engine_host.require_project_access(task.project_id, execute=True)
        data = _body()
        run_id = data.get("run_id")
        if not run_id:
            raise api_engine_host.HostError("run_id_required", "取消必须指定 run_id；先查询运行记录")
        record = api_engine_host.get_run(run_id)
        if record.task_id != task_id or record.project_id != task.project_id:
            raise api_engine_host.HostError("forbidden_run", "运行不属于当前任务", 403)
        record = api_engine_host.cancel(run_id)
        return jsonify({"code": 0, "message": "取消请求已接受" if record.state == "cancelling" else "运行已停止",
                        "data": record.to_dict()})


from app.routes.automation_workspace import register_workspace_routes
register_workspace_routes(automation_blp)
