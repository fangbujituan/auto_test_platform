"""Database-backed evaluation worker, usable in-process or as a separate process."""
from copy import deepcopy
from datetime import timedelta
import json
import logging
import os
from pathlib import Path
import threading
import time
import uuid

from app.models.base import db
from app.models.evaluation import Evaluation, utcnow, iso_utc
from app.services.evaluation_runner import (
    EvaluationCancelled, EvaluationError, collect_artifacts, execute_suite,
)


logger = logging.getLogger(__name__)
LEASE_SECONDS = 60


def recover_expired():
    """Fail interrupted runs rather than automatically repeating external actions."""
    expired = Evaluation.query.filter(
        Evaluation.status == "running", Evaluation.lease_expires_at < utcnow(),
        Evaluation.is_demo.is_(False),
    ).all()
    for record in expired:
        stages = deepcopy(record.stages)
        for stage in stages:
            if stage["status"] == "active":
                stage.update(status="error", meta="执行中断")
        Evaluation.query.filter(
            Evaluation.id == record.id, Evaluation.status == "running",
            Evaluation.is_demo.is_(False),
            Evaluation.lease_expires_at < utcnow(),
            Evaluation.cancel_requested == record.cancel_requested,
        ).update({
            "status": "cancelled" if record.cancel_requested else "failed",
            "error_message": "执行进程已中断，请新建测评后重试。",
            "finished_at": utcnow(), "stages": stages, "worker_token": None,
            "lease_expires_at": None,
        }, synchronize_session=False)
    db.session.commit()


def claim_next():
    """Compare-and-set makes a queued job claimable by only one worker."""
    recover_expired()
    ids = db.session.query(Evaluation.id).filter_by(status="queued", is_deleted=False, is_demo=False).order_by(Evaluation.created_at, Evaluation.id).limit(10).all()
    for (evaluation_id,) in ids:
        token = uuid.uuid4().hex
        changed = Evaluation.query.filter_by(id=evaluation_id, status="queued", is_deleted=False, is_demo=False).update({
            "status": "running", "worker_token": token, "started_at": utcnow(),
            "lease_expires_at": utcnow() + timedelta(seconds=LEASE_SECONDS),
        }, synchronize_session=False)
        db.session.commit()
        if changed:
            return evaluation_id, token
    return None


def run_claimed(app, evaluation_id, token):
    """Persist stage transitions and stop actual subprocesses on cancellation."""
    with app.app_context():
        record = db.session.get(Evaluation, evaluation_id)
        if not record or record.is_demo or record.worker_token != token or record.status != "running":
            return
        stages = deepcopy(record.stages)
        suite = deepcopy(record.suite_snapshot)
        root = Path(app.config["EVALUATION_RESULTS_DIR"]).resolve()
        directory = root / str(evaluation_id)
        last_pulse = 0.0
        current_stage = "prepare"
        event_offset = 0

        def read_events():
            nonlocal event_offset
            path = directory / "events.jsonl"
            if not path.is_file():
                return False
            changed = False
            with path.open("rb") as stream:
                stream.seek(event_offset)
                for _ in range(50):
                    line = stream.readline(65536)
                    if not line or not line.endswith(b"\n"):
                        break
                    event_offset = stream.tell()
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if not isinstance(event, dict) or event.get("event") not in {"case_started", "case_completed"}:
                        continue
                    payload = event.get("payload") or {}
                    if not isinstance(payload, dict):
                        continue
                    title = str(payload.get("title") or payload.get("case_id") or "用例")[:300]
                    text = f"开始用例：{title}" if event["event"] == "case_started" else f"用例结束：{title} · {payload.get('status', '')}"
                    stage = next(item for item in stages if item["id"] == "execute")
                    stage["logs"] = [*stage["logs"], {"time": event.get("time") or iso_utc(utcnow()), "message": text, "level": "info"}][-100:]
                    changed = True
            return changed

        def owned():
            return Evaluation.query.filter_by(id=evaluation_id, worker_token=token, status="running", is_demo=False).filter(Evaluation.lease_expires_at > utcnow())

        def pulse(force=False):
            nonlocal last_pulse
            now = time.monotonic()
            if not force and now - last_pulse < 0.5:
                return
            db.session.expire_all()
            current = owned().first()
            if current is None:
                raise EvaluationCancelled("执行租约已失效，任务已停止。")
            if current.cancel_requested:
                raise EvaluationCancelled("测评已取消。")
            updates = {"lease_expires_at": utcnow() + timedelta(seconds=LEASE_SECONDS)}
            if read_events():
                updates["stages"] = deepcopy(stages)
            changed = owned().filter_by(cancel_requested=False).update(updates, synchronize_session=False)
            db.session.commit()
            if not changed:
                raise EvaluationCancelled("测评已取消。")
            last_pulse = now

        def stage_update(stage_id, status, message=None, **fields):
            nonlocal current_stage
            pulse(True)
            current_stage = stage_id
            stage = next(item for item in stages if item["id"] == stage_id)
            stage.update(status=status, meta={"active": "进行中", "complete": "已完成", "error": "失败"}[status], **fields)
            if message:
                stage["logs"].append({"time": iso_utc(utcnow()), "message": message, "level": "error" if status == "error" else "info"})
            changed = owned().filter_by(cancel_requested=False).update({"stages": deepcopy(stages)}, synchronize_session=False)
            db.session.commit()
            if not changed:
                raise EvaluationCancelled("测评已取消。")

        def finish(status, error=None, summary=None):
            # Cancellation wins the last write race with a completed process.
            db.session.expire_all()
            current = owned().first()
            if current is None:
                return
            if current.cancel_requested:
                status, error = "cancelled", "测评已取消。"
            stage = next(item for item in stages if item["id"] == current_stage)
            if status in {"cancelled", "failed"} and error:
                stage.update(status="cancelled" if status == "cancelled" else "error", meta="已取消" if status == "cancelled" else "失败")
                stage["logs"].append({"time": iso_utc(utcnow()), "message": error, "level": "error"})
            if directory.is_dir() and not directory.is_symlink():
                stages[-1]["artifacts"] = collect_artifacts(directory)
            # A conditional predicate handles a cancellation arriving after the read.
            changed = owned().filter_by(cancel_requested=current.cancel_requested).update({
                "status": status, "stages": deepcopy(stages), "summary": summary or {},
                "error_message": error, "finished_at": utcnow(),
                "worker_token": None, "lease_expires_at": None,
            }, synchronize_session=False)
            db.session.commit()
            if not changed:
                finish("cancelled", "测评已取消。", summary)

        try:
            stage_update("prepare", "active", "正在准备独立结果目录。")
            root.mkdir(parents=True, exist_ok=True)
            if directory.exists():
                raise EvaluationError("测评结果目录已存在，未覆盖原有结果。")
            directory.mkdir(mode=0o700)
            if suite.get("source"):
                from app.services.evaluation_sources import materialize_skill
                suite = materialize_skill(suite, directory, pulse)
            stage_update("prepare", "complete", "执行配置已从创建时的套件快照加载。")
            stage_update("execute", "active", "测评程序已启动；完整输出将保存到执行日志。")
            checks, summary = execute_suite(suite, directory, pulse)
            if suite["engine"] == "command":
                for name in ("stdout.log", "stderr.log"):
                    output = (directory / name).read_text(encoding="utf-8", errors="replace").strip()
                    if output:
                        stages[1]["logs"].append({"time": iso_utc(utcnow()), "message": f"{name}: {output[:8000]}", "level": "info"})
            stage_update("execute", "complete", f"程序执行结束，退出码 {summary['exitCode']}。")
            stage_update("grade", "active", "正在读取断言结果。")
            failed = bool(summary["failed"] or summary["errors"])
            stage_update("grade", "error" if failed else "complete", "评分结果已保存。", checks=checks,
                         summary=f"{summary['passed']} 通过 · {summary['failed']} 失败 · {summary['errors']} 错误 · {summary['skipped']} 跳过")
            stage_update("report", "active", "正在收集结果文件。")
            stage_update("report", "complete", "报告与执行日志已生成。", artifacts=collect_artifacts(directory))
            finish("failed" if failed else "completed", summary=summary)
        except EvaluationCancelled as exc:
            db.session.rollback()
            finish("cancelled", str(exc))
        except Exception as exc:
            db.session.rollback()
            logger.exception("Evaluation %s failed", evaluation_id)
            message = str(exc) if isinstance(exc, EvaluationError) else "测评执行异常，请查看服务端日志。"
            finish("failed", message)
        finally:
            db.session.remove()


def run_next(app):
    with app.app_context():
        claimed = claim_next()
    if claimed:
        run_claimed(app, *claimed)
    return bool(claimed)


class EvaluationWorker:
    def __init__(self, app):
        self.app = app
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="evaluation-worker", daemon=True)

    def run(self):
        while not self.stop_event.is_set():
            try:
                if run_next(self.app):
                    continue
            except Exception:
                logger.exception("Evaluation queue polling failed")
            self.stop_event.wait(2)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()


def init_evaluation_worker(app):
    if app.testing or not app.config.get("EVALUATION_WORKER_ENABLED", True):
        return
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return  # Only the reloader child should own a development worker.
    if "evaluation_worker" not in app.extensions:
        worker = EvaluationWorker(app)
        app.extensions["evaluation_worker"] = worker
        worker.start()


if __name__ == "__main__":
    from app.flask_app import create_app
    EvaluationWorker(create_app(start_background_services=False)).run()
