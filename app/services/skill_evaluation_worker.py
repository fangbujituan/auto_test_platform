"""Durable Skill evaluation worker; web requests never execute agent processes."""
from copy import deepcopy
from datetime import timedelta
import json
import logging
import math
from pathlib import Path
import threading
import time
import uuid

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.skill_evaluation import SkillEvaluationPlan, SkillEvaluationRun, SkillExecutionUnit, utcnow
from app.models.skill_evaluation_coordinator import SkillEvaluationCoordinator
from app.services.skill_evaluation_evidence import canonical_digest, evidence_reference, file_manifest, result_root, safe_evidence_path, verify_run_evidence
from app.services.skill_evaluation_policy import evaluate_gate


logger = logging.getLogger(__name__)
ACTIVE = ("preparing", "running", "grading")
RETRYABLE = {"MODEL_RATE_LIMIT", "MODEL_UNAVAILABLE", "RUNTIME_UNAVAILABLE"}


class WorkerCancelled(Exception):
    pass


class WorkerLeaseLost(Exception):
    pass


class PlanBudgetExceeded(Exception):
    pass


def claim_next(config):
    """Serialize quota+claim using an actual write lock on SQLite and MySQL."""
    # End any prior read snapshot before acquiring the mutex (MySQL RR).
    db.session.commit()
    locked = SkillEvaluationCoordinator.query.filter_by(id=1).update(
        {"revision": SkillEvaluationCoordinator.revision + 1}, synchronize_session=False)
    if not locked:
        try:
            db.session.add(SkillEvaluationCoordinator(id=1, revision=0))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
        SkillEvaluationCoordinator.query.filter_by(id=1).update(
            {"revision": SkillEvaluationCoordinator.revision + 1}, synchronize_session=False)
    if SkillEvaluationRun.query.filter(SkillEvaluationRun.status.in_(ACTIVE)).count() >= int(config.get("SKILL_EVALUATION_MAX_CONCURRENT_RUNS", 20)):
        db.session.rollback()
        return None
    full_projects = db.session.query(SkillEvaluationRun.project_id).filter(
        SkillEvaluationRun.status.in_(ACTIVE)).group_by(SkillEvaluationRun.project_id).having(
            func.count(SkillEvaluationRun.id) >= int(config.get("SKILL_EVALUATION_PROJECT_CONCURRENCY", 2)))
    candidates = SkillEvaluationRun.query.filter_by(status="queued", cancel_requested=False).filter(
        ~SkillEvaluationRun.project_id.in_(full_projects)).order_by(
        SkillEvaluationRun.created_at, SkillEvaluationRun.id).limit(100).all()
    for run in candidates:
        count = SkillEvaluationRun.query.filter(SkillEvaluationRun.project_id == run.project_id,
                                                SkillEvaluationRun.status.in_(ACTIVE)).count()
        if count >= int(config.get("SKILL_EVALUATION_PROJECT_CONCURRENCY", 2)):
            continue
        token = uuid.uuid4().hex
        changed = SkillEvaluationRun.query.filter_by(id=run.id, status="queued", cancel_requested=False).update({
            "status": "preparing", "worker_token": token, "started_at": utcnow(),
            "lease_expires_at": utcnow() + timedelta(seconds=float(config.get("SKILL_EVALUATION_LEASE_SECONDS", 60))),
        }, synchronize_session=False)
        if changed:
            run_id = run.id
            db.session.commit()
            return run_id, token
    db.session.rollback()
    return None


def recover_expired():
    """Do not replay a process with unknown external side effects."""
    rows = SkillEvaluationRun.query.filter(SkillEvaluationRun.status.in_(ACTIVE),
        SkillEvaluationRun.lease_expires_at < utcnow()).all()
    count = 0
    for row in rows:
        changed = SkillEvaluationRun.query.filter_by(id=row.id, worker_token=row.worker_token).filter(
            SkillEvaluationRun.lease_expires_at < utcnow()).update({
                "status": "failed", "finished_at": utcnow(), "worker_token": None, "lease_expires_at": None,
                "error_message": "执行节点失联，需确认隔离和资源清理后重新验收，任务未自动重放。",
                "gate": {"status": "inconclusive", "reasons": [{"code": "WORKER_LOST", "message": "执行节点失联，清理状态未知"}]},
            }, synchronize_session=False)
        count += changed
        if changed:
            for unit in SkillExecutionUnit.query.filter_by(run_id=row.id).filter(
                    SkillExecutionUnit.status.in_(["pending", "running"])).all():
                unit.result = _invalid("WORKER_LOST", "执行节点失联，本单元未获完整执行证据", cleanup=unit.status == "pending")
                unit.status = "inconclusive"
    db.session.commit()
    return count


def _invalid(code, message, cleanup=False):
    return {"validity": "invalid", "outcome": "inconclusive", "assertions": [],
            "activation": {"supported": False, "observed": None, "evidence": []},
            "evidence": [], "evidenceComplete": False, "cleanupComplete": cleanup,
            "error": {"code": code, "message": message}, "usage": {}, "runtimeKind": "real_agent"}


def _archive_result(result, attempt_dir, run_dir):
    """Hash the exported evidence and rewrite its paths to run-relative ones."""
    result = deepcopy(result)
    manifest, replacements = [], {}
    for item in result.get("evidence", []):
        path = safe_evidence_path(attempt_dir, item["path"])
        actual = file_manifest(path, attempt_dir)
        if actual["sha256"] != item.get("sha256") or actual["size"] != item.get("size"):
            raise ValueError("运行器证据摘要不匹配")
        saved = file_manifest(path, run_dir)
        manifest.append(saved)
        replacements[item["path"]] = saved["path"]
    if result.get("evidenceComplete") and not manifest:
        raise ValueError("运行器声明证据完整但没有导出任何证据")
    result["evidence"] = manifest
    def rewrite(reference):
        relative, line = evidence_reference(reference)
        if relative not in replacements:
            raise ValueError("断言引用了未导出的证据")
        return replacements[relative] + (f"#L{line}" if line is not None else "")
    for assertion in result.get("assertions", []):
        references = assertion.get("evidence")
        if isinstance(references, list):
            assertion["evidence"] = [rewrite(ref) for ref in references]
    activation = result.get("activation") or {}
    if isinstance(activation.get("evidence"), list):
        activation["evidence"] = [rewrite(ref) for ref in activation["evidence"]]
    return result, manifest


def run_claimed(app, run_id, token, execute=None):
    from app.services.skill_evaluation_runtime import execute_unit
    from app.services.skill_evaluation_service import issue_qualification, validate_plan_snapshot

    execute = execute or execute_unit
    with app.app_context():
        run = SkillEvaluationRun.query.filter_by(id=run_id, worker_token=token).first()
        if run is None:
            return
        plan = db.session.get(SkillEvaluationPlan, run.plan_id)
        snapshot = deepcopy(plan.snapshot)
        started = time.monotonic()
        max_seconds = snapshot.get("budget", {}).get("maxSeconds", 3600)
        run_dir = result_root(app.config) / str(run_id)
        manifest = []
        total_usage = {"durationMs": 0, "tokens": 0, "cost": 0, "turns": 0, "toolCalls": 0}
        known_usage = dict(total_usage)
        unknown_usage = set()
        last_heartbeat = 0.0
        current_unit = None

        def owned():
            return SkillEvaluationRun.query.filter_by(id=run_id, worker_token=token)

        def record_usage(result):
            usage = result.get("usage") or {}
            for key in total_usage:
                value = usage.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                    known_usage[key] += value
                else:
                    unknown_usage.add(key)
                total_usage[key] = None if key in unknown_usage else known_usage[key]

        def budget_check(final=False):
            if time.monotonic() - started >= max_seconds:
                raise PlanBudgetExceeded("计划执行时长已达到预算，未完成的场景不予放行")
            for limit, key in (("maxTokens", "tokens"), ("maxCost", "cost"), ("maxTurns", "turns"), ("maxToolCalls", "toolCalls")):
                maximum = snapshot.get("budget", {}).get(limit)
                if maximum is not None and (known_usage[key] > maximum if final else known_usage[key] >= maximum):
                    raise PlanBudgetExceeded(f"计划 {limit} 已达到预算，停止派发剩余场景")
                if maximum is not None and key in unknown_usage:
                    raise PlanBudgetExceeded(f"运行器没有返回完整 {key} 用量，无法继续执行预算内的剩余场景")

        def pulse(force=False, check_budget=True):
            nonlocal last_heartbeat
            if not force and time.monotonic() - last_heartbeat < 1:
                return
            db.session.expire_all()
            record = owned().first()
            if record is None:
                raise WorkerLeaseLost("执行所有权已失效")
            if record.cancel_requested:
                raise WorkerCancelled("用户取消了本次验收")
            if check_budget:
                budget_check()
            changed = owned().filter_by(cancel_requested=False).update({
                "lease_expires_at": utcnow() + timedelta(seconds=float(app.config.get("SKILL_EVALUATION_LEASE_SECONDS", 60)))
            }, synchronize_session=False)
            db.session.commit()
            if not changed:
                raise WorkerCancelled("运行取消或所有权已变化")
            last_heartbeat = time.monotonic()

        def persist_unit(unit, result, attempts, status="completed"):
            pulse(True, check_budget=False)
            owner_exists = db.session.query(SkillEvaluationRun.id).filter(
                SkillEvaluationRun.id == run_id, SkillEvaluationRun.worker_token == token,
                SkillEvaluationRun.status.in_(ACTIVE), SkillEvaluationRun.cancel_requested.is_(False)).exists()
            changed = SkillExecutionUnit.query.filter_by(id=unit.id, run_id=run_id).filter(owner_exists).update(
                {"result": result, "attempts": deepcopy(attempts), "status": status}, synchronize_session=False)
            if not changed:
                db.session.rollback()
                current = owned().first()
                if current and current.cancel_requested:
                    raise WorkerCancelled("结果提交前收到取消请求")
                raise WorkerLeaseLost("执行单元已不存在")
            db.session.commit()

        status, error, interrupted_result = "completed", None, None
        try:
            pulse(True)
            validate_plan_snapshot(plan)
            run_dir.parent.mkdir(parents=True, exist_ok=True)
            run_dir.mkdir(mode=0o700)  # Never overwrite a prior execution directory.
            (run_dir / "units").mkdir()
            owned().update({"status": "running"}, synchronize_session=False)
            db.session.commit()
            cases = {case["id"]: case for case in snapshot["suite"]["cases"]}
            units = SkillExecutionUnit.query.filter_by(run_id=run_id).order_by(SkillExecutionUnit.id).all()
            for unit in units:
                current_unit = unit
                pulse(True)
                package = snapshot["skill"] if unit.configuration == "candidate" else snapshot.get("baseline") if unit.configuration == "baseline" else None
                packages = deepcopy(snapshot.get("commonSkills", []))
                for common in packages:
                    common["role"] = "common"
                if package:
                    packages.append({**deepcopy(package), "role": "target"})
                attempts = []
                for number in range(1, 3):
                    attempt_dir = run_dir / "units" / str(unit.id) / f"attempt-{number}"
                    attempt_dir.mkdir(parents=True, mode=0o700)
                    owner_exists = owned().filter(SkillEvaluationRun.cancel_requested.is_(False),
                        SkillEvaluationRun.status.in_(ACTIVE)).exists()
                    changed = SkillExecutionUnit.query.filter_by(id=unit.id).filter(owner_exists).update(
                        {"status": "running"}, synchronize_session=False)
                    db.session.commit()
                    if not changed:
                        pulse(True)
                        raise WorkerLeaseLost("执行单元所有权已变化")
                    case = deepcopy(cases[unit.case_id])
                    case["executionBudget"] = deepcopy(snapshot.get("budget", {}))
                    for limit, key in (("maxTokens", "tokens"), ("maxCost", "cost"), ("maxTurns", "turns"), ("maxToolCalls", "toolCalls")):
                        if limit in case["executionBudget"]:
                            case["executionBudget"][limit] -= known_usage[key]
                    case["timeoutSeconds"] = min(case.get("timeoutSeconds", 600),
                                                 max(1, int(max_seconds - (time.monotonic() - started))))
                    result = execute(snapshot["runtime"], case, packages, attempt_dir, pulse)
                    result, exported = _archive_result(result, attempt_dir, run_dir)
                    manifest.extend(exported)
                    attempts.append({"number": number, "outcome": result.get("outcome"),
                                     "error": result.get("error"), "usage": result.get("usage", {}),
                                     "evidence": deepcopy(result.get("evidence", []))})
                    record_usage(result)
                    persist_unit(unit, result, attempts)
                    code = (result.get("error") or {}).get("code")
                    retry_safe = result.get("safeToRetry") is True
                    if not (number == 1 and result.get("validity") == "invalid" and code in RETRYABLE
                            and retry_safe and result.get("cleanupComplete") is True):
                        break
                    pulse(True)
                current_unit = None
            # All units have ended: reaching the exact final budget is allowed.
            budget_check(final=True)
            pulse(True, check_budget=False)
        except WorkerLeaseLost:
            db.session.rollback()
            logger.warning("Skill run %s lost its lease; no result overwrite", run_id)
            return
        except WorkerCancelled as exc:
            status, error = "cancelled", ("USER_CANCELLED", str(exc))
            interrupted_result = getattr(exc, "execution_result", None)
        except PlanBudgetExceeded as exc:
            status, error = "failed", ("PLAN_BUDGET_EXCEEDED", str(exc))
            interrupted_result = getattr(exc, "execution_result", None)
        except Exception as exc:
            logger.exception("Skill run %s failed", run_id)
            status, error = "failed", ("EXECUTION_ERROR", "执行失败，请检查运行组合、冻结包与服务端日志")
        finally:
            db.session.rollback()

        run = owned().first()
        if run is None:
            return
        cancel_seen = bool(run.cancel_requested)
        if cancel_seen:
            status, error = "cancelled", ("USER_CANCELLED", "用户取消了本次验收")
        if current_unit is not None:
            existing = db.session.get(SkillExecutionUnit, current_unit.id)
            if existing and existing.status != "completed":
                partial = _invalid(*(error or ("EXECUTION_ERROR", "执行未完成")))
                if interrupted_result is not None:
                    try:
                        partial, exported = _archive_result(interrupted_result, attempt_dir, run_dir)
                        manifest.extend(exported)
                        record_usage(partial)
                        partial.update(validity="invalid", outcome="inconclusive", error={"code": error[0], "message": error[1]})
                    except (OSError, ValueError, TypeError, KeyError):
                        logger.exception("Skill run %s interrupted evidence archival failed", run_id)
                existing.result = partial
                existing.status = "inconclusive"
        units = SkillExecutionUnit.query.filter_by(run_id=run_id).order_by(SkillExecutionUnit.id).all()
        report = {"schemaVersion": 1, "snapshotDigest": run.snapshot_digest,
                  "purpose": snapshot.get("purpose"), "runtimeId": snapshot.get("runtime", {}).get("id"),
                  "configurations": snapshot.get("configurations"), "usage": total_usage,
                  "knownUsageSubtotal": known_usage,
                  "cleanupComplete": all(u.status == "pending" or u.result and u.result.get("cleanupComplete") is True for u in units),
                  "resultDigests": {str(u.id): canonical_digest(u.result) for u in units if u.result},
                  "evidenceComplete": False, "evidenceManifest": manifest}
        try:
            if run_dir.is_dir() and not run_dir.is_symlink():
                data = {**report, "units": [u.to_dict() for u in units]}
                (run_dir / "report.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                manifest.append(file_manifest(run_dir / "report.json", run_dir))
        except (OSError, ValueError):
            logger.exception("Skill run %s evidence archival failed", run_id)
            status, error = "failed", ("ARCHIVE_FAILED", "证据归档失败，不能放行")
        # Stage unit writes in the transaction; the final run UPDATE fences them
        # using the owner token so an expired worker cannot publish stale data.
        db.session.flush()
        from types import SimpleNamespace
        evidence_view = SimpleNamespace(id=run.id, plan_id=run.plan_id,
                                        snapshot_digest=run.snapshot_digest, report=report)
        verified = verify_run_evidence(app.config, evidence_view, units)
        report["evidenceComplete"] = verified["complete"]
        gate = evaluate_gate(snapshot, [u.to_dict() for u in units], run_status=status,
                             cleanup_complete=report["cleanupComplete"], evidence_complete=verified["complete"])
        gate["reasons"].extend(verified["issues"])
        if error:
            gate["reasons"].append({"code": error[0], "message": error[1]})
        final_values = {"report": deepcopy(report), "gate": gate, "status": status,
                        "finished_at": utcnow(), "error_message": error[1] if error else None,
                        "worker_token": None, "lease_expires_at": None}
        changed = owned().filter_by(cancel_requested=cancel_seen).update(final_values, synchronize_session=False)
        if not changed:
            # A concurrent cancellation wins; a lost lease must never write.
            final_values.update(status="cancelled", error_message="用户取消了本次验收",
                gate=evaluate_gate(snapshot, [u.to_dict() for u in units], run_status="cancelled",
                                   cleanup_complete=report["cleanupComplete"], evidence_complete=verified["complete"]))
            changed = owned().filter_by(cancel_requested=True).update(final_values, synchronize_session=False)
            status = "cancelled"
        if not changed:
            db.session.rollback()
            return
        db.session.commit()
        if status == "completed" and gate["status"] == "passed":
            try:
                run = db.session.get(SkillEvaluationRun, run_id)
                issue_qualification(run)
                db.session.commit()
            except Exception:
                db.session.rollback()
                logger.exception("Skill run %s qualification could not be issued", run_id)


def run_next(app, execute=None):
    with app.app_context():
        recover_expired()
        claimed = claim_next(app.config)
    if claimed:
        run_claimed(app, *claimed, execute=execute)
    return bool(claimed)


class SkillEvaluationWorker:
    def __init__(self, app):
        self.app = app
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="skill-evaluation-worker", daemon=True)

    def run(self):
        while not self.stop_event.is_set():
            try:
                if run_next(self.app):
                    continue
            except Exception:
                logger.exception("Skill evaluation queue poll failed")
            self.stop_event.wait(2)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()


def init_skill_evaluation_worker(app):
    import os
    if app.testing or not app.config.get("SKILL_EVALUATION_WORKER_ENABLED", False):
        return
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    if "skill_evaluation_worker" not in app.extensions:
        worker = SkillEvaluationWorker(app)
        app.extensions["skill_evaluation_worker"] = worker
        worker.start()


if __name__ == "__main__":
    from app import create_app
    application = create_app(start_background_services=False)
    worker = SkillEvaluationWorker(application)
    try:
        worker.run()
    except KeyboardInterrupt:
        worker.stop()
