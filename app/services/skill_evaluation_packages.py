"""Content-addressed Skill packages. Importing a package never executes it.

Only the service may choose ``storage_root`` or call ``freeze_package`` with a
local directory. HTTP clients use ZIP/text/Git imports, not arbitrary host paths.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import unicodedata
from urllib.parse import unquote, urlparse
import zipfile
import zlib

import yaml

MAX_FILES = 1000
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_PACKAGE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024


class PackageError(ValueError):
    """Invalid, unsafe, changed, or unavailable package input."""


def _format_size(size):
    if size < 1024 * 1024:
        return f"{size} 字节"
    return f"{size / (1024 * 1024):.1f} MiB（{size} 字节）"


def _path_key(path):
    return unicodedata.normalize("NFC", path.casefold())


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def safe_relative_path(value):
    if not isinstance(value, str) or not value or len(value) > 512:
        raise PackageError("包内路径必须是非空的相对路径，长度不能超过 512。")
    if "\\" in value or any(ord(c) < 32 for c in value) or ":" in value:
        raise PackageError("包内路径包含不允许的字符。")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in value.split("/")):
        raise PackageError("包内路径不能是绝对路径或包含上级目录。")
    if len(path.parts) > 20 or any(part.casefold() == ".git" for part in path.parts):
        raise PackageError("包内路径过深或包含 Git 元数据目录。")
    return path.as_posix()


def _frontmatter(root):
    source = root / "SKILL.md"
    if not source.is_file() or source.is_symlink():
        raise PackageError("Skill 包根目录必须包含普通文件 SKILL.md。")
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise PackageError("SKILL.md 必须是有效 UTF-8 文本。") from exc
    match = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not match:
        raise PackageError("SKILL.md 缺少 YAML frontmatter。")
    if len(match.group(1)) > 65536:
        raise PackageError("SKILL.md frontmatter 超过 64 KiB。")
    try:
        meta = yaml.safe_load(match.group(1))
    except (yaml.YAMLError, RecursionError) as exc:
        raise PackageError("SKILL.md frontmatter 不是有效 YAML。") from exc
    if not isinstance(meta, dict):
        raise PackageError("SKILL.md frontmatter 必须是对象。")
    name, description = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise PackageError("Skill name 只允许小写字母、数字及单个连接符，最多 64 字符。")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        raise PackageError("Skill description 必须是 1 至 1024 字符的文本。")
    # Check explicit Markdown links; prose/code path mentions are not inferred.
    warnings = []
    for target in re.findall(r"\]\(([^\n)]+)\)", text[match.end():]):
        target = target.strip().split(' "', 1)[0].strip("<>")
        parsed = urlparse(target)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        relative = unquote(parsed.path)
        if relative.startswith("./"):
            relative = relative[2:]
        safe_relative_path(relative)
        if not (root / relative).exists():
            raise PackageError(f"SKILL.md 引用文件不存在：{relative}")
    if len(text) > 30000:
        warnings.append("SKILL.md 超过 30000 字符，请审查上下文成本。")
    return {"name": name, "description": description.strip(), "warnings": warnings}


def inspect_package(source_dir):
    """Validate every entry and hash all bytes, excluding only root Git metadata."""
    root = Path(source_dir)
    if root.is_symlink() or not root.is_dir():
        raise PackageError("Skill 来源不是可读取的普通目录。")
    root = root.resolve()
    files, total, names = [], 0, set()
    for current, dirs, filenames in os.walk(root, followlinks=False):
        for name in list(dirs):
            entry = Path(current) / name
            if entry == root / ".git":
                dirs.remove(name)
                continue
            safe_relative_path(entry.relative_to(root).as_posix())
            if entry.is_symlink():
                raise PackageError("Skill 包不能包含符号链接。")
        for name in sorted(filenames):
            entry = Path(current) / name
            relative = safe_relative_path(entry.relative_to(root).as_posix())
            info = entry.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise PackageError(f"Skill 包不能包含链接或特殊文件：{relative}")
            if _path_key(relative) in names:
                raise PackageError("Skill 包含大小写冲突的路径。")
            names.add(_path_key(relative))
            if info.st_size > MAX_FILE_BYTES:
                raise PackageError(f"单个文件超过上限：{relative}，大小 {_format_size(info.st_size)}，"
                                   f"上限 {_format_size(MAX_FILE_BYTES)}。")
            total += info.st_size
            if len(files) >= MAX_FILES:
                raise PackageError(f"Skill 包文件数量超过上限：{MAX_FILES} 个。")
            if total > MAX_PACKAGE_BYTES:
                raise PackageError(f"Skill 包总大小超过上限：{_format_size(total)}，"
                                   f"上限 {_format_size(MAX_PACKAGE_BYTES)}。")
            data = entry.read_bytes()
            if len(data) != info.st_size:
                raise PackageError("导入过程中来源文件发生变化，请重试。")
            files.append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                          "size": len(data), "executable": bool(info.st_mode & 0o111)})
    meta = _frontmatter(root)
    files.sort(key=lambda x: x["path"])
    return {**meta, "digest": canonical_digest({"schemaVersion": 1, "files": files}),
            "files": files, "totalBytes": total}


def freeze_package(source_dir, storage_root, source=None):
    """Copy into a content-addressed directory and rehash to detect import races."""
    before = inspect_package(source_dir)
    storage = Path(storage_root).resolve()
    storage.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = storage / before["digest"]
    if target.exists():
        if inspect_package(target)["digest"] != before["digest"]:
            raise PackageError("既有冻结包已损坏，禁止覆盖。")
    else:
        staging = Path(tempfile.mkdtemp(prefix=".skill-import-", dir=storage))
        try:
            for item in before["files"]:
                old, new = Path(source_dir) / item["path"], staging / item["path"]
                new.parent.mkdir(parents=True, exist_ok=True)
                # Recheck before copying; the post-copy digest catches changed bytes.
                if old.is_symlink() or not stat.S_ISREG(old.lstat().st_mode):
                    raise PackageError("导入过程中来源路径发生变化。")
                new.write_bytes(old.read_bytes())
                new.chmod(0o555 if item["executable"] else 0o444)
            if inspect_package(staging)["digest"] != before["digest"]:
                raise PackageError("导入过程中来源文件发生变化，请重试。")
            # The Docker bind mount exposes this directory directly to UID 10001;
            # its private storage parent remains inaccessible to other host users.
            staging.chmod(0o755)
            try:
                staging.rename(target)
            except FileExistsError:
                if inspect_package(target)["digest"] != before["digest"]:
                    raise PackageError("并发导入时检测到包摘要冲突。")
        finally:
            if staging.exists():
                shutil.rmtree(staging)
    return {**before, "packagePath": str(target), "source": source or {"type": "local"}}


def verify_frozen_package(package):
    if not isinstance(package, dict):
        raise PackageError("冻结包引用格式错误。")
    path = package.get("packagePath") or package.get("path")
    expected = package.get("digest")
    if not isinstance(path, str) or not re.fullmatch(r"[0-9a-f]{64}", str(expected or "")):
        raise PackageError("冻结包缺少路径或 SHA-256 摘要。")
    current = inspect_package(path)
    if current["digest"] != expected:
        raise PackageError("冻结 Skill 内容与计划摘要不一致。")
    return {**current, "packagePath": str(Path(path).resolve()), "source": package.get("source", {})}


def freeze_text_package(files, storage_root, source=None):
    if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
        raise PackageError("文本包必须包含 1 至 1000 个文件。")
    with tempfile.TemporaryDirectory(prefix="atp-skill-text-") as temp:
        for path, content in files.items():
            relative = safe_relative_path(path)
            if not isinstance(content, str) or len(content.encode()) > MAX_FILE_BYTES:
                raise PackageError("文本文件内容无效或超过大小限制。")
            dest = Path(temp) / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        return freeze_package(temp, storage_root, source or {"type": "text"})


def _extract_zip(zip_source, target, budget):
    """Check both archive layers against one budget before writing any entries."""
    if isinstance(zip_source, bytes):
        if len(zip_source) > MAX_ARCHIVE_BYTES:
            raise PackageError(f"ZIP 超过 {_format_size(MAX_ARCHIVE_BYTES)}。")
        stream = io.BytesIO(zip_source)
    else:
        archive = Path(zip_source)
        if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE_BYTES:
            raise PackageError(f"ZIP 不存在或超过 {_format_size(MAX_ARCHIVE_BYTES)}。")
        stream = archive
    with zipfile.ZipFile(stream) as archive:
        entries, seen, paths = archive.infolist(), set(), {}
        budget["entries"] += len(entries)
        if budget["entries"] > MAX_FILES * 2:
            raise PackageError("ZIP 累计条目数量超过限制。")
        for item in entries:
            relative = safe_relative_path(item.filename.rstrip("/"))
            folded = _path_key(relative)
            if folded in seen:
                raise PackageError("ZIP 包含重复或大小写冲突路径。")
            seen.add(folded)
            parts = PurePosixPath(relative).parts
            for length in range(1, len(parts) + 1):
                path = "/".join(parts[:length])
                node = (path, length < len(parts) or item.is_dir())
                previous = paths.setdefault(_path_key(path), node)
                if previous != node:
                    raise PackageError(f"ZIP 包含文件或目录路径冲突：{path}。")
            mode = item.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if (kind not in (0, stat.S_IFREG, stat.S_IFDIR) or item.flag_bits & 1
                    or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                raise PackageError("ZIP 不允许符号链接、特殊文件、加密条目或不支持的压缩方式。")
            if item.is_dir():
                continue
            budget["files"] += 1
            budget["bytes"] += item.file_size
            if budget["files"] > MAX_FILES:
                raise PackageError(f"ZIP 累计文件数量超过上限：{MAX_FILES} 个。")
            if item.file_size > MAX_FILE_BYTES:
                raise PackageError(f"ZIP 解压后单个文件超过上限：{relative}，大小 {_format_size(item.file_size)}，"
                                   f"上限 {_format_size(MAX_FILE_BYTES)}。")
            if budget["bytes"] > MAX_PACKAGE_BYTES:
                raise PackageError(f"ZIP 解压后总大小超过上限（累计外层与内层）：{_format_size(budget['bytes'])}，"
                                   f"上限 {_format_size(MAX_PACKAGE_BYTES)}。")
            if item.file_size > max(item.compress_size, 1) * 200:
                raise PackageError("ZIP 条目压缩比异常。")
        for item in entries:
            destination = target / item.filename.rstrip("/")
            if item.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as handle:
                data = handle.read(MAX_FILE_BYTES + 1)
            if len(data) != item.file_size:
                raise PackageError("ZIP 条目内容与声明大小不一致。")
            destination.write_bytes(data)
            destination.chmod(0o755 if (item.external_attr >> 16) & 0o111 else 0o644)


def _unwrap_zip_directory(root):
    if not (root / "SKILL.md").is_file():
        children = list(root.iterdir())
        if len(children) == 1 and children[0].is_dir():
            return children[0]
    return root


def _merge_delivery_attachments(delivery, skill_root, nested_zip):
    """Keep sibling assets without overwriting any Skill file or directory."""
    paths = {_path_key(path.relative_to(skill_root).as_posix()):
             (path.relative_to(skill_root).as_posix(), path.is_dir())
             for path in skill_root.rglob("*")}
    attachments = sorted((path for path in delivery.rglob("*") if path != nested_zip),
                         key=lambda path: path.relative_to(delivery).parts)
    for path in attachments:
        relative = path.relative_to(delivery).as_posix()
        existing = paths.get(_path_key(relative))
        destination = skill_root / relative
        shared_directory = existing == (relative, True) and path.is_dir() and destination.is_dir()
        if (existing is not None or destination.exists()) and not shared_directory:
            raise PackageError(f"交付包附件与 Skill 内容路径冲突：{relative}。")
        paths[_path_key(relative)] = (relative, path.is_dir())
    for path in attachments:
        destination = skill_root / path.relative_to(delivery)
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            if destination.exists():
                raise PackageError(f"交付包附件与 Skill 内容路径冲突：{path.relative_to(delivery)}。")
            path.rename(destination)


def freeze_zip_package(zip_source, storage_root, source=None):
    try:
        with tempfile.TemporaryDirectory(prefix="atp-skill-zip-") as temp:
            outer = Path(temp) / "outer"
            outer.mkdir()
            budget = {"entries": 0, "files": 0, "bytes": 0}
            _extract_zip(zip_source, outer, budget)
            root = _unwrap_zip_directory(outer)
            if not (root / "SKILL.md").is_file():
                candidates = sorted(path for path in root.iterdir() if path.is_file() and path.suffix.lower() == ".zip")
                if len(candidates) > 1:
                    raise PackageError("交付包包含多个 ZIP，无法确定 Skill；请仅保留一个 Skill ZIP。")
                if candidates:
                    inner = Path(temp) / "inner"
                    inner.mkdir()
                    _extract_zip(candidates[0], inner, budget)
                    skill_root = _unwrap_zip_directory(inner)
                    if not (skill_root / "SKILL.md").is_file():
                        raise PackageError("内层 Skill ZIP 根目录必须包含 SKILL.md；交付包仅支持一层 ZIP 嵌套。")
                    _merge_delivery_attachments(root, skill_root, candidates[0])
                    root = skill_root
            return freeze_package(root, storage_root, source or {"type": "zip"})
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError, zlib.error) as exc:
        raise PackageError("ZIP 无法安全解包。") from exc


def freeze_git_package(url, ref, subdir, storage_root, allowed_hosts=(), credential_env=None):
    """Fetch an exact public/administrator-authorized HTTPS commit, with no hooks.

    ``allowed_hosts`` and ``credential_env`` must come from server configuration.
    This helper never inherits the operator's personal Git credentials or Home.
    """
    try:
        parsed = urlparse(str(url))
        valid_url = (parsed.scheme == "https" and parsed.hostname in set(allowed_hosts)
            and not (parsed.username or parsed.password or parsed.query or parsed.fragment)
            and parsed.port in (None, 443))
    except ValueError:
        valid_url = False
    if not valid_url:
        raise PackageError("Git 来源必须是管理员允许的 HTTPS 仓库，URL 不得包含凭证。")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", str(ref)):
        raise PackageError("Git 来源必须使用精确的 40 位 commit SHA。")
    relative = safe_relative_path(subdir) if subdir not in (None, "", ".") else ""
    binary = shutil.which("git")
    if not binary:
        raise PackageError("服务端未安装 Git。")
    env = {"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_LFS_SKIP_SMUDGE": "1"}
    env.update(credential_env or {})
    with tempfile.TemporaryDirectory(prefix="atp-skill-git-") as temp:
        args = [binary, "-c", "credential.helper=", "-c", "core.hooksPath=" + os.devnull,
                "-c", "protocol.file.allow=never", "-c", "protocol.ext.allow=never",
                "-c", "http.followRedirects=false", "-C", temp]
        try:
            for suffix in (["init", "--quiet"], ["fetch", "--quiet", "--depth", "1", "--", url, ref],
                           ["checkout", "--quiet", "--detach", "FETCH_HEAD"]):
                proc = subprocess.run(args + suffix, env=env, stdin=subprocess.DEVNULL,
                                      capture_output=True, timeout=90, check=False)
                if proc.returncode:
                    raise PackageError("Git 快照获取失败，请检查提交、连接器权限或网络。")
            actual = subprocess.run(args + ["rev-parse", "HEAD"], env=env, capture_output=True,
                                    timeout=10, check=True).stdout.decode().strip()
            if actual.lower() != ref.lower():
                raise PackageError("Git 实际提交与请求摘要不一致。")
            source_dir = Path(temp) / relative
            if not source_dir.resolve().is_relative_to(Path(temp).resolve()):
                raise PackageError("Git 子目录越出仓库边界。")
            return freeze_package(source_dir, storage_root,
                                  {"type": "git", "url": url, "commit": actual, "subdir": relative})
        except (OSError, subprocess.SubprocessError) as exc:
            raise PackageError("Git 快照获取失败或超时。") from exc
