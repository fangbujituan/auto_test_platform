"""
Flask应用工厂。

作者: yandc
创建时间: 2026-01-13
"""
import json
import os
import time
from dotenv import load_dotenv

# 加载项目根目录的 .env 文件（在读取任何环境变量之前）
load_dotenv()

from flask import Flask, g, request
from flask.json.provider import DefaultJSONProvider
from flask_smorest import Api
import logging

from app.config.settings import config
from app.models.base import db
from app.utils.logger_config import setup_logging  # 触发日志系统初始化

setup_logging()

# 请求/响应日志记录器
api_logger = logging.getLogger("api.access")


class CustomJSONProvider(DefaultJSONProvider):
    """自定义JSON提供器，确保中文正常显示。"""
    ensure_ascii = False


def _register_request_logging(app):
    """注册 before/after_request 钩子，记录入参和出参。"""

    @app.before_request
    def _log_request_start():
        g._req_start = time.time()

        # 跳过静态资源 / swagger 文档
        if request.path.startswith(("/static", "/api/docs")):
            return

    @app.after_request
    def _log_request_end(response):
        if request.path.startswith(("/static", "/api/docs")):
            return response

        duration_ms = (time.time() - getattr(g, "_req_start", time.time())) * 1000

        # 获取客户端真实IP（支持反向代理）
        client_ip = request.remote_addr

        # Query strings, webhook tokens and bodies can contain execution credentials.
        # Detailed execution evidence belongs to the engine's bounded redacted reporter.
        safe_path = "/api/webhooks/[redacted]" if request.path.startswith("/api/webhooks/") else request.path
        log_parts = [
            f"{request.method} {safe_path}",
            f"ip={client_ip}",
            f"status={response.status_code}",
            f"duration={duration_ms:.1f}ms",
        ]

        api_logger.info(" | ".join(log_parts))
        return response


def _register_json_charset(app):
    """为所有 application/json 响应显式声明 UTF-8 字符集。

    避免 Safari 等遵循"显式 charset 优先、否则做编码嗅探"的客户端
    将 UTF-8 中文按 Latin-1 解码而出现乱码（典型场景：
    /api/docs/openapi.json 在 Safari 中显示乱码，Chrome 正常）。
    """

    @app.after_request
    def _force_json_charset(response):
        content_type = response.content_type or ""
        if response.mimetype == "application/json" and "charset" not in content_type.lower():
            response.headers["Content-Type"] = "application/json; charset=utf-8"
        return response


def create_app(config_name=None, *, start_background_services=True, config_overrides=None):
    """创建并配置Flask应用。"""
    if config_name is None:
        # 用 `or` 兜底：当 FLASK_ENV 没设置（None）或设置成空串时，
        # 都退回到 development，避免 config[""] 直接 KeyError 把进程拉崩。
        config_name = os.getenv("FLASK_ENV") or "development"

    app = Flask(__name__)
    app.config.from_object(config[config_name])
    app.config["AUTH_ENV"] = config_name
    if config_overrides:
        app.config.update(config_overrides)

    # 确保 JSON 返回中文而不是 Unicode 转义
    app.config['JSON_AS_ASCII'] = False
    # 关闭键排序
    app.config['JSON_SORT_KEYS'] = False
    app.json = CustomJSONProvider(app)

    # flask-smorest / OpenAPI 配置
    app.config['API_TITLE'] = 'ATP 测试平台 API'
    app.config['API_VERSION'] = 'v1'
    app.config['OPENAPI_VERSION'] = '3.0.3'
    app.config['OPENAPI_URL_PREFIX'] = '/api/docs'
    app.config['OPENAPI_SWAGGER_UI_PATH'] = '/swagger'
    app.config['OPENAPI_SWAGGER_UI_URL'] = (
        'https://cdn.jsdelivr.net/npm/swagger-ui-dist/'
    )
    app.config['OPENAPI_REDOC_PATH'] = '/redoc'
    app.config['OPENAPI_REDOC_URL'] = (
        'https://cdn.jsdelivr.net/npm/redoc@latest/'
        'bundles/redoc.standalone.js'
    )

    # 初始化扩展
    db.init_app(app)
    # The browser and API use the same origin through Nginx/Vite. No permissive CORS.
    api = Api(app)
    from app.services.scheduler_service import SchedulerService
    app.extensions["automation_scheduler"] = SchedulerService()

    # 注册请求/响应日志中间件
    _register_request_logging(app)
    from app.services.auth import init_auth
    init_auth(app)

    # 强制 JSON 响应带 charset=utf-8（修复 Safari 中文乱码）
    _register_json_charset(app)

    # 注册所有 flask-smorest 蓝图
    from app.routes.auth import auth_blp
    from app.routes.project import project_blp
    from app.routes.project_member import member_blp
    from app.routes.case import case_blp
    from app.routes.result import result_blp
    from app.routes.execute import execute_blp
    from app.routes.role import role_blp
    from app.routes.api import api_blp
    from app.routes.api_folder import folder_blp
    from app.routes.test_case import test_case_blp
    from app.routes.bug import bug_blp
    from app.routes.toolbox import toolbox_blp
    from app.routes.dashboard import dashboard_blp
    from app.routes.api_import import import_blp
    from app.routes.sprint import sprint_blp
    from app.routes.requirement import requirement_blp, tag_blp, operation_log_blp
    from app.routes.requirement_extensions import requirement_extensions_blp
    from app.routes.requirement_links import requirement_links_blp
    from app.routes.requirement_projection import requirement_projection_blp
    from app.routes.requirement_tracking import managed_execution_blp
    from app.routes.ai_provider import ai_provider_blp
    from app.routes.ai_chat import ai_chat_blp
    from app.routes.ai_prompt import ai_prompt_blp
    from app.routes.ai_agent import ai_agent_blp
    from app.routes.env_variable import env_variable_blp
    from app.routes.environment import (
        environment_blp, prefix_url_blp,
        global_variable_blp, global_param_blp
    )
    from app.routes.automation import automation_blp, automation_exec_blp
    from app.routes.webhook import webhook_blp
    from app.routes.execution_history import execution_history_blp
    from app.routes.agent_workflow import agent_workflow_blp
    from app.routes.quality_dashboard import quality_dashboard_blp
    from app.routes.evaluation import evaluation_blp
    from app.routes.skill_evaluation import skill_evaluation_blp
    from app.routes.files import files_blp
    from app.routes.api_engine import api_engine_blp
    from app.routes.api_engine import host_error
    from app.services.api_engine_host import HostError
    app.register_error_handler(HostError, host_error)

    api.register_blueprint(auth_blp)
    api.register_blueprint(project_blp)
    api.register_blueprint(member_blp)
    api.register_blueprint(case_blp)
    api.register_blueprint(result_blp)
    api.register_blueprint(execute_blp)
    api.register_blueprint(role_blp)
    api.register_blueprint(api_blp)
    api.register_blueprint(folder_blp)
    api.register_blueprint(test_case_blp)
    api.register_blueprint(bug_blp)
    api.register_blueprint(toolbox_blp)
    api.register_blueprint(dashboard_blp)
    api.register_blueprint(import_blp)
    api.register_blueprint(sprint_blp)
    api.register_blueprint(requirement_blp)
    api.register_blueprint(requirement_extensions_blp)
    api.register_blueprint(requirement_links_blp)
    api.register_blueprint(requirement_projection_blp)
    api.register_blueprint(managed_execution_blp)
    api.register_blueprint(tag_blp)
    api.register_blueprint(operation_log_blp)
    api.register_blueprint(ai_provider_blp)
    api.register_blueprint(ai_chat_blp)
    api.register_blueprint(ai_prompt_blp)
    api.register_blueprint(ai_agent_blp)
    api.register_blueprint(env_variable_blp)
    api.register_blueprint(environment_blp)
    api.register_blueprint(prefix_url_blp)
    api.register_blueprint(global_variable_blp)
    api.register_blueprint(global_param_blp)
    api.register_blueprint(automation_blp)
    api.register_blueprint(automation_exec_blp)
    api.register_blueprint(webhook_blp)
    api.register_blueprint(execution_history_blp)
    api.register_blueprint(agent_workflow_blp)
    api.register_blueprint(quality_dashboard_blp)
    api.register_blueprint(evaluation_blp)
    api.register_blueprint(skill_evaluation_blp)
    api.register_blueprint(files_blp)
    api.register_blueprint(api_engine_blp)

    # 创建数据表
    with app.app_context():
        db.create_all()
        from app.migrations.auth_migration import check_auth_schema
        from app.migrations.bug_workbench_migration import check_bug_workbench_schema
        from app.services.auth.session import activate_policy
        check_auth_schema()
        check_bug_workbench_schema()
        activate_policy()
        from app.migrations.api_engine_migration import migrate_api_engine_schema
        migrate_api_engine_schema()

    if start_background_services:
        # 独立测评 worker 不应重复启动现有业务的 Cron 调度器。
        app.extensions["automation_scheduler"].init_app(app)

        from app.services.api_engine_host import init_api_engine_host
        init_api_engine_host(app)

        from app.services.evaluation_worker import init_evaluation_worker
        init_evaluation_worker(app)

        from app.services.skill_evaluation_worker import init_skill_evaluation_worker
        init_skill_evaluation_worker(app)

    return app
