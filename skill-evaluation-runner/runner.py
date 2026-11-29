#!/usr/bin/env python3
"""Trusted image entry point; one real Codex session, streamed native evidence.

The worker chooses the pinned image. Input contains no grading material. This
module has no simulated-success path and does not make model calls by itself.
"""
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import time

PROTOCOL = "atp.skill-execution.v1"
MAX_OUTPUT = 16 * 1024 * 1024
TOOL_TYPES = {"command_execution", "mcp_tool_call", "file_change", "web_search", "todo_list"}


def run_transport(request, workspace=Path("/workspace"), output=None):
    output = output or sys.stdout
    sequence = 0

    def emit(kind, **values):
        nonlocal sequence
        sequence += 1
        output.write(json.dumps({"protocol": PROTOCOL, "sequence": sequence,
                                "type": kind, **values}, ensure_ascii=False) + "\n")
        output.flush()

    try:
        version_run = subprocess.run(["codex", "--version"], capture_output=True, timeout=10, check=True)
        version = version_run.stdout.decode().strip().split()[-1]
    except (OSError, subprocess.SubprocessError, IndexError):
        emit("runner.started", agentVersion="unavailable")
        emit("runner.completed", exitCode=127, errorCode="AGENT_UNAVAILABLE")
        return 1
    emit("runner.started", agentVersion=version, engine="codex-jsonl-v1")
    if version != request["agentVersion"]:
        emit("runner.completed", exitCode=1, errorCode="AGENT_VERSION_MISMATCH")
        return 1
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    home = Path(os.environ["HOME"])
    home.mkdir(parents=True, exist_ok=True)
    Path(os.environ["CODEX_HOME"]).mkdir(parents=True, exist_ok=True)
    files_root = Path("/atp/input/files")
    if files_root.is_dir():
        shutil.copytree(files_root, workspace, dirs_exist_ok=True)
    skills_root = workspace / ".agents" / "skills"
    skills_root.mkdir(parents=True, exist_ok=True)
    target_skills = []
    for skill in request.get("skills", []):
        (skills_root / skill["name"]).symlink_to(skill["path"], target_is_directory=True)
        if skill.get("role") == "target":
            target_skills.append(str(skills_root / skill["name"] / "SKILL.md"))
    prompt = request["prompt"]
    if target_skills:
        prompt = ("Use the explicitly selected Skill for this task. Read its complete instructions at "
                  + ", ".join(target_skills) + " before performing the request.\n\nUser request:\n" + prompt)
    model = request["model"]
    argv = ["codex", "exec", "--json", "--skip-git-repo-check",
            "--dangerously-bypass-approvals-and-sandbox", "--model", model["name"],
            "-c", 'model_provider="atp"', "-c", 'model_providers.atp.name="ATP model gateway"',
            "-c", "model_providers.atp.base_url=" + json.dumps(model["baseUrl"]),
            "-c", 'model_providers.atp.env_key="ATP_MODEL_API_KEY"',
            "-c", 'model_providers.atp.wire_api="responses"',
            "-c", "model_providers.atp.requires_openai_auth=false", "-"]
    started = time.monotonic()
    process = None
    error_code = None
    total_bytes = 0
    seen_tools, turns = set(), 0
    budget = request.get("executionBudget", {})
    max_tools, max_turns, max_tokens = budget.get("maxToolCalls"), budget.get("maxTurns"), budget.get("maxTokens")
    selector = selectors.DefaultSelector()
    buffers = {"stdout": b"", "stderr": b""}
    try:
        process = subprocess.Popen(argv, cwd=workspace, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        process.stdin.write(prompt.encode())
        process.stdin.close()
        for stream, label in ((process.stdout, "stdout"), (process.stderr, "stderr")):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, label)
        while selector.get_map():
            if time.monotonic() - started > request["timeoutSeconds"]:
                error_code = "TASK_TIMEOUT"
                break
            for key, _ in selector.select(timeout=0.1):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                total_bytes += len(chunk)
                if total_bytes > MAX_OUTPUT:
                    error_code = "OUTPUT_LIMIT"
                    break
                label = key.data
                buffers[label] += chunk
                while b"\n" in buffers[label]:
                    line, buffers[label] = buffers[label].split(b"\n", 1)
                    if label == "stderr":
                        emit("agent.stderr", text=line.decode("utf-8", "replace"))
                        continue
                    try:
                        event = json.loads(line)
                        if not isinstance(event, dict):
                            raise ValueError()
                    except ValueError:
                        error_code = "INVALID_NATIVE_EVENT"
                        emit("runner.diagnostic", message="Agent stdout contains invalid JSONL")
                        break
                    emit("agent.native", event=event)
                    if event.get("type") == "turn.started":
                        # Native turns are observed user turns, not inferred model requests.
                        turns += 1
                    item = event.get("item", {})
                    if not isinstance(item, dict):
                        error_code = "INVALID_NATIVE_EVENT"
                        break
                    if event.get("type") in {"item.started", "item.completed"} and item.get("type") in TOOL_TYPES:
                        seen_tools.add(item.get("id") or "event-" + str(sequence))
                    if isinstance(max_tools, int) and len(seen_tools) > max_tools:
                        error_code = "TOOL_LIMIT"
                    if isinstance(max_turns, int) and turns > max_turns:
                        error_code = "TURN_LIMIT"
                    if event.get("type") == "turn.completed" and isinstance(max_tokens, int):
                        usage = event.get("usage", {})
                        if not isinstance(usage, dict) or any(
                                key in usage and (type(usage[key]) is not int or usage[key] < 0)
                                for key in ("input_tokens", "output_tokens")):
                            error_code = "INVALID_NATIVE_EVENT"
                            break
                        if usage.get("input_tokens", 0) + usage.get("output_tokens", 0) > max_tokens:
                            error_code = "TOKEN_LIMIT"
                    if error_code:
                        break
                if error_code:
                    break
            if error_code:
                break
        if not error_code and buffers["stdout"].strip():
            error_code = "INCOMPLETE_NATIVE_EVENT"
        if buffers["stderr"].strip():
            emit("agent.stderr", text=buffers["stderr"].decode("utf-8", "replace"))
        if error_code and process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
        exit_code = process.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        error_code, exit_code = "AGENT_EXECUTION_ERROR", 1
    finally:
        selector.close()
        if process is not None and process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
    emit("runner.completed", exitCode=exit_code if not error_code else 1,
         errorCode=error_code, observedToolCalls=len(seen_tools), observedUserTurns=turns)
    return 0 if exit_code == 0 and not error_code else 1


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as stream:
        request = json.load(stream)
    sys.exit(run_transport(request))
