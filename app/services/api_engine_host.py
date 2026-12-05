"""Database-backed, bounded API execution host; no business action is replayed.

Only this adapter knows Flask/ORM. The engine receives a frozen specification,
project context and a control whose probes consult shared durable ownership.
"""
from __future__ import annotations

import atexit
import hashlib
import hmac
import json
import os
import threading
import time
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, g, has_request_context
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.api_engine_run import (
    ApiEngineRun, ApiEngineHostState, ApiEngineStep, ApiEngineAttempt, utcnow,
)

ACTIVE = ("queued", "running", "cancelling")
OWNED = ("running", "cancelling")
TERMINAL = ("finished", "cancelled", "timed_out", "interrupted")
# Omission inherits the project default; explicit JSON null selects no environment.
DEFAULT_ENVIRONMENT = object()


class HostError(RuntimeError):
    def __init__(self, code, message, status=400, details=None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status
        self.details = details or {}

    def to_dict(self):
        return {"code": self.code, "message": self.message, "details": self.details}


def require_project_access(project_id, *, execute=False):
    """Authorize the actual owning project, never an unrelated membership."""
    from app.models.project import Project
    from app.models.project_member import ProjectMember
    from app.utils.permission import get_current_user
    user = get_current_user()
    if user is None or not user.is_active:
        raise HostError("unauthenticated", "请先登录", 401)
    if not isinstance(project_id, int) or isinstance(project_id, bool):
        raise HostError("invalid_project", "project_id 必须为整数")
    project = db.session.get(Project, project_id)
    if project is None or project.status != 1:
        raise HostError("project_not_found", "项目不存在或已停用", 404)
    if user.is_platform_admin:
        g.current_user = user
        return f"user:{user.id}"
    member = ProjectMember.query.filter_by(project_id=project_id, user_id=user.id).first()
    if member is None:
        raise HostError("forbidden", "无权访问该项目", 403)
    role = member.role
    action = "execute" if execute else "read"
    allowed = role.name in {"owner", "admin"} or any(
        (p.action == action or (execute and p.resource == "execute" and p.action == "run")) and p.resource in {"project", "api", "case", "execute", "automation", "test_case"}
        for p in role.permissions
    )
    if not allowed:
        raise HostError("forbidden", f"无权在该项目执行 {action}", 403)
    g.current_user = user
    return f"user:{user.id}"


def _origin(url):
    try:
        if "{{" in str(url) or "}}" in str(url):
            return None
        parsed = urlsplit(str(url))
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
            port = parsed.port
            host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
            suffix = f":{port}" if port and port != (443 if parsed.scheme == "https" else 80) else ""
            return f"{parsed.scheme}://{host}{suffix}"
    except ValueError:
        pass
    return None


def engine_factory():
    factory = current_app.extensions.get("api_engine_factory")
    if factory:
        return factory()
    from app.engine.api_engine import ApiEngine
    return ApiEngine()


def _cipher():
    key = current_app.config.get("API_ENGINE_STORAGE_KEY")
    if not key:
        raise HostError("storage_unavailable", "受管执行尚未配置加密存储密钥", 503)
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError):
        raise HostError("storage_unavailable", "受管执行的加密存储配置无效", 503) from None


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    except (TypeError, ValueError):
        raise HostError("invalid_spec", "规格必须是有限、可序列化的 JSON") from None


def _secret_values(value):
    values = []
    if isinstance(value, dict):
        for key, item in value.items():
            if any(word in str(key).lower() for word in ("token", "secret", "password", "authorization", "cookie", "api_key", "apikey")):
                if isinstance(item, (str, int, float)) and item:
                    values.append(str(item))
                    if str(key).lower() == "authorization" and isinstance(item, str) and " " in item:
                        values.append(item.split(" ", 1)[1])
            values.extend(_secret_values(item))
    elif isinstance(value, list):
        for item in value:
            values.extend(_secret_values(item))
    return values


def resolve_environment(project_id, environment_id=DEFAULT_ENVIRONMENT, *, settings=None):
    """Resolve and authorize environment selection before any variables are loaded."""
    from app.models.env_variable import Environment
    if environment_id is DEFAULT_ENVIRONMENT:
        if settings is None:
            from app.services.project_settings import get_project_settings
            settings = get_project_settings(project_id)
        environment_id = settings["default_environment_id"]
    if environment_id is not None:
        if isinstance(environment_id, bool) or not isinstance(environment_id, int) or environment_id <= 0:
            raise HostError("invalid_environment", "environment_id 必须为正整数", 422)
        env = db.session.get(Environment, environment_id)
        if env is None or env.project_id != project_id:
            raise HostError("forbidden_environment", "环境不属于当前项目", 403)
    return environment_id


def request_with_project_defaults(project_id, values, *, api=None, settings=None):
    """Apply defaults before legacy loaders materialize their own fallback values.

    An explicit request timeout wins, followed by the saved API timeout. Null
    deliberately restores project inheritance rather than the stored API value.
    """
    from app.services.project_settings import get_project_settings
    settings = settings if settings is not None else get_project_settings(project_id)
    result = dict(values or {})
    timeout = result.get("timeout") if "timeout" in result else getattr(api, "timeout", None)
    result["timeout"] = settings["request_timeout"] if timeout is None else timeout
    result.setdefault("allow_redirects", settings["follow_redirects"])
    return result


def prepare(payload, project_id, environment_id=DEFAULT_ENVIRONMENT, *, draft_request=False):
    """Resolve project config once, then freeze it in encrypted run input."""
    from app.models.project import Project
    from app.models.api import Api
    from app.models.case import TestCase
    from app.models.env_variable import Environment, EnvironmentVariable, GlobalVariable, GlobalParam, PrefixUrl
    if not isinstance(payload, dict):
        raise HostError("invalid_spec", "spec 必须为对象")
    if not isinstance(payload.get("requests", []), list):
        raise HostError("invalid_spec", "requests 必须为数组", 422)
    if len(_canonical(payload)) > int(current_app.config.get("API_ENGINE_MAX_INPUT_BYTES", 4_000_000)):
        raise HostError("spec_too_large", "执行规格超过宿主限制", 413)
    if db.session.get(Project, project_id) is None:
        raise HostError("project_not_found", "项目不存在", 404)
    from app.services.project_settings import get_project_settings
    settings = get_project_settings(project_id)
    environment_id = resolve_environment(project_id, environment_id, settings=settings)
    variables = {row.name: row.value for row in GlobalVariable.query.filter_by(project_id=project_id).all()}
    variables.update({row.name: row.value for row in EnvironmentVariable.query.filter_by(
        project_id=project_id, environment_id=environment_id).all()})
    headers = {row.name: row.value for row in GlobalParam.query.filter_by(project_id=project_id).all()}
    prefixes = PrefixUrl.query.join(Environment, PrefixUrl.environment_id == Environment.id).filter(
        Environment.project_id == project_id).all()
    selected = [row for row in prefixes if row.environment_id == environment_id]
    spec = deepcopy(payload)
    if spec.get("project_id", project_id) != project_id:
        raise HostError("forbidden_project", "规格引用了其他项目", 403)
    spec["project_id"] = project_id
    spec["environment_id"] = environment_id
    from app.engine.api_engine.assertions.base import AssertionRegistry
    from app.engine.api_engine.extractors.base import ExtractorRegistry
    assertion_versions = {item["name"]: item["version"] for item in AssertionRegistry.describe()}
    extractor_versions = {item["name"]: item["version"] for item in ExtractorRegistry.describe()}
    for item in spec.get("requests", []):
        if not isinstance(item, dict):
            continue  # Contract validation produces the precise path.
        item.setdefault("timeout", settings["request_timeout"])
        item.setdefault("allow_redirects", settings["follow_redirects"])
        for rules, versions in ((item.get("assertions", []), assertion_versions),
                                (item.get("extracts", []), extractor_versions),
                                ((item.get("poll") or {}).get("conditions", []) if isinstance(item.get("poll") or {}, dict) else [], assertion_versions)):
            if isinstance(rules, list):
                for rule in rules:
                    if isinstance(rule, dict) and rule.get("version") is None and rule.get("type") in versions:
                        rule["version"] = versions[rule["type"]]
        for field, model in (("api_id", Api), ("case_id", TestCase)):
            if item.get(field) is not None:
                if isinstance(item[field], bool) or not isinstance(item[field], int) or item[field] <= 0:
                    raise HostError("invalid_source", f"{field} 必须为正整数", 422)
                row = db.session.get(model, item[field])
                if row is None or row.project_id != project_id:
                    raise HostError("forbidden_source", "接口或用例不属于当前项目", 403)
        prefix_id = item.get("prefix_url_id")
        prefix = next((row for row in prefixes if row.id == prefix_id), None) if prefix_id else None
        if prefix_id and (prefix is None or (environment_id is not None and prefix.environment_id != environment_id)):
            raise HostError("forbidden_prefix", "前置 URL 不属于当前项目或所选环境", 403)
        if not item.get("base_url") and not str(item.get("url", "")).startswith(("http://", "https://")):
            prefix = prefix or next((row for row in selected if row.module == (item.get("module") or "")
                                     and row.service == (item.get("service") or "")), None)
            prefix = prefix or next((row for row in selected if not row.module and not row.service), None)
            prefix = prefix or next((row for row in selected if row.module == '默认模块' and row.service == '默认服务'), None)
            if prefix:
                item["base_url"] = prefix.url
        supplied = item.get("headers") or {}
        if isinstance(supplied, dict):
            lower = {str(name).lower() for name in supplied}
            item["headers"] = {**{k: v for k, v in headers.items() if k.lower() not in lower}, **supplied}
    configured = current_app.config.get("API_ENGINE_PROJECT_POLICIES", {})
    policy = deepcopy(configured.get(str(project_id), configured.get(project_id, {})))
    if "allowed_origins" not in policy:
        from app.engine.api_engine.variables.resolver import VariableResolver
        urls = [row.url for row in selected]
        urls += [url for row in Api.query.filter_by(project_id=project_id).all() for url in (row.base_url, row.path)]
        urls += [row.url for row in TestCase.query.filter_by(project_id=project_id).all()]
        from app.models.automation import AutomationTask, AutomationTaskCase
        inline_steps = AutomationTaskCase.query.join(AutomationTask, AutomationTask.id == AutomationTaskCase.task_id).filter(
            AutomationTask.project_id == project_id, AutomationTask.is_deleted == 0,
            AutomationTaskCase.step_type == 'http').all()
        for saved_step in inline_steps:
            inline = (saved_step.config or {}).get('request', {})
            if isinstance(inline, dict):
                urls.extend([inline.get('url'), inline.get('base_url')])
        if draft_request:
            # Saved API debugging derives permitted origins from stored targets.
            # Draft debugging has no stored target: include only this request's
            # resolved destination, without changing explicit project policies.
            resolver = VariableResolver()
            for item in spec.get("requests", []):
                if isinstance(item, dict):
                    url = resolver.render_string(item.get("url") or "", variables)
                    urls.append(url if url.startswith(("http://", "https://")) else item.get("base_url"))
        policy["allowed_origins"] = sorted({origin for url in urls
            if (origin := _origin(VariableResolver().render_string(url, variables) if isinstance(url, str) else url))})
    from app.config.api_scripts import script_limits
    policy["script_limits"] = script_limits(current_app.config)
    policy.setdefault("credential_refs", [])
    policy.setdefault("allowed_plugins", ["status_code", "json_path", "text_contains", "response_time", "header",
                                           "json_subset", "diff", "json_schema", "response_compare", "regex"])
    policy.setdefault("allowed_methods", ["GET", "HEAD", "OPTIONS"])
    policy.setdefault("allow_retries", False)
    policy.setdefault("allow_cleanup_on_cancel", False)
    ceilings = {"timeout": current_app.config.get("API_ENGINE_MAX_TIMEOUT", 300), "max_instances": 1000,
                "max_response_bytes": 2_000_000, "max_evidence_bytes": 4_000_000}
    policy["limits"] = {**policy.get("limits", {}), **{key: min(value, policy.get("limits", {}).get(key, value))
                                                     for key, value in ceilings.items()}}
    secrets = _secret_values({**variables, **headers}) + _secret_values(spec)
    for credential in policy.get("credentials", {}).values():
        if isinstance(credential, str):
            secrets.append(credential)
        else:
            secrets.extend(_secret_values(credential))
    # Database connection configuration stays in the encrypted policy envelope.
    # Drivers may include a URL or password in an exception; redact both forms.
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError
    database_connections = policy.get("database_connections", {})
    for connection in (database_connections.values() if isinstance(database_connections, dict) else []):
        if not isinstance(connection, dict):
            continue
        url = connection.get("url")
        if isinstance(url, str) and url:
            secrets.append(url)
            try:
                password = make_url(url).password
                if password:
                    secrets.append(password)
            except (TypeError, ValueError, ArgumentError):
                pass  # Workflow preflight reports malformed connection config.
        secrets.extend(_secret_values(connection))
    return {"payload": spec, "project_id": project_id, "environment_id": environment_id,
            "project_variables": variables, "policy": policy, "secrets": sorted(set(secrets))}


def context_for(envelope, run_id=None):
    from app.engine.api_engine.context import ExecutionContext
    from app.engine.api_engine.security import Redactor
    context = ExecutionContext(project_id=envelope["project_id"], environment_id=envelope["environment_id"],
                            project_variables=envelope["project_variables"],
                            initial_variables=envelope["payload"].get("initial_variables", {}),
                            run_id=run_id, policy=envelope["policy"], secrets=envelope["secrets"],
                            providers=current_app.extensions.get("api_engine_auth_providers", {}),
                            observers=current_app.extensions.get("api_engine_observers", {}))
    context.redactor = Redactor(secrets=envelope["secrets"], paths=envelope["payload"].get("sensitive_paths", []))
    return context


def inspect_spec(payload, project_id, environment_id=DEFAULT_ENVIRONMENT, *, preview=False, include_targets=False):
    envelope = prepare(payload, project_id, environment_id)
    if len(_canonical(envelope)) > int(current_app.config.get("API_ENGINE_MAX_INPUT_BYTES", 4_000_000)):
        raise HostError("spec_too_large", "有效执行配置超过宿主限制", 413)
    engine = engine_factory()
    ctx = context_for(envelope)
    value = (engine.preview if preview else engine.validate)(envelope["payload"], context=ctx)
    if include_targets:
        value['targets'] = [{'step_id': item.get('step_id'), 'method': item.get('method'),
                             'base_url': item.get('base_url'), 'url': item.get('url')}
                            for item in envelope['payload'].get('requests', []) if isinstance(item, dict)]
    return ctx.redactor.sanitize(value)


def run_snapshot(record):
    """Caller authorizes the run; only the host decrypts and redacts its input."""
    try:
        envelope = json.loads(_cipher().decrypt(record.input_ciphertext.encode()))
    except (InvalidToken, ValueError):
        raise HostError('snapshot_unavailable', '本次配置快照暂时无法读取', 503) from None
    return context_for(envelope).redactor.sanitize(envelope['payload'])


def automation_enabled(config=None):
    config = current_app.config if config is None else config
    return bool(config.get("API_ENGINE_V2_ENABLED", False) or config.get("AUTOMATION_ENGINE_ENABLED", False))


def capabilities():
    engine = engine_factory()
    base = engine.capabilities() if hasattr(engine, "capabilities") else {"schema_versions": ["2.0"]}
    return {**base, "host": {"enabled": bool(current_app.config.get("API_ENGINE_V2_ENABLED", False)),
            "automation_enabled": automation_enabled(),
            "execution_domain": current_app.config.get("API_ENGINE_DOMAIN", "atp"),
            "idempotency_window_seconds": current_app.config.get("API_ENGINE_IDEMPOTENCY_SECONDS", 86400),
            "expired_key_policy": "reject_use_new_key", "cancel_by": "run_id",
            "capacity": current_app.config.get("API_ENGINE_CAPACITY", 100),
            "concurrency": current_app.config.get("API_ENGINE_CONCURRENCY", 2),
            "sync_wait_seconds": current_app.config.get("API_ENGINE_SYNC_WAIT_SECONDS", 10),
            "sync_wait_scope": "already_running_or_capacity_busy",
            "operations": ["validate", "preview", "run", "submit", "status", "cancel", "result"]}}


def submit(payload, *, project_id, actor_key, idempotency_key, environment_id=DEFAULT_ENVIRONMENT,
           source=None, task_id=None, trigger_source="manual", _inline_claim=False):
    automation = task_id is not None and (source or {}).get("type") == "automation"
    if not current_app.config.get("API_ENGINE_V2_ENABLED", False) and not (automation and automation_enabled()):
        raise HostError("engine_disabled", "新执行入口尚未启用", 503)
    if not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 200:
        raise HostError("idempotency_key_required", "请提供长度为 1～200 的幂等键")
    if not actor_key or len(actor_key) > 100:
        raise HostError("invalid_actor", "缺少执行身份")
    cipher = _cipher()
    # Source is supplied by authenticated route adapters, never by the inline
    # request body. Generic inline submissions keep their existing allowlist.
    envelope = prepare(payload, project_id, environment_id,
                       draft_request=(source or {}).get("type") == "api_draft")
    if len(_canonical(envelope)) > int(current_app.config.get("API_ENGINE_MAX_INPUT_BYTES", 4_000_000)):
        raise HostError("spec_too_large", "有效执行配置超过宿主限制", 413)
    validation = engine_factory().validate(envelope["payload"], context=context_for(envelope))
    if not validation.get("valid", False):
        raise HostError("invalid_spec", "执行前校验失败", 422, context_for(envelope).redactor.sanitize(validation))
    domain = current_app.config.get("API_ENGINE_DOMAIN", "atp")
    # Only a keyed digest of the supplied key/spec appears in queryable storage.
    secret_key = current_app.config["API_ENGINE_STORAGE_KEY"]
    if isinstance(secret_key, str):
        secret_key = secret_key.encode()
    key_hash = hashlib.sha256(_canonical([domain, project_id, actor_key, idempotency_key])).hexdigest()
    spec_hash = hmac.new(secret_key, _canonical(envelope), hashlib.sha256).hexdigest()
    existing = ApiEngineRun.query.filter_by(idempotency_hash=key_hash).first()
    if existing:
        return _deduplicate(existing, spec_hash), False
    capacity = int(current_app.config.get("API_ENGINE_CAPACITY", 100))
    changed = ApiEngineHostState.query.filter_by(domain=domain).filter(ApiEngineHostState.inflight < capacity).update(
        {"inflight": ApiEngineHostState.inflight + 1}, synchronize_session=False)
    if not changed:
        db.session.rollback()
        # A concurrent identical submission may have committed while the capacity lock was acquired.
        existing = ApiEngineRun.query.filter_by(idempotency_hash=key_hash).first()
        if existing:
            return _deduplicate(existing, spec_hash), False
        raise HostError("capacity_exceeded", "执行容量已满或运行存储尚未迁移", 429)
    # This locking read sees a concurrent commit even under MySQL REPEATABLE READ.
    # It also precedes the legacy projection flush, so duplicates cannot leave an orphan row.
    concurrent = ApiEngineRun.query.filter_by(idempotency_hash=key_hash).with_for_update().first()
    if concurrent:
        db.session.rollback()
        return _deduplicate(concurrent, spec_hash), False
    if task_id is not None:
        active = ApiEngineRun.query.filter_by(domain=domain, project_id=project_id, task_id=task_id).filter(
            ApiEngineRun.state.in_(ACTIVE)).with_for_update().first()
        if active:
            run_id = active.run_id
            db.session.rollback()
            raise HostError("task_already_running", "此任务已有活动运行，请查看运行状态", 409, {"run_id": run_id})
    if _inline_claim:
        # A live request snapshot cannot be recovered from redacted durable
        # results. Reserve ownership with submission so a worker cannot win it.
        limit = int(current_app.config.get("API_ENGINE_CONCURRENCY", 2))
        changed = ApiEngineHostState.query.filter_by(domain=domain).filter(ApiEngineHostState.running < limit).update(
            {"running": ApiEngineHostState.running + 1}, synchronize_session=False)
        if not changed:
            db.session.rollback()
            raise HostError("concurrency_exceeded", "执行并发已满，本次请求未执行，请稍后重试", 429)
    record = ApiEngineRun(run_id=str(uuid4()), domain=domain, project_id=project_id, actor_key=actor_key,
                          idempotency_hash=key_hash, spec_hash=spec_hash,
                          idempotency_expires_at=utcnow() + timedelta(seconds=int(current_app.config.get("API_ENGINE_IDEMPOTENCY_SECONDS", 86400))),
                          input_ciphertext=cipher.encrypt(_canonical(envelope)).decode(),
                          effective_mode=envelope["payload"].get("mode", "verify"), source=source or {},
                          task_id=task_id, trigger_source=trigger_source)
    if _inline_claim:
        started = utcnow()
        record.state, record.worker_token, record.started_at = "running", uuid4().hex, started
        record.lease_expires_at = started + timedelta(seconds=_lease_seconds())
        record.deadline_at = started + timedelta(seconds=float(current_app.config.get("API_ENGINE_MAX_TIMEOUT", 300)))
        record.version = 2
    db.session.add(record)
    if task_id is not None:
        from app.models.automation import TaskExecution
        legacy = TaskExecution(task_id=task_id, status="running" if _inline_claim else "pending",
                               trigger_source=trigger_source,
                               started_at=record.started_at if _inline_claim else None)
        db.session.add(legacy)
        db.session.flush()
        record.legacy_execution_id = legacy.id
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = ApiEngineRun.query.filter_by(idempotency_hash=key_hash).first()
        if existing:
            return _deduplicate(existing, spec_hash), False
        raise
    return record, True


def _deduplicate(record, spec_hash):
    if record.idempotency_expires_at <= utcnow():
        raise HostError("idempotency_key_expired", "幂等窗口已结束；新执行须使用新键", 409,
                        {"run_id": record.run_id})
    if record.spec_hash != spec_hash:
        raise HostError("idempotency_conflict", "相同幂等键对应了不同的有效规格", 409,
                        {"run_id": record.run_id})
    return record


def get_run(run_id):
    db.session.expire_all()
    record = db.session.get(ApiEngineRun, run_id)
    if record is None:
        raise HostError("run_not_found", "运行不存在", 404)
    return record


def _owned(run_id, token):
    return ApiEngineRun.query.filter(ApiEngineRun.run_id == run_id, ApiEngineRun.worker_token == token,
                                     ApiEngineRun.state.in_(OWNED), ApiEngineRun.lease_expires_at > utcnow())


def claim_next(run_id=None):
    recover_expired()
    domain = current_app.config.get("API_ENGINE_DOMAIN", "atp")
    limit = int(current_app.config.get("API_ENGINE_CONCURRENCY", 2))
    changed = ApiEngineHostState.query.filter_by(domain=domain).filter(ApiEngineHostState.running < limit).update(
        {"running": ApiEngineHostState.running + 1}, synchronize_session=False)
    if not changed:
        db.session.rollback()
        return None
    query = ApiEngineRun.query.filter_by(domain=domain, state="queued", cancel_requested=False)
    if run_id:
        query = query.filter_by(run_id=run_id)
    for candidate in query.order_by(ApiEngineRun.created_at, ApiEngineRun.run_id).limit(10).all():
        token = uuid4().hex
        timeout = float(current_app.config.get("API_ENGINE_MAX_TIMEOUT", 300))
        changed = ApiEngineRun.query.filter_by(run_id=candidate.run_id, state="queued", cancel_requested=False).update(
            {"state": "running", "worker_token": token, "started_at": utcnow(),
             "lease_expires_at": utcnow() + timedelta(seconds=_lease_seconds()),
             "deadline_at": utcnow() + timedelta(seconds=timeout), "version": ApiEngineRun.version + 1}, synchronize_session=False)
        if changed:
            if candidate.legacy_execution_id:
                from app.models.automation import TaskExecution
                TaskExecution.query.filter_by(id=candidate.legacy_execution_id).update({"status": "running", "started_at": utcnow()})
            db.session.commit()
            return candidate.run_id, token
    db.session.rollback()
    return None


def _lease_seconds():
    return float(current_app.config.get("API_ENGINE_LEASE_SECONDS", 30))


def probe(run_id, token):
    from app.engine.api_engine.runtime import OwnershipLost, RunCancelled
    # End the prior read transaction so MySQL REPEATABLE READ sees another worker's cancellation.
    db.session.rollback()
    current = _owned(run_id, token).first()
    if current is None:
        raise OwnershipLost("运行所有权已失效")
    changed = _owned(run_id, token).update(
        {"lease_expires_at": utcnow() + timedelta(seconds=_lease_seconds())}, synchronize_session=False)
    db.session.commit()
    if not changed:
        raise OwnershipLost("运行所有权已失效")
    return True


def cancel(run_id):
    record = get_run(run_id)
    if record.state not in ACTIVE:
        return record
    previous = record.state
    changed = ApiEngineRun.query.filter_by(run_id=run_id, state=previous, version=record.version).update(
        {"cancel_requested": True, "state": "cancelled" if previous == "queued" else "cancelling",
         "version": ApiEngineRun.version + 1}, synchronize_session=False)
    if not changed:
        db.session.rollback()
        return cancel(run_id)
    if previous == "queued":
        record = get_run(run_id)
        record.result = _interrupted_result(record, "cancelled", "cancel_requested")
        record.finished_at = utcnow()
        _release_capacity(record, was_running=False)
        _project_legacy(record)
    db.session.commit()
    return get_run(run_id)


def _release_capacity(record, *, was_running):
    if record.capacity_reserved:
        ApiEngineHostState.query.filter_by(domain=record.domain).update(
            {"inflight": ApiEngineHostState.inflight - 1,
             "running": ApiEngineHostState.running - int(was_running)}, synchronize_session=False)
        record.capacity_reserved = False


def _interrupted_result(record, lifecycle, reason):
    from app.engine.api_engine.exceptions import InvalidRequestSpecError
    steps = [step.payload for step in ApiEngineStep.query.filter_by(run_id=record.run_id).order_by(ApiEngineStep.position).all()]
    attempts = ApiEngineAttempt.query.filter_by(run_id=record.run_id).all()
    try:
        from app.engine.api_engine.contracts import load, rows
        envelope = json.loads(_cipher().decrypt(record.input_ciphertext.encode()))
        collection = load(envelope["payload"])
        existing = {step.get("instance_id"): step for step in steps}
        begun = {attempt.instance_id for attempt in attempts}
        planned = list(steps) if collection.workflow else []
        if collection.workflow:
            # Branches and loops expand at runtime. A flat reconstruction loses
            # completed loop iterations and invents execution of untaken branches.
            for identity in sorted(begun - set(existing)):
                observed = [item.payload for item in attempts if item.instance_id == identity]
                first = observed[0]
                planned.append({
                    "instance_id": identity, "step_id": first.get("step_id"),
                    "name": first.get("name") or "未完成的请求步骤", "role": first.get("role", "main"),
                    "step_index": len(planned), "status": "cancelled", "reason": reason,
                    "response": None, "attempts": observed,
                })
        for row in ([] if collection.workflow else rows(collection)):
            for iteration in range(collection.iterations):
                for target in collection.targets:
                    for index, step in enumerate(collection.requests):
                        identity = f"{step.step_id}/{row['id']}/{iteration}/{target['id']}"
                        planned.append(existing.get(identity) or {
                            "instance_id": identity, "step_id": step.step_id, "step_index": index,
                            "name": step.name, "role": step.role, "case_id": step.case_id, "api_id": step.api_id,
                            "iteration_index": iteration, "data_row_id": row["id"], "target_id": target["id"],
                            "status": "cancelled" if identity in begun else "skipped", "reason": reason,
                            "response": None, "attempts": [item.payload for item in attempts if item.instance_id == identity],
                        })
        steps = context_for(envelope, record.run_id).redactor.sanitize(planned)
    except (InvalidToken, ValueError, HostError, TypeError, InvalidRequestSpecError):
        pass  # Missing input cannot be invented; preserve every durable observation.
    tests = [step for step in steps if step.get("role", "main") in ("main", "check")
             and step.get("reason") not in ("condition_not_met", "disabled")]
    counts = {state: sum(step.get("status") == state for step in steps)
              for state in ("passed", "failed", "error", "skipped", "cancelled", "unverified")}
    test_counts = {f"test_{state}": sum(step.get("status") == state for step in tests) for state in counts}
    stats = {**counts, **test_counts, "total": len(steps), "test_total": len(tests), "attempts": len(attempts),
             "pass_rate": test_counts["test_passed"] / len(tests) if tests else None,
             "completeness": (test_counts["test_passed"] + test_counts["test_failed"]) / len(tests) if tests else None}
    return {"run_id": record.run_id, "lifecycle": lifecycle, "verdict": "incomplete",
            "report_status": "incomplete", "gate": "blocked", "effective_mode": record.effective_mode,
            "reasons": [reason], "steps": steps, "stats": stats, "outcome_unknown": lifecycle == "interrupted"}


def recover_expired():
    now = utcnow()
    records = ApiEngineRun.query.filter(ApiEngineRun.domain == current_app.config.get("API_ENGINE_DOMAIN", "atp"),
                                       ApiEngineRun.state.in_(OWNED), ApiEngineRun.lease_expires_at <= now).all()
    for row in records:
        changed = ApiEngineRun.query.filter(ApiEngineRun.run_id == row.run_id, ApiEngineRun.state.in_(OWNED),
                                           ApiEngineRun.lease_expires_at <= now, ApiEngineRun.version == row.version).update(
            {"state": "interrupted", "worker_token": None, "lease_expires_at": None,
             "finished_at": now, "version": ApiEngineRun.version + 1}, synchronize_session=False)
        if changed:
            row = get_run(row.run_id)
            row.result = _interrupted_result(row, "interrupted", "outcome_unknown")
            _release_capacity(row, was_running=True)
            _project_legacy(row)
    db.session.commit()


def _database_config():
    # Pass only connection/control settings, never a Flask app or live ORM objects.
    return {key: deepcopy(current_app.config[key]) for key in (
        "SQLALCHEMY_DATABASE_URI", "SQLALCHEMY_ENGINE_OPTIONS", "API_ENGINE_DOMAIN",
        "API_ENGINE_LEASE_SECONDS") if key in current_app.config}


def _db_operation(config, run_id, token, operation, payload=None):
    """Spawn entry point: a fresh connection and an ownership-guarded transaction."""
    from flask import Flask
    from app.engine.api_engine.runtime import OwnershipLost, RunCancelled
    app = Flask("api-engine-database-sink")
    app.config.update(config, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        try:
            if operation == "finish":
                return _run_snapshot(_finish_transaction(run_id, token, payload))
            if operation == "probe":
                probe(run_id, token)
                value = get_run(run_id).cancel_requested
                db.session.rollback()
                return value
            changed = _owned(run_id, token).update(
                {"lease_expires_at": utcnow() + timedelta(seconds=_lease_seconds())}, synchronize_session=False)
            if not changed:
                raise OwnershipLost("Evidence ownership expired")
            if operation == "event":
                current = db.session.get(ApiEngineRun, run_id)
                authorized_cleanup = payload.get("role") == "cleanup" and payload.get("cleanup_on_cancel") is True
                if payload["type"] == "attempt_started" and current.cancel_requested and not authorized_cleanup:
                    raise RunCancelled("Run cancellation precedes attempt admission")
                identifier = str(payload["attempt_id"])
                row = ApiEngineAttempt.query.filter_by(run_id=run_id, attempt_id=identifier).first()
                if row is None:
                    row = ApiEngineAttempt(run_id=run_id, attempt_id=identifier,
                                           instance_id=str(payload["instance_id"]))
                    db.session.add(row)
                row.state = "started" if payload["type"] == "attempt_started" else "finished"
                row.payload = payload
            elif operation == "step":
                identity = payload.get("instance_id") or str(payload.get("step_index", 0))
                row = ApiEngineStep.query.filter_by(run_id=run_id, instance_id=identity).first()
                if row is None:
                    row = ApiEngineStep(run_id=run_id, instance_id=identity, position=int(payload.get("step_index", 0)))
                    db.session.add(row)
                row.payload = payload
            elif operation == "report":
                db.session.get(ApiEngineRun, run_id).result = payload
            elif operation != "start":
                raise ValueError("Unknown evidence operation")
            db.session.commit()
            return True
        finally:
            db.session.remove()
            db.engine.dispose()


class DbRunReporter:
    required = True
    bounded_host = True
    name = "api_engine_run_store"

    def __init__(self, run_id, token):
        self.run_id, self.token = run_id, token
        self.database_config = _database_config()

    def _call(self, operation, payload, ctx):
        # The runner has already redacted this payload. cleanup=True permits recording
        # facts after cancellation; it never extends the hard deadline.
        return ctx.control.call(_db_operation, self.database_config, self.run_id, self.token,
                                operation, payload, cleanup=True)

    def on_collection_started(self, spec, ctx):
        return self._call("start", None, ctx)

    def on_event(self, event, ctx):
        if event.get("type") in {"attempt_started", "attempt_finished"}:
            return self._call("event", event, ctx)

    def on_step_completed(self, step, ctx):
        return self._call("step", step.to_dict(), ctx)

    def on_collection_finished(self, result, ctx):
        return self._call("report", result.to_dict(), ctx)


def _run_snapshot(record):
    """Plain values can cross the process boundary without a live ORM session."""
    return {column.name: deepcopy(getattr(record, column.name)) for column in ApiEngineRun.__table__.columns}


def run_claimed(run_id, token, *, capture_request=False):
    from app.engine.api_engine.runtime import RunControl, OwnershipLost, RunCancelled, RunDeadlineExceeded
    from app.engine.api_engine.exceptions import InvalidRequestSpecError
    record = get_run(run_id)
    snapshot = _run_snapshot(record)
    config = _database_config()
    maximum = float(current_app.config.get("API_ENGINE_MAX_TIMEOUT", 300))
    try:
        envelope = json.loads(_cipher().decrypt(record.input_ciphertext.encode()))
    except (InvalidToken, ValueError, HostError):
        return finish(run_id, token, {"_host_failure": {"lifecycle": "interrupted", "reason": "input_unavailable"}},
                      control=RunControl(timeout=maximum), fallback=snapshot)
    timeout = min(float(envelope["payload"].get("limits", {}).get("timeout", 300)), maximum)
    cancellation = {"requested": False}
    last_probe = {"at": float("-inf")}
    stop = current_app.extensions.get("api_engine_worker", {}).get("stop")
    control = RunControl(timeout=timeout, cancel_check=lambda: cancellation["requested"] or bool(stop and stop.is_set()), run_id=run_id,
                         main_timeout=envelope["payload"].get("limits", {}).get("main_timeout"))
    # Release the parent's read connection before any child transaction begins.
    db.session.rollback()

    def bounded_probe():
        if stop is not None and stop.is_set():
            # Also fences cleanup: shutdown must not admit another business send.
            raise OwnershipLost("Execution host is stopping")
        remaining = control.remaining(cleanup=True)
        if remaining <= 0:
            raise RunDeadlineExceeded("Run deadline reached before ownership check")
        if time.monotonic() - last_probe["at"] < 0.25:
            return True
        guard = RunControl(timeout=remaining)
        cancellation["requested"] = guard.call(_db_operation, config, run_id, token, "probe", cleanup=True)
        last_probe["at"] = time.monotonic()
        return True

    control.probe = bounded_probe
    ctx = context_for(envelope, run_id)
    request_snapshot = None
    try:
        result = engine_factory().run(envelope["payload"], context=ctx, control=control,
                                      reporters=[DbRunReporter(run_id, token)])
        if capture_request:
            steps = getattr(result, "steps", None) or []
            request_record = getattr(steps[0], "request", None) if steps else None
            if request_record is not None:
                request_snapshot = request_record.to_snapshot()
        value = result.to_dict()
    except OwnershipLost:
        return ApiEngineRun(**snapshot)
    except (RunCancelled, RunDeadlineExceeded) as exc:
        value = {"_host_failure": {"lifecycle": "cancelled" if isinstance(exc, RunCancelled) else "timed_out",
                                    "reason": type(exc).__name__}}
    except InvalidRequestSpecError as exc:
        value = {"_host_failure": {"lifecycle": "finished", "reason": "execution_preflight_failed",
                                    "overrides": {"verdict": "error", "error_type": type(exc).__name__,
                                                  "error_details": getattr(exc, "details", {})}}}
    except Exception as exc:
        value = {"_host_failure": {"lifecycle": "interrupted", "reason": "engine_error",
                                    "overrides": {"verdict": "error", "error_type": type(exc).__name__}}}
    finished = finish(run_id, token, ctx.redactor.sanitize(value), control=control, fallback=snapshot)
    if capture_request:
        # finish returns a detached object. Neither table snapshots nor public
        # status serializers enumerate this response-local, non-column value.
        finished._request_snapshot = request_snapshot
    return finished


def finish(run_id, token, value, *, control=None, fallback=None):
    """Publish only an acknowledged transaction within the same hard run budget.

    If the acknowledgement is lost, return the last confirmed active snapshot.
    A later status read discovers a committed terminal record or lease recovery
    marks it outcome_unknown; this path never replays a business request.
    """
    from app.engine.api_engine.runtime import RunControl
    if fallback is None:
        fallback = _run_snapshot(get_run(run_id))
        db.session.rollback()
    control = control or RunControl(timeout=float(current_app.config.get("API_ENGINE_MAX_TIMEOUT", 300)))
    config = _database_config()
    config["API_ENGINE_STORAGE_KEY"] = current_app.config.get("API_ENGINE_STORAGE_KEY")
    # The final transaction fences ownership/cancellation itself. A post-commit
    # ownership probe would reject the ownership the transaction just released.
    stop = current_app.extensions.get("api_engine_worker", {}).get("stop")
    previous_probe, control.probe = control.probe, (lambda: not stop.is_set()) if stop is not None else None
    try:
        snapshot = control.call(_db_operation, config, run_id, token, "finish", value, cleanup=True)
        return ApiEngineRun(**snapshot)
    except Exception:
        current_app.logger.warning("API engine final acknowledgement unavailable; query run_id for durable state")
        return ApiEngineRun(**fallback)
    finally:
        control.probe = previous_probe


def _finish_transaction(run_id, token, value):
    db.session.rollback()
    record = _owned(run_id, token).first()
    if record is None:
        return get_run(run_id)
    expected_cancel = record.cancel_requested
    value = deepcopy(value)
    if "_host_failure" in value:
        failure = value["_host_failure"]
        value = _interrupted_result(record, failure["lifecycle"], failure["reason"])
        value.update(failure.get("overrides", {}))
    if expected_cancel:
        value["lifecycle"], value["gate"] = "cancelled", "blocked"
        if value.get("verdict") not in {"failed", "error"}:
            value["verdict"] = "incomplete"
        value["reasons"] = list(value.get("reasons", [])) + ["cancel_requested"]
    state = value.get("lifecycle", "finished")
    if state not in TERMINAL:
        state = "finished"
    changed = _owned(run_id, token).filter_by(cancel_requested=expected_cancel).update(
        {"state": state, "result": value, "finished_at": utcnow(), "worker_token": None,
         "lease_expires_at": None, "version": ApiEngineRun.version + 1}, synchronize_session=False)
    if not changed:
        db.session.rollback()
        return _finish_transaction(run_id, token, value)
    record = get_run(run_id)
    _release_capacity(record, was_running=True)
    _project_legacy(record)
    # Prepare the response before commit so obtaining it cannot trigger a later
    # lazy-load SQL query beyond the acknowledged terminal transaction.
    db.session.flush()
    snapshot = _run_snapshot(record)
    db.session.commit()
    return ApiEngineRun(**snapshot)


def _project_legacy(record):
    """One legacy statistic source per managed run; projections never drive gate."""
    from app.models.automation import TaskExecution, TaskExecutionDetail
    from app.models.result import TestResult
    value = record.result or {}
    steps = value.get("steps", [])
    if record.legacy_execution_id:
        legacy = db.session.get(TaskExecution, record.legacy_execution_id)
        if legacy:
            legacy.status = "cancelled" if record.state == "cancelled" else (
                "completed" if value.get("gate") == "passed" else value.get("verdict", "incomplete"))
            legacy.finished_at = record.finished_at
            legacy.duration = value.get("duration", 0)
            legacy.total_cases = len(steps)
            legacy.passed_count = sum(s.get("status") == "passed" for s in steps)
            legacy.failed_count = sum(s.get("status") == "failed" for s in steps)
            legacy.error_count = sum(s.get("status") == "error" for s in steps)
            legacy.error_message = None if value.get("gate") == "passed" else str(value.get("verdict", "incomplete"))
            for step in steps:
                response = step.get("response") or {}
                db.session.add(TaskExecutionDetail(execution_id=legacy.id,
                    case_id=step.get("case_id") or step.get("api_id"), case_name=step.get("name", ""),
                    status=step.get("status", "unverified"), actual_status=response.get("status_code"),
                    actual_response=response.get("body"), duration=step.get("duration", 0), error_message=step.get("error")))
    elif record.source.get("type") == "test_cases":
        for item in steps:
            if not item.get("case_id"):
                continue
            identity = item.get("instance_id") or str(item.get("step_index", 0))
            step = ApiEngineStep.query.filter_by(run_id=record.run_id, instance_id=identity).first()
            if step is None:
                step = ApiEngineStep(run_id=record.run_id, instance_id=identity,
                                     position=int(item.get("step_index", 0)), payload=item)
                db.session.add(step)
            if step.legacy_result_id:
                continue
            response = item.get("response") or {}
            legacy = TestResult(case_id=item["case_id"], status=item.get("status", "unverified"),
                                actual_status=response.get("status_code"), actual_response=response.get("body"),
                                duration=item.get("duration", 0), error_message=item.get("error"))
            db.session.add(legacy)
            db.session.flush()
            step.legacy_result_id = legacy.id


def run_sync(payload, *, capture_request=False, **kwargs):
    if capture_request:
        # Recovery commits on its own; never run it inside submission's atomic
        # capacity/ownership transaction.
        recover_expired()
    record, created = submit(payload, _inline_claim=capture_request, **kwargs)
    run_id = record.run_id
    if capture_request:
        if created:
            return run_claimed(run_id, record.worker_token, capture_request=True), created
        # A reused idempotency key is observation only. Never re-execute an
        # existing queued/running/finished operation to reconstruct raw evidence.
    elif record.state == "queued":
        claimed = claim_next(run_id)
        if claimed:
            return run_claimed(*claimed), created
    deadline = time.monotonic() + float(current_app.config.get("API_ENGINE_SYNC_WAIT_SECONDS", 10))
    while record.state in ACTIVE and time.monotonic() < deadline:
        db.session.rollback()
        time.sleep(0.05)
        record = get_run(run_id)
    return record, created


def init_api_engine_host(app):
    """Fixed worker count; lifecycle owned by this app instance, never per submit."""
    if not automation_enabled(app.config) or not app.config.get("API_ENGINE_WORKER_ENABLED", True):
        return
    if "api_engine_worker" in app.extensions:
        return
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            with app.app_context():
                try:
                    claimed = claim_next()
                    if claimed:
                        run_claimed(*claimed)
                except Exception:
                    # Never log raw exception text: drivers/plugins can embed secrets.
                    app.logger.error("API engine worker failed; pending ownership will be recovered")
                    db.session.rollback()
                finally:
                    db.session.remove()
            stop.wait(0.25)

    threads = [threading.Thread(target=loop, name=f"api-engine-{index}", daemon=True)
               for index in range(max(1, int(app.config.get("API_ENGINE_CONCURRENCY", 2))))]
    app.extensions["api_engine_worker"] = {"stop": stop, "threads": threads}
    # WSGI/process-manager shutdown hooks may call the same idempotent function.
    # atexit handles an orderly Python shutdown without replacing server signals.
    atexit.register(stop_api_engine_host, app)
    for thread in threads:
        thread.start()


def stop_api_engine_host(app, timeout=5):
    worker = app.extensions.get("api_engine_worker")
    if not worker:
        return True
    worker["stop"].set()
    deadline = time.monotonic() + timeout
    for thread in worker["threads"]:
        thread.join(max(0, deadline - time.monotonic()))
    return not any(thread.is_alive() for thread in worker["threads"])


def payload_for_apis(api_ids, project_id, *, mode="verify", overrides=None, **options):
    from app.engine.api_engine.loaders.api_model_loader import ApiModelLoader
    if not isinstance(api_ids, list) or not api_ids or len(api_ids) > 1000:
        raise HostError("invalid_ids", "api_ids 必须包含 1～1000 个 ID")
    from app.models.api import Api
    from app.services.project_settings import get_project_settings
    loader = ApiModelLoader()
    settings = get_project_settings(project_id)
    requests = []
    for index, api_id in enumerate(api_ids):
        values = (overrides or {}).get(str(api_id), (overrides or {}).get(api_id, {}))
        api = Api.query.filter_by(id=api_id, project_id=project_id).first()
        values = request_with_project_defaults(project_id, values, api=api, settings=settings)
        item = loader.load_request(api_id=api_id, project_id=project_id, overrides=values).to_dict()
        item["step_id"] = f"api-{api_id}-{index}"
        requests.append(item)
    return {"schema_version": "2.0", "name": options.get("name") or "api-sequence",
            "mode": mode, "requests": requests, "initial_variables": options.get("initial_variables") or {},
            "fail_strategy": options.get("fail_strategy") or "continue"}


def payload_for_cases(cases, *, timeout=30, mode="verify"):
    from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
    if not cases or len(cases) > 1000:
        raise HostError("invalid_cases", "用例数必须为 1～1000")
    projects = {case.project_id for case in cases}
    if len(projects) != 1:
        raise HostError("mixed_projects", "一次运行不能混用多个项目的用例", 403)
    requests = []
    for index, case in enumerate(cases):
        item = TestCaseLoader().load_request(case=case).to_dict()
        item["step_id"] = f"case-{case.id}-{index}"
        if getattr(case, "api_id", None) is None:
            item["timeout"] = timeout
        requests.append(item)
    return {"schema_version": "2.0", "name": "test-case-sequence", "mode": mode, "requests": requests}


def payload_for_automation(task_id, environment_id=None):
    from app.models.automation import AutomationTask
    task = db.session.get(AutomationTask, task_id)
    if task is None or task.is_deleted or task.status != 1:
        raise HostError("task_not_found", "任务不存在或已停用", 404)
    from app.services.automation_plans import build_plan
    return task, build_plan(task), environment_id if environment_id is not None else task.environment_id


def legacy_execution_data(execution, *, include_result=True):
    result = execution.to_dict()
    managed = ApiEngineRun.query.filter_by(legacy_execution_id=execution.id).first()
    if managed:
        result.update(managed.to_dict(include_result=include_result))
        result["id"] = execution.id
        result["stats"] = (managed.result or {}).get("stats", {})
    else:
        result.update(schema_version="legacy", verdict="unknown", report_status="unknown", gate="blocked")
    return result


def legacy_test_result_data(record):
    value = record.to_dict()
    step = ApiEngineStep.query.filter_by(legacy_result_id=record.id).first()
    if step:
        run = get_run(step.run_id)
        public = run.to_dict()
        value.update(run_id=run.run_id, lifecycle=run.state, verdict=public["verdict"],
                     report_status=public["report_status"], gate=public["gate"],
                     evidence=step.payload)
    else:
        value.update(schema_version="legacy", verdict="unknown", report_status="unknown", gate="blocked")
    return value
