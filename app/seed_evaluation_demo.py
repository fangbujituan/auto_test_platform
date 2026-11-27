"""Explicit, idempotent demo records for the three evaluation modules.

This module never starts Flask, a worker, an Agent, or an external command.
All generated records and report files are marked as simulated data.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil

from flask import Flask, current_app
from sqlalchemy import inspect

from app.config.settings import config
from app.migrations.evaluation_migration import migrate_evaluation_schema
from app.models.base import db
from app.models.evaluation import Evaluation, iso_utc, utcnow
from app.models.user import User
from app.services.evaluation_service import initial_stages


DEMO_PREFIX = "atp-demo-v1-"
DEMO_NOTICE = "演示数据：内容由 mock 生成，未执行真实 Agent、Skill 或 CLI。"
KINDS = ("skill", "agent", "cli")
STATUSES = ("completed", "failed", "running", "queued", "pending", "cancelled",
            "completed", "completed", "failed", "completed", "completed", "completed")
AGENTS = (("codex", "Codex"), ("tenantry_agent", "租户A Agent"), ("example_agent", "示例 Agent"), ("kiro", "Kiro"))
SCENARIOS = {
    "skill": [
        ("接口用例生成", "/demo/skills/api-case-generator/SKILL.md"),
        ("远程 Skill 输出格式检查", "https://github.com/example/atp-demo-skills"),
        ("文档摘要能力测评", "/demo/skills/document-summary"),
        ("代码审查 Skill 回归", "https://github.com/example/atp-demo-skills"),
        ("测试报告生成", "/demo/skills/test-report/SKILL.md"),
        ("多步骤任务执行", "https://github.com/example/atp-demo-skills"),
        ("参数识别与补全", "/demo/skills/argument-helper"),
        ("知识检索与引用", "https://github.com/example/atp-demo-skills"),
        ("异常输入处理", "/demo/skills/error-handler/SKILL.md"),
        ("结构化结果输出", "https://github.com/example/atp-demo-skills"),
        ("文件产物完整性", "/demo/skills/artifact-writer"),
        ("Skill 触发条件检查", "https://github.com/example/atp-demo-skills"),
    ],
    "agent": [
        ("任务规划与分解", "Codex"), ("工具选择正确性", "租户A Agent"),
        ("代码修改与验证", "示例 Agent"), ("多步骤任务协作", "Kiro"),
        ("上下文理解", "Codex"), ("长任务中断恢复", "租户A Agent"),
        ("文件检索与定位", "示例 Agent"), ("测试失败定位", "Kiro"),
        ("工具调用参数检查", "Codex"), ("输出可解释性", "租户A Agent"),
        ("产物交付完整性", "示例 Agent"), ("重复任务稳定性", "Kiro"),
    ],
    "cli": [
        ("帮助信息展示", "tenantry-cli --help"),
        ("缺失参数提示", "demo-cli deploy --region"),
        ("批量查询输出", "demo-cli resources list --format json"),
        ("退出码契约", "demo-cli validate config.yaml"),
        ("版本信息返回", "python3 --version"),
        ("执行超时与取消", "demo-cli jobs watch demo-job"),
        ("JSON 输出结构", "demo-cli projects list --format json"),
        ("标准错误输出", "demo-cli inspect missing-resource"),
        ("权限异常反馈", "demo-cli projects create --name example"),
        ("分页参数处理", "demo-cli resources list --page 2 --page-size 10"),
        ("业务结果一致性", "demo-cli jobs describe demo-job"),
        ("命令别名兼容", "demo-cli project ls"),
    ],
}


def _log(at, message, level="info"):
    return {"time": iso_utc(at), "message": f"[演示] {message}", "level": level}


def _checks(kind, failed):
    definitions = {
        "skill": [("Skill 加载", "成功加载 SKILL.md", "成功加载 SKILL.md"),
                  ("输出结构", "包含名称、输入、步骤与预期结果", "缺少预期结果字段" if failed else "包含名称、输入、步骤与预期结果"),
                  ("产物检查", "报告包含 6 条用例", "报告包含 6 条用例")],
        "agent": [("任务分解", "输出 3 个可执行步骤", "输出 3 个可执行步骤"),
                  ("工具调用", "使用允许的工具并传入必填参数", "工具调用缺少 resource_id" if failed else "使用允许的工具并传入必填参数"),
                  ("结果交付", "包含变更说明与验证结论", "包含变更说明与验证结论")],
        "cli": [("退出码检查", "0", "0"),
                ("响应内容检查", "返回约定的输出与字段", "输出缺少 status 字段" if failed else "返回约定的输出与字段"),
                ("错误输出检查", "错误信息清晰且不含敏感数据", "错误信息清晰且不含敏感数据")],
    }
    return [{"name": f"[演示] {name}", "expected": expected, "actual": actual,
             "status": "failed" if expected != actual else "passed"}
            for name, expected, actual in definitions[kind]]


def _stage_data(kind, status, started):
    stages = initial_stages()
    for stage in stages:
        stage["goal"] = f"[演示] {stage['goal']}"
    summary = {}
    if status in ("pending", "queued"):
        stages[0]["logs"] = [_log(started, "演示任务等待执行；不会进入真实执行队列。")]
        return stages, summary
    stages[0].update(status="complete", meta="已完成", checks=[{
        "name": "[演示] 输入与环境检查", "expected": "配置完整", "actual": "配置完整", "status": "passed",
    }], logs=[_log(started, "输入参数校验完成。"), _log(started + timedelta(seconds=5), "模拟执行环境准备完成。")])
    stages[1].update(status="active", meta="已处理 2 / 6 项", logs=[
        _log(started + timedelta(seconds=8), "开始模拟执行 6 项检查。"),
        _log(started + timedelta(seconds=20), "第 1 项检查通过。"),
        _log(started + timedelta(seconds=38), "第 2 项检查通过。"),
    ])
    if status == "running":
        return stages, summary
    if status == "cancelled":
        stages[1].update(status="cancelled", meta="已取消")
        stages[1]["logs"].append(_log(started + timedelta(seconds=42), "用户取消了此演示任务。"))
        for stage in stages[2:]:
            stage.update(status="cancelled", meta="未执行")
        return stages, summary
    failed = status == "failed"
    checks = _checks(kind, failed)
    passed = sum(check["status"] == "passed" for check in checks)
    summary = {"total": len(checks), "passed": passed, "failed": len(checks) - passed,
               "errors": 0, "skipped": 0, "passRate": round(passed / len(checks) * 100, 2),
               "durationMs": 124000, "exitCode": 1 if failed else 0, "isDemo": True}
    stages[1].update(status="complete", meta="已完成")
    stages[1]["logs"].append(_log(started + timedelta(seconds=80), "模拟执行结束，开始汇总结果。"))
    stages[2].update(status="error" if failed else "complete", meta="1 项失败" if failed else "全部通过",
                     checks=checks, summary=f"{passed} 通过 · {len(checks) - passed} 失败 · 0 错误 · 0 跳过",
                     logs=[_log(started + timedelta(seconds=110), "发现输出契约不符合预期。" if failed else "全部模拟断言通过。", "error" if failed else "info")])
    stages[3].update(status="complete", meta="已完成", logs=[_log(started + timedelta(seconds=124), "演示报告与日志文件已生成。")])
    return stages, summary


def _record(user, kind, index, now):
    title, object_value = SCENARIOS[kind][index]
    status = STATUSES[index]
    created = now - timedelta(hours=index * 3 + KINDS.index(kind), minutes=5)
    started = created + timedelta(seconds=15)
    stages, summary = _stage_data(kind, status, started)
    agent_id, agent_name = AGENTS[index % len(AGENTS)]
    source = {}
    if kind == "skill":
        source = {"type": "git" if object_value.startswith("https://") else "local", "value": object_value}
        if source["type"] == "git":
            source.update(ref="demo-v1", subdir=f"skills/example-{index + 1:02d}")
    return Evaluation(
        name=f"[演示] {title}", evaluation_type=kind, object_value=object_value,
        suite_id=f"{DEMO_PREFIX}{kind}-{index + 1:02d}", is_demo=True,
        suite_snapshot={"id": f"{DEMO_PREFIX}{kind}-{index + 1:02d}", "engine": "demo", "isDemo": True,
                        "description": DEMO_NOTICE,
                        **({"agent": {"id": agent_id, "name": agent_name}} if kind in ("skill", "agent") else {})},
        source=source, agent_id=agent_id if kind in ("skill", "agent") else None,
        created_by_id=user.id, status=status, stages=stages, summary=summary,
        error_message="[演示] 1 项断言未通过，请查看结果评分节点中的预期与实际。" if status == "failed" else None,
        started_at=None if status in ("pending", "queued") else started,
        finished_at=started + timedelta(seconds=42 if status == "cancelled" else 124) if status in ("completed", "failed", "cancelled") else None,
        cancel_requested=status == "cancelled", worker_token=None, lease_expires_at=None,
        is_deleted=False, created_at=created, updated_at=created,
    )


def _write_artifacts(record, root):
    if record.status not in ("completed", "failed"):
        return
    root = Path(root).expanduser().resolve()
    directory = root / str(record.id)
    # IDs are new, so an existing path is unexpected. Never overwrite a prior run.
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    checks = record.stages[2]["checks"]
    payload = {"isDemo": True, "notice": DEMO_NOTICE, "name": record.name,
               "type": record.evaluation_type, "status": record.status,
               "checks": checks, "summary": record.summary}
    files = {
        "result.json": json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        "report.md": f"# {record.name}\n\n> {DEMO_NOTICE}\n\n"
                     f"- 测评对象：{record.object_value}\n- 执行状态：{record.status}\n"
                     f"- 模拟通过数：{record.summary['passed']} / {record.summary['total']}\n\n"
                     + "\n".join(f"- {item['name']}：{item['status']}；预期：{item['expected']}；实际：{item['actual']}" for item in checks) + "\n",
        "execution.log": DEMO_NOTICE + "\n" + "\n".join(
            f"{event['time']} {event['level'].upper()} {event['message']}"
            for stage in record.stages for event in stage["logs"]
        ) + "\n",
    }
    try:
        for name, content in files.items():
            (directory / name).write_text(content, encoding="utf-8")
    except Exception:
        shutil.rmtree(directory)
        raise
    stages = deepcopy(record.stages)
    stages[-1]["artifacts"] = [{"name": name, "path": name, "size": (directory / name).stat().st_size} for name in files]
    record.stages = stages
    return directory


def select_users(usernames=None, all_users=False):
    if bool(usernames) == bool(all_users):
        raise ValueError("请指定 --username 或 --all-users，且只能选择其中一种。")
    query = User.query.filter_by(is_active=1)
    if usernames:
        requested = set(usernames)
        users = query.filter(User.username.in_(requested)).order_by(User.id).all()
        missing = requested - {user.username for user in users}
        if missing:
            raise ValueError("以下用户不存在或未启用：" + "、".join(sorted(missing)))
        return users
    return query.order_by(User.id).all()


def seed_demo_evaluations(usernames=None, all_users=False, dry_run=False):
    """Add missing demo rows for selected existing users, preserving all old rows."""
    users = select_users(usernames, all_users)
    table_exists = inspect(db.engine).has_table(Evaluation.__tablename__)
    counts = {kind: {"created": 0, "existing": 0} for kind in KINDS}
    pending = []
    now = utcnow()
    for user in users:
        existing = set()
        if table_exists:
            existing = {suite_id for (suite_id,) in db.session.query(Evaluation.suite_id).filter(
                Evaluation.created_by_id == user.id, Evaluation.suite_id.startswith(DEMO_PREFIX, autoescape=True),
            ).all()}
        for kind in KINDS:
            for index in range(len(SCENARIOS[kind])):
                suite_id = f"{DEMO_PREFIX}{kind}-{index + 1:02d}"
                if suite_id in existing:
                    counts[kind]["existing"] += 1
                    continue
                counts[kind]["created"] += 1
                if not dry_run:
                    pending.append(_record(user, kind, index, now))
    if pending:
        results_root = current_app.config.get("EVALUATION_RESULTS_DIR")
        if not results_root:
            raise ValueError("未配置 EVALUATION_RESULTS_DIR，演示记录尚未写入。")
        db.session.add_all(pending)
        created_directories = []
        try:
            db.session.flush()
            for record in pending:
                directory = _write_artifacts(record, results_root)
                if directory is not None:
                    created_directories.append(directory)
            db.session.commit()
        except Exception:
            db.session.rollback()
            for directory in created_directories:
                shutil.rmtree(directory)
            raise
    return {"dryRun": dry_run, "users": len(users), "types": counts,
            "totalCreated": sum(item["created"] for item in counts.values())}


def main(argv=None):
    parser = argparse.ArgumentParser(description="为现有用户生成 Skill、Agent、CLI 演示数据（不会执行测评）。")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--username", action="append", help="指定已存在且启用的用户名，可重复传入")
    selection.add_argument("--all-users", action="store_true", help="为所有已启用用户生成数据")
    parser.add_argument("--dry-run", action="store_true", help="只显示新增数量，不迁移数据库、不生成记录或产物")
    parser.add_argument("--config", choices=sorted(config), default=os.getenv("FLASK_ENV") or "development")
    args = parser.parse_args(argv)
    app = Flask(__name__)
    app.config.from_object(config[args.config])
    db.init_app(app)
    with app.app_context():
        try:
            # Validate the user selection before making any schema change.
            select_users(args.username, args.all_users)
            if not args.dry_run:
                migrate_evaluation_schema()
            result = seed_demo_evaluations(args.username, args.all_users, args.dry_run)
        except ValueError as exc:
            parser.exit(2, f"错误：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
