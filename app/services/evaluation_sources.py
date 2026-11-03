"""Resolve selected Skills and Agent configurations into private run directories."""
from copy import deepcopy
import json
import os
from pathlib import Path, PurePosixPath
import shutil
from urllib.parse import urlsplit

import yaml

from app.services.evaluation_runner import EvaluationError, ROOT, run_process


def load_agents(config):
    path = Path(config.get("EVALUATION_AGENTS_FILE") or ROOT / "app/config/evaluation_agents.json")
    try:
        agents = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvaluationError("无法读取执行 Agent 配置。") from exc
    if not isinstance(agents, list):
        raise EvaluationError("执行 Agent 配置必须是数组。")
    result, ids = [], set()
    for item in agents:
        if not isinstance(item, dict) or not item.get("id") or item["id"] in ids:
            raise EvaluationError("执行 Agent ID 必须唯一且非空。")
        ids.add(item["id"])
        agent, reasons = deepcopy(item), []
        if not isinstance(agent.get("engine"), dict) or not agent["engine"].get("name"):
            reasons.append("尚未配置执行适配器")
        required = agent.get("requiredCommands", [])
        if not isinstance(required, list) or any(not isinstance(command, str) for command in required):
            raise EvaluationError("requiredCommands 必须是命令名称数组。")
        if any(not shutil.which(command) for command in required):
            reasons.append("服务端缺少执行所需的命令")
        if agent.get("enabled") is False:
            reasons = [agent.get("unavailableReason") or "该执行环境尚未启用"]
        agent.update(available=not reasons, unavailableReason="；".join(reasons))
        result.append(agent)
    return result


def validate_source(config, source):
    if not isinstance(source, dict) or source.get("type") not in {"local", "git"}:
        raise EvaluationError("请选择本地路径或远程 Git 仓库作为 Skill 来源。")
    source = {key: str(source.get(key) or "").strip() for key in ("type", "value", "ref", "subdir")}
    if not source["value"] or any("\x00" in value or "\n" in value for value in source.values()):
        raise EvaluationError("Skill 来源为空或包含非法字符。")
    subdir = PurePosixPath(source["subdir"] or ".")
    if subdir.is_absolute() or ".." in subdir.parts or "\\" in source["subdir"]:
        raise EvaluationError("Skill 子目录必须位于仓库内部。")
    if source["ref"].startswith("-") or len(source["ref"]) > 200:
        raise EvaluationError("仓库分支或标签格式无效。")
    if source["type"] == "git":
        url = urlsplit(source["value"])
        hosts = config.get("EVALUATION_GIT_HOSTS", ["github.com", "gitlab.com", "gitee.com"])
        if isinstance(hosts, str):
            hosts = [host.strip() for host in hosts.split(",") if host.strip()]
        if (url.scheme != "https" or url.hostname not in hosts or url.username or url.password
                or url.query or url.fragment or url.netloc != url.hostname or len(url.path.strip("/").split("/")) < 2):
            raise EvaluationError("请填写允许的 HTTPS Git 仓库地址；不支持凭证、查询参数或非标准端口。")
        if any(part in {"tree", "blob", ".."} for part in url.path.split("/")):
            raise EvaluationError("请填写仓库根地址，分支和 Skill 子目录使用独立字段。")
    else:
        path = Path(source["value"]).expanduser().resolve()
        roots = config.get("EVALUATION_LOCAL_SKILL_ROOTS", [str(ROOT)])
        if isinstance(roots, str):
            roots = roots.split(os.pathsep)
        if not any(path.is_relative_to(Path(root).expanduser().resolve()) for root in roots if root):
            raise EvaluationError("该本地路径不在服务端允许的 Skill 目录内。")
        if not path.exists() or (path.is_file() and path.suffix.lower() != ".md"):
            raise EvaluationError("本地 Skill 需为 Markdown 文件或包含 SKILL.md 的目录。")
        if path.is_dir() and not (path / "SKILL.md").is_file():
            raise EvaluationError("本地 Skill 目录中未找到 SKILL.md。")
        source["value"] = str(path)
    return source


def prepare_skill_suite(config, suite, source, agent_id):
    source = validate_source(config, source)
    agent = next((agent for agent in load_agents(config) if agent["id"] == agent_id), None)
    if not agent or not agent["available"]:
        raise EvaluationError((agent or {}).get("unavailableReason") or "执行 Agent 不存在。")
    result = deepcopy(suite)
    result.update(source=source, agent=agent, objectValue=source["value"])
    result["sourcePolicy"] = {key: config[key] for key in ("EVALUATION_LOCAL_SKILL_ROOTS", "EVALUATION_GIT_HOSTS") if key in config}
    result["envKeys"] = sorted(set(result.get("envKeys", []) + agent.get("envKeys", [])))
    return result


def _copy_skill(source, target, pulse=lambda: None):
    total, count = 0, 0
    ignored = {".git", ".venv", "venv", "node_modules", "__pycache__", ".env", "evals"}
    package_root = source.parent if source.is_file() else source
    if target.resolve().is_relative_to(package_root.resolve()):
        raise EvaluationError("Skill 来源不能包含测评结果目录，请选择独立的 Skill 子目录。")
    target.mkdir()
    if source.is_file() and source.name != "SKILL.md":
        if source.stat().st_size > 1024 * 1024:
            raise EvaluationError("Skill Markdown 文件不能超过 1 MB。")
        shutil.copyfile(source, target / "SKILL.md")
        return
    source = source.parent if source.is_file() else source
    for base, directories, files in os.walk(source, followlinks=False):
        directories[:] = [name for name in directories if name not in ignored and not (Path(base) / name).is_symlink()]
        for name in files:
            pulse()
            path = Path(base) / name
            if name in ignored or name.startswith(".env."):
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(source.resolve()):
                raise EvaluationError("Skill 包含符号链接，无法复制到执行目录。")
            count += 1
            total += path.stat().st_size
            if count > 1000 or total > 20 * 1024 * 1024:
                raise EvaluationError("Skill 文件超过 1000 个或总大小超过 20 MB。")
            destination = target / path.relative_to(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)


def materialize_skill(suite, output_dir, pulse):
    """Generate an eval alongside a copied Skill so relative fixtures remain valid."""
    source = validate_source(suite.get("sourcePolicy", {}), suite["source"])
    private = output_dir / "workspace"
    private.mkdir(mode=0o700)
    if source["type"] == "git":
        repo = private / "repository"
        argv = ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never", "-c", "http.followRedirects=false", "clone", "--depth", "1", "--no-recurse-submodules"]
        if source["ref"]:
            argv += ["--branch", source["ref"]]
        argv += ["--", source["value"], str(repo)]
        clone_logs = private / "clone"
        clone_logs.mkdir()
        code, _ = run_process(argv, str(private), clone_logs, min(suite.get("timeoutSeconds", 600), 120), [], pulse)
        if code:
            raise EvaluationError("拉取 Skill 仓库失败，请检查地址、分支和访问权限。")
        selected = (repo / source["subdir"]).resolve()
        if not selected.is_relative_to(repo.resolve()) or not (selected / "SKILL.md").is_file():
            raise EvaluationError("所选仓库目录中未找到 SKILL.md，请填写 Skill 子目录。")
    else:
        selected = Path(source["value"])
    pulse()
    skill_dir = private / "skill"
    _copy_skill(selected, skill_dir, pulse)
    template = Path(suite["evalPath"])
    try:
        spec = yaml.safe_load(template.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise EvaluationError("无法读取测评用例模板。") from exc
    if not isinstance(spec, dict):
        raise EvaluationError("测评用例模板必须是 YAML 对象。")
    eval_dir = skill_dir / "evals"
    def copy_template(src, dst):
        pulse()
        return shutil.copy2(src, dst)
    shutil.copytree(template.parent, eval_dir, symlinks=False, copy_function=copy_template)
    spec["skills"] = [{"source": "local_path", "path": "."}]
    spec["engine"] = deepcopy(suite["agent"]["engine"])
    if suite["agent"].get("environment"):
        spec["environment"] = deepcopy(suite["agent"]["environment"])
    if suite["agent"].get("singleTurnOnly"):
        # skill-up v0.14.0's Codex resume flags differ from its single-turn sandbox.
        # Only single-prompt cases are permitted with the local Codex adapter.
        if spec.get("user_simulator"):
            raise EvaluationError("本机 Codex 适配器不支持用户模拟器；请配置隔离执行环境。")
        spec.setdefault("cases", {}).setdefault("defaults", {})["max_turns"] = 1
        case_files = spec.get("cases", {}).get("files", [])
        selected_cases = set()
        for pattern in case_files:
            if not isinstance(pattern, str) or Path(pattern).is_absolute() or ".." in PurePosixPath(pattern).parts:
                raise EvaluationError("测评用例必须位于套件的 evals 目录内。")
            for case in skill_dir.glob(pattern):
                if not case.resolve().is_relative_to(eval_dir.resolve()) or case.suffix not in {".yaml", ".yml"}:
                    raise EvaluationError("测评用例必须是 evals 目录内的 YAML 文件。")
                selected_cases.add(case)
        if not selected_cases:
            raise EvaluationError("套件未包含可执行的单轮用例。")
        for case in sorted(selected_cases):
            case_data = yaml.safe_load(case.read_text(encoding="utf-8"))
            if isinstance(case_data, dict):
                if case_data.get("turns") or (case_data.get("input") or {}).get("turns") or case_data.get("user_simulator"):
                    raise EvaluationError("本机 Codex 适配器只支持单轮用例；多轮请配置隔离执行环境。")
                case_data.setdefault("constraints", {})["max_turns"] = 1
                case.write_text(yaml.safe_dump(case_data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    generated = eval_dir / "eval.yaml"
    generated.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")
    prepared = deepcopy(suite)
    prepared["evalPath"] = str(generated)
    prepared["workingDir"] = str(skill_dir)
    return prepared
