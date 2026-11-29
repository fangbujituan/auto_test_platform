"""Integrity and path checks for archived, project-authorized run evidence."""
import hashlib
import json
from pathlib import Path
import re


def evidence_reference(value):
    """A file reference optionally points at an exact JSONL event line."""
    if not isinstance(value, str) or not value:
        raise ValueError("证据引用必须是文件路径或事件行")
    path, separator, fragment = value.partition("#")
    if separator and not re.fullmatch(r"L[1-9][0-9]{0,7}", fragment):
        raise ValueError("证据事件引用无效")
    return path, int(fragment[1:]) if separator else None


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def result_root(config):
    return Path(config.get("SKILL_EVALUATION_RESULTS_DIR") or
                Path(__file__).resolve().parents[2] / "skill-evaluation-results").resolve()


def safe_evidence_path(root, relative):
    if not isinstance(relative, str) or not relative or "\x00" in relative or "\\" in relative:
        raise ValueError("证据路径无效")
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("证据路径越界")
    root = Path(root).resolve()
    target = root / path
    if any((root / Path(*path.parts[:i])).is_symlink() for i in range(1, len(path.parts) + 1)):
        raise ValueError("证据路径不能包含符号链接")
    if not target.resolve().is_relative_to(root) or not target.is_file():
        raise ValueError("证据文件不存在")
    return target


def file_manifest(path, root):
    path, root = Path(path), Path(root).resolve()
    relative = path.relative_to(root).as_posix()
    path = safe_evidence_path(root, relative)
    if path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("单个证据文件不能超过 50 MB")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return {"path": relative, "sha256": digest.hexdigest(), "size": path.stat().st_size}


def verify_run_evidence(config, run, units=None):
    from app.models.skill_evaluation import SkillEvaluationPlan, SkillExecutionUnit
    from app.models.base import db

    issues = []
    plan = db.session.get(SkillEvaluationPlan, run.plan_id)
    if plan is None or canonical_digest(plan.snapshot) != run.snapshot_digest or plan.snapshot_digest != run.snapshot_digest:
        issues.append({"code": "SNAPSHOT_MISMATCH", "message": "运行快照完整性校验失败"})
    root = result_root(config) / str(run.id)
    if root.is_symlink():
        return {"complete": False, "issues": [{"code": "EVIDENCE_INTEGRITY_FAILED", "message": "运行目录不能为符号链接"}]}
    report = run.report or {}
    manifest = report.get("evidenceManifest")
    if not isinstance(manifest, list) or not 1 <= len(manifest) <= 10000:
        return {"complete": False, "issues": issues + [{"code": "EVIDENCE_MISSING", "message": "缺少完整的证据归档清单"}]}
    seen, archived = set(), {}
    for item in manifest:
        try:
            if not isinstance(item, dict) or item.get("path") in seen:
                raise ValueError("证据清单无效或包含重复路径")
            relative = item.get("path")
            seen.add(relative)
            actual = file_manifest(safe_evidence_path(root, relative), root)
            if actual != {key: item.get(key) for key in ("path", "sha256", "size")}:
                raise ValueError("证据摘要或大小不匹配")
            archived[relative] = actual
        except (OSError, TypeError, ValueError) as exc:
            issues.append({"code": "EVIDENCE_INTEGRITY_FAILED", "message": str(exc)})
    if "report.json" not in seen:
        issues.append({"code": "REPORT_MISSING", "message": "缺少归档报告"})
    if units is None:
        units = SkillExecutionUnit.query.filter_by(run_id=run.id).all()
    result_digests = report.get("resultDigests", {})
    if not isinstance(result_digests, dict):
        result_digests = {}
    if "report.json" in archived:
        try:
            saved = json.loads(safe_evidence_path(root, "report.json").read_text(encoding="utf-8"))
            if (not isinstance(saved, dict) or saved.get("snapshotDigest") != run.snapshot_digest
                    or saved.get("resultDigests") != result_digests):
                raise ValueError("归档报告与当前结果摘要不一致")
        except (OSError, ValueError, TypeError) as exc:
            issues.append({"code": "ARCHIVED_REPORT_MISMATCH", "message": str(exc)})
    line_counts = {}
    for unit in units:
        data = unit if isinstance(unit, dict) else unit.to_dict()
        unit_id, result = data["id"], data.get("result") or {}
        if data.get("status") == "pending" or not result:
            issues.append({"code": "UNIT_EVIDENCE_MISSING", "message": f"执行单元 {unit_id} 未完成"})
            continue
        if result_digests.get(str(unit_id)) != canonical_digest(result):
            issues.append({"code": "RESULT_TAMPERED", "message": f"执行单元 {unit_id} 的结果未通过完整性检查"})
        evidence_items = result.get("evidence", [])
        if not isinstance(evidence_items, list) or not evidence_items:
            issues.append({"code": "UNIT_EVIDENCE_MISSING", "message": f"执行单元 {unit_id} 没有归档证据"})
            continue
        unit_paths = set()
        for evidence in evidence_items:
            if not isinstance(evidence, dict) or archived.get(evidence.get("path")) != evidence:
                issues.append({"code": "UNARCHIVED_EVIDENCE", "message": f"执行单元 {unit_id} 引用了未归档证据"})
            else:
                unit_paths.add(evidence["path"])
        references = [ref for assertion in result.get("assertions", [])
                      for ref in assertion.get("evidence", [])]
        references.extend((result.get("activation") or {}).get("evidence", []))
        for reference in references:
            try:
                relative, line = evidence_reference(reference)
                if relative not in unit_paths:
                    raise ValueError("断言引用未归档或其他执行单元的证据")
                if line is not None:
                    if relative not in line_counts:
                        with safe_evidence_path(root, relative).open("rb") as stream:
                            line_counts[relative] = sum(1 for _ in stream)
                    if line > line_counts[relative]:
                        raise ValueError("断言引用了不存在的事件行")
            except (OSError, ValueError, TypeError) as exc:
                issues.append({"code": "INVALID_EVIDENCE_REFERENCE", "message": str(exc)})
    return {"complete": not issues, "issues": issues}
