"""Package imports validate bytes and boundaries without executing Skill code."""
import io
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import zipfile
import zlib

import pytest

from app.services import skill_evaluation_packages as packages


SKILL = "---\nname: report-skill\ndescription: Produce reports.\n---\nRead the inputs.\n"


def archive(entries):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as handle:
        for path, data in entries:
            handle.writestr(path, data)
    return result.getvalue()


def test_all_content_is_hashed_and_duplicate_import_reuses_version(tmp_path):
    first = packages.freeze_text_package({"SKILL.md": SKILL, "scripts/run.py": "print(1)"}, tmp_path)
    same = packages.freeze_zip_package(archive([("root/scripts/run.py", "print(1)"), ("root/SKILL.md", SKILL)]), tmp_path)
    changed = packages.freeze_text_package({"SKILL.md": SKILL, "scripts/run.py": "print(2)"}, tmp_path)
    assert first["digest"] == same["digest"] != changed["digest"]
    assert first["packagePath"] == same["packagePath"]
    assert stat.S_IMODE(Path(first["packagePath"]).stat().st_mode) == 0o755
    assert [f["path"] for f in first["files"]] == ["SKILL.md", "scripts/run.py"]
    assert packages.verify_frozen_package(first)["digest"] == first["digest"]


@pytest.mark.parametrize("outer_prefix,inner_prefix", [("", ""), ("", "skill/"), ("delivery/", ""), ("delivery/", "skill/")])
def test_skill_zip_and_cli_bundle_matches_normalized_package(tmp_path, outer_prefix, inner_prefix):
    skill_text = SKILL + "[CLI installation package](cli.tgz)\n"
    installer = b"CLI installation package bytes"
    skill_entries = [("SKILL.md", skill_text), ("scripts/run.py", "print(1)")]
    inner = archive([(inner_prefix + path, content) for path, content in skill_entries])
    combined = archive([(outer_prefix + "skill.zip", inner), (outer_prefix + "cli.tgz", installer)])
    package = packages.freeze_zip_package(combined, tmp_path / "store")
    normalized = packages.freeze_zip_package(archive([*skill_entries, ("cli.tgz", installer)]), tmp_path / "store")
    verified = packages.verify_frozen_package(package)
    assert verified["digest"] == normalized["digest"]
    assert package["packagePath"] == normalized["packagePath"]
    assert [item["path"] for item in verified["files"]] == ["SKILL.md", "cli.tgz", "scripts/run.py"]
    assert (Path(package["packagePath"]) / "cli.tgz").read_bytes() == installer


def test_bundle_cli_content_participates_in_digest(tmp_path):
    inner = archive([("SKILL.md", SKILL)])
    first = packages.freeze_zip_package(archive([("skill.zip", inner), ("cli.tgz", b"version one")]), tmp_path)
    changed = packages.freeze_zip_package(archive([("skill.zip", inner), ("cli.tgz", b"version two")]), tmp_path)
    assert first["digest"] != changed["digest"]
    assert packages.verify_frozen_package(changed)["digest"] == changed["digest"]


def test_root_skill_keeps_zip_attachments_without_auto_expanding_them(tmp_path):
    attachment = archive([("README.txt", "Dependency content")])
    package = packages.freeze_zip_package(archive([("SKILL.md", SKILL), ("dependency.zip", attachment)]), tmp_path)
    assert [item["path"] for item in package["files"]] == ["SKILL.md", "dependency.zip"]
    assert (Path(package["packagePath"]) / "dependency.zip").read_bytes() == attachment


@pytest.mark.parametrize("path", ["../escape", "/etc/passwd", "nested/../../escape"])
def test_bundle_rejects_unsafe_nested_zip_paths(tmp_path, path):
    inner = archive([("SKILL.md", SKILL), (path, "untrusted")])
    with pytest.raises(packages.PackageError):
        packages.freeze_zip_package(archive([("skill.zip", inner), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()
    assert not (tmp_path / "escape").exists()


def test_bundle_rejects_nested_zip_symlinks(tmp_path):
    link = zipfile.ZipInfo("linked")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    inner = archive([("SKILL.md", SKILL), (link, "/etc/passwd")])
    with pytest.raises(packages.PackageError, match="符号链接"):
        packages.freeze_zip_package(archive([("skill.zip", inner), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


@pytest.mark.parametrize("inner_path,outer_path", [
    ("cli.tgz", "cli.tgz"), ("CLI.tgz", "cli.tgz"),
    ("bin/tool.txt", "bin"), ("bin", "bin/tool.txt"),
    ("\u00e9.txt", "e\u0301.txt"),
])
def test_bundle_rejects_conflicting_attachments_without_overwrite(tmp_path, inner_path, outer_path):
    inner = archive([("SKILL.md", SKILL), (inner_path, b"inner original")])
    with pytest.raises(packages.PackageError, match="冲突"):
        packages.freeze_zip_package(archive([("skill.zip", inner), (outer_path, b"outer original")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_zip_rejects_unicode_equivalent_paths_without_overwrite(tmp_path):
    source = archive([("SKILL.md", SKILL), ("\u00e9.txt", b"NFC original"), ("e\u0301.txt", b"NFD original")])
    with pytest.raises(packages.PackageError, match="冲突"):
        packages.freeze_zip_package(source, tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_bundle_wraps_corrupt_nested_deflate_stream_as_package_error(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("SKILL.md", SKILL)
        offset = handle.getinfo("SKILL.md").header_offset
    corrupt = bytearray(inner.getvalue())
    name_length = int.from_bytes(corrupt[offset + 26:offset + 28], "little")
    extra_length = int.from_bytes(corrupt[offset + 28:offset + 30], "little")
    corrupt[offset + 30 + name_length + extra_length] = 0x06  # Invalid DEFLATE block type.
    with zipfile.ZipFile(io.BytesIO(corrupt)) as handle:
        with pytest.raises(zlib.error):
            handle.read("SKILL.md")
    with pytest.raises(packages.PackageError, match="ZIP"):
        packages.freeze_zip_package(archive([("skill.zip", bytes(corrupt)), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_bundle_rejects_ambiguous_multiple_skill_zips(tmp_path):
    inner = archive([("SKILL.md", SKILL)])
    with pytest.raises(packages.PackageError, match="多个"):
        packages.freeze_zip_package(archive([("one.zip", inner), ("two.zip", inner), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_bundle_does_not_recursively_expand_zip_inside_zip(tmp_path):
    skill = archive([("SKILL.md", SKILL)])
    inner = archive([("another.zip", skill)])
    with pytest.raises(packages.PackageError, match="嵌套"):
        packages.freeze_zip_package(archive([("skill.zip", inner), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_bundle_still_checks_nested_member_size_before_expanding_it(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILE_BYTES", 1000)
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("SKILL.md", SKILL)
        handle.writestr("payload.bin", b"x" * 1001)
    assert len(inner.getvalue()) < packages.MAX_FILE_BYTES
    with pytest.raises(packages.PackageError) as error:
        packages.freeze_zip_package(archive([("skill.zip", inner.getvalue()), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert all(text in str(error.value) for text in ("单个文件", "payload.bin", "上限"))
    assert not (tmp_path / "store").exists()


def test_bundle_still_rejects_excessive_nested_compression_ratio(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("SKILL.md", SKILL)
        handle.writestr("payload.bin", b"x" * 100000)
    with pytest.raises(packages.PackageError, match="压缩比"):
        packages.freeze_zip_package(archive([("skill.zip", inner.getvalue()), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


@pytest.mark.parametrize("excess_bytes", [0, 1])
def test_bundle_shares_expanded_byte_budget_across_both_archives(tmp_path, monkeypatch, excess_bytes):
    installer = b"installer"
    inner = archive([("SKILL.md", SKILL), ("reference.txt", b"x" * 100)])
    expanded_bytes = len(inner) + len(installer) + len(SKILL.encode()) + 100
    monkeypatch.setattr(packages, "MAX_PACKAGE_BYTES", expanded_bytes - excess_bytes)
    source = archive([("skill.zip", inner), ("cli.tgz", installer)])
    if excess_bytes:
        with pytest.raises(packages.PackageError, match="总大小|累计"):
            packages.freeze_zip_package(source, tmp_path / "store")
        assert not (tmp_path / "store").exists()
    else:
        package = packages.freeze_zip_package(source, tmp_path / "store")
        assert packages.verify_frozen_package(package)["totalBytes"] == len(installer) + len(SKILL.encode()) + 100


@pytest.mark.parametrize("extra_entries", [0, 1])
def test_bundle_shares_entry_budget_across_both_archives(tmp_path, monkeypatch, extra_entries):
    monkeypatch.setattr(packages, "MAX_FILES", 4)
    inner = archive([("SKILL.md", SKILL), ("reference.txt", b"reference"),
                     *[(f"empty-{number}/", b"") for number in range(4 + extra_entries)]])
    source = archive([("skill.zip", inner), ("cli.tgz", b"installer")])
    if extra_entries:
        with pytest.raises(packages.PackageError, match="条目|数量"):
            packages.freeze_zip_package(source, tmp_path / "store")
        assert not (tmp_path / "store").exists()
    else:
        package = packages.freeze_zip_package(source, tmp_path / "store")
        assert len(packages.verify_frozen_package(package)["files"]) == 3


def test_bundle_shares_file_budget_including_nested_zip_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILES", 3)
    inner = archive([("SKILL.md", SKILL), ("reference.txt", b"reference")])
    with pytest.raises(packages.PackageError, match="文件|数量"):
        packages.freeze_zip_package(archive([("skill.zip", inner), ("cli.tgz", b"installer")]), tmp_path / "store")
    assert not (tmp_path / "store").exists()


@pytest.mark.parametrize("path", ["../escape", "/etc/passwd", "a/../../escape", "a\\escape", "C:escape", ".git/config", "a//b"])
def test_unsafe_zip_paths_are_rejected_before_writing(tmp_path, path):
    with pytest.raises(packages.PackageError):
        packages.freeze_zip_package(archive([("SKILL.md", SKILL), (path, "x")]), tmp_path / "store")
    assert not (tmp_path / "escape").exists()


def test_zip_symlinks_and_duplicate_names_are_rejected(tmp_path):
    link = zipfile.ZipInfo("link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(packages.PackageError):
        packages.freeze_zip_package(archive([("SKILL.md", SKILL), (link, "/etc/passwd")]), tmp_path)
    with pytest.raises(packages.PackageError):
        packages.freeze_zip_package(archive([("SKILL.md", SKILL), ("a.txt", "a"), ("A.txt", "b")]), tmp_path)


def test_local_symlink_and_hardlink_are_rejected(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "SKILL.md").write_text(SKILL)
    (source / "linked").symlink_to(source / "SKILL.md")
    with pytest.raises(packages.PackageError):
        packages.freeze_package(source, tmp_path / "store")
    (source / "linked").unlink()
    os.link(source / "SKILL.md", source / "hardlink")
    with pytest.raises(packages.PackageError):
        packages.freeze_package(source, tmp_path / "store")


def test_invalid_frontmatter_and_missing_link_are_rejected(tmp_path):
    for text in ["# not a skill", SKILL.replace("report-skill", "Invalid Name"),
                 SKILL + "[missing](references/missing.md)"]:
        with pytest.raises(packages.PackageError):
            packages.freeze_text_package({"SKILL.md": text}, tmp_path)


def test_frozen_content_mutation_is_detected(tmp_path):
    package = packages.freeze_text_package({"SKILL.md": SKILL}, tmp_path)
    path = Path(package["packagePath"]) / "SKILL.md"
    path.chmod(0o644)
    path.write_text(SKILL + "changed")
    with pytest.raises(packages.PackageError, match="摘要"):
        packages.verify_frozen_package(package)


def test_zip_member_larger_than_16_mib_can_be_frozen_and_verified(tmp_path):
    member_size = 16 * 1024 * 1024 + 1
    source = tmp_path / "skill.zip"
    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_STORED) as handle:
        handle.writestr("SKILL.md", SKILL)
        handle.writestr("assets/dependency.tgz", b"x" * member_size)
    package = packages.freeze_zip_package(source, tmp_path / "store")
    verified = packages.verify_frozen_package(package)
    assert verified["digest"] == package["digest"]
    assert verified["totalBytes"] == len(SKILL.encode()) + member_size
    assert next(item for item in verified["files"] if item["path"] == "assets/dependency.tgz")["size"] == member_size


def test_zip_limits_allow_exact_member_and_total_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILE_BYTES", 100)
    monkeypatch.setattr(packages, "MAX_PACKAGE_BYTES", len(SKILL.encode()) + 100)
    package = packages.freeze_zip_package(archive([("SKILL.md", SKILL), ("payload.bin", b"x" * 100)]), tmp_path)
    verified = packages.verify_frozen_package(package)
    assert verified["totalBytes"] == packages.MAX_PACKAGE_BYTES
    assert next(item for item in verified["files"] if item["path"] == "payload.bin")["size"] == packages.MAX_FILE_BYTES


def test_zip_limits_are_enforced_before_decompression(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILE_BYTES", 100)
    source = archive([("payload.bin", b"x" * 101), ("SKILL.md", SKILL)])
    monkeypatch.setattr(packages.zipfile.ZipFile, "open", lambda *args, **kwargs: pytest.fail("Oversized entry must be rejected before decompression"))
    with pytest.raises(packages.PackageError) as error:
        packages.freeze_zip_package(source, tmp_path)
    assert all(text in str(error.value) for text in ("ZIP 解压后单个文件", "payload.bin", "上限"))


def test_zip_total_size_limit_reports_a_distinct_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILE_BYTES", 100)
    monkeypatch.setattr(packages, "MAX_PACKAGE_BYTES", len(SKILL.encode()) + 100)
    with pytest.raises(packages.PackageError) as error:
        packages.freeze_zip_package(archive([("SKILL.md", SKILL), ("payload.bin", b"x" * 100), ("extra.bin", b"x")]), tmp_path)
    assert all(text in str(error.value) for text in ("ZIP 解压后总大小", "上限"))
    assert "单个文件" not in str(error.value)


def test_directory_member_limit_reports_the_file_and_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILE_BYTES", 100)
    (tmp_path / "SKILL.md").write_text(SKILL)
    (tmp_path / "payload.bin").write_bytes(b"x" * 101)
    with pytest.raises(packages.PackageError) as error:
        packages.inspect_package(tmp_path)
    assert all(text in str(error.value) for text in ("单个文件", "payload.bin", "上限"))


@pytest.mark.parametrize("url,ref", [
    ("file:///tmp/repo", "a" * 40), ("https://user:password@github.com/o/r", "a" * 40),
    ("https://127.0.0.1/repo", "a" * 40), ("https://github.com/o/r", "main"),
    ("https://github.com:bad/o/r", "a" * 40),
])
def test_git_import_does_not_accept_floating_or_unapproved_sources(tmp_path, url, ref):
    with pytest.raises(packages.PackageError):
        packages.freeze_git_package(url, ref, "", tmp_path, allowed_hosts=["github.com"])


@pytest.mark.parametrize("subdir", [".", "skills/report"])
def test_git_import_freezes_root_or_selected_subdirectory(tmp_path, monkeypatch, subdir):
    calls = []
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        root = Path(argv[argv.index("-C") + 1])
        if "checkout" in argv:
            skill_dir = root if subdir == "." else root / subdir
            skill_dir.mkdir(parents=True, exist_ok=True)
            (skill_dir / "SKILL.md").write_text(SKILL)
            (root / ".git").mkdir(exist_ok=True)
        return SimpleNamespace(returncode=0, stdout=("a" * 40).encode())
    monkeypatch.setattr(packages.shutil, "which", lambda _: "/usr/bin/git")
    monkeypatch.setattr(packages.subprocess, "run", run)
    frozen = packages.freeze_git_package("https://github.com/example/skills", "a" * 40,
                                         subdir, tmp_path / "store", allowed_hosts=["github.com"])
    assert frozen["name"] == "report-skill" and [f["path"] for f in frozen["files"]] == ["SKILL.md"]
    assert all("http.followRedirects=false" in argv for argv, _ in calls)
    assert all("HOME" not in kwargs["env"] for _, kwargs in calls)


def test_git_subdirectory_cannot_follow_parent_symlink_outside_checkout(tmp_path, monkeypatch):
    external = tmp_path / "external"
    (external / "skill").mkdir(parents=True)
    (external / "skill/SKILL.md").write_text(SKILL)
    def run(argv, **kwargs):
        if "checkout" in argv:
            root = Path(argv[argv.index("-C") + 1])
            (root / "linked").symlink_to(external, target_is_directory=True)
        return SimpleNamespace(returncode=0, stdout=("a" * 40).encode())
    monkeypatch.setattr(packages.shutil, "which", lambda _: "/usr/bin/git")
    monkeypatch.setattr(packages.subprocess, "run", run)
    with pytest.raises(packages.PackageError, match="仓库边界"):
        packages.freeze_git_package("https://github.com/example/skills", "a" * 40,
            "linked/skill", tmp_path / "store", allowed_hosts=["github.com"])
