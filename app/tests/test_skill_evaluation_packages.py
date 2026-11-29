"""Package imports validate bytes and boundaries without executing Skill code."""
import io
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import zipfile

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


def test_zip_limits_are_enforced_before_decompression(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "MAX_FILE_BYTES", 100)
    with pytest.raises(packages.PackageError):
        packages.freeze_zip_package(archive([("SKILL.md", SKILL), ("big", "x" * 101)]), tmp_path)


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
