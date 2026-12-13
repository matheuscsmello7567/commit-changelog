from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from commit_changelog import __version__
from commit_changelog.cli import main
from tests.conftest import GitRepo


@pytest.fixture
def project(repo: GitRepo) -> GitRepo:
    repo.commit("chore: init")
    repo.commit("feat(cli): add notes command")
    repo.tag("v0.1.0")
    repo.commit("fix: handle empty repo")
    repo.commit("docs: readme")
    repo.commit("update stuff")  # not a Conventional Commit
    return repo


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_next(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(capsys, "next", "--repo", str(project.path)) == (0, "0.1.1\n", "")


def test_next_json_and_prerelease(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "next", "--repo", str(project.path), "--pre", "rc", "--json")
    assert code == 0
    assert json.loads(out) == {"bump": "patch", "current": "0.1.0", "next": "0.1.1-rc.1"}


def test_next_without_tags(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.commit("feat: first")
    code, out, _ = run(capsys, "next", "--repo", str(repo.path), "--json")
    assert code == 0
    assert json.loads(out) == {"bump": "minor", "current": None, "next": "0.1.0"}


def test_next_invalid_prerelease(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, "next", "--repo", str(project.path), "--pre", "rc.1")
    assert (code, out) == (2, "")
    assert "invalid pre-release label" in err


def test_notes_unreleased_in_portuguese(
    project: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "notes", "--repo", str(project.path), "--lang", "pt")
    assert code == 0
    assert out.startswith("### Correções\n\n- handle empty repo (`")
    assert "1 commit(s) skipped" in err


def test_notes_for_tag(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "notes", "--repo", str(project.path), "--tag", "v0.1.0")
    assert code == 0
    assert out.startswith("### Features\n\n- **cli:** add notes command (`")


def test_notes_unknown_tag(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "notes", "--repo", str(project.path), "--tag", "v7.0.0")
    assert code == 2
    assert "v7.0.0" in err


def test_changelog_to_stdout(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "changelog", "--repo", str(project.path))
    assert code == 0
    assert "## Unreleased" in out
    assert "## 0.1.0 - 2026-01-01" in out


def test_changelog_write_then_check(
    project: GitRepo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project.path)
    assert run(capsys, "changelog", "--output", "CHANGELOG.md")[0] == 0
    written = (project.path / "CHANGELOG.md").read_bytes()
    assert b"\r\n" not in written
    assert written.decode("utf-8").startswith("# Changelog\n")
    assert run(capsys, "changelog", "--output", "CHANGELOG.md", "--check") == (0, "", "")

    project.commit("feat: something new")
    code, _, err = run(capsys, "changelog", "--output", "CHANGELOG.md", "--check")
    assert code == 1
    assert "out of date" in err


def test_check_ignores_commit_shas(
    project: GitRepo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A rebase merge rewrites every SHA but not the content: --check must still pass.
    monkeypatch.chdir(project.path)
    assert run(capsys, "changelog", "--output", "CHANGELOG.md")[0] == 0
    changelog = project.path / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8")
    changelog.write_text(re.sub(r"`[0-9a-f]{7}`", "`0000000`", text), encoding="utf-8")
    assert run(capsys, "changelog", "--output", "CHANGELOG.md", "--check") == (0, "", "")
    changelog.write_text(text.replace("handle empty repo", "handle full repo"), encoding="utf-8")
    assert run(capsys, "changelog", "--output", "CHANGELOG.md", "--check")[0] == 1


def test_next_with_nothing_to_release_and_no_tags(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit("docs: readme")
    assert run(capsys, "next", "--repo", str(repo.path)) == (0, "0.0.0\n", "")


def test_check_reports_missing_file(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    target = str(project.path / "CHANGELOG.md")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", target, "--check")
    assert code == 1
    assert "out of date" in err


def test_check_needs_output(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["changelog", "--repo", str(project.path), "--check"])
    assert exc.value.code == 2
    assert "--check needs --output" in capsys.readouterr().err


def test_output_outside_repository_is_refused(
    project: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = tmp_path / "elsewhere.md"
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", str(outside))
    assert code == 2
    assert "inside the repository" in err
    assert not outside.exists()


def test_output_traversal_is_refused(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    sneaky = str(project.path / ".." / "escape.md")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", sneaky)
    assert code == 2
    assert "inside the repository" in err


def test_output_into_git_dir_is_refused(
    project: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    target = str(project.path / ".git" / "hooks" / "post-checkout")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", target)
    assert code == 2
    assert ".git" in err


@pytest.mark.parametrize("git_dir", [".GIT", ".Git"])
def test_output_into_git_dir_is_refused_in_any_case(
    project: GitRepo, git_dir: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # Case-insensitive file systems (Windows, macOS) treat .GIT as .git.
    target = str(project.path / git_dir / "hooks" / "post-checkout")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", target)
    assert code == 2
    assert ".git" in err


def test_output_must_be_a_file(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    (project.path / "docs").mkdir()
    target = str(project.path / "docs")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", target)
    assert code == 2
    assert "not a regular file" in err


def test_output_parent_must_exist(project: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    target = str(project.path / "missing" / "CHANGELOG.md")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", target)
    assert code == 2
    assert "does not exist" in err


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need admin rights on Windows")
def test_output_symlink_is_refused(
    project: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me", encoding="utf-8")
    link = project.path / "CHANGELOG.md"
    link.symlink_to(victim)
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", str(link))
    assert code == 2
    assert "symbolic link" in err
    assert victim.read_text(encoding="utf-8") == "keep me"


def test_symlink_check_on_every_platform(
    project: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "is_symlink", lambda _self: True)
    target = str(project.path / "CHANGELOG.md")
    code, _, err = run(capsys, "changelog", "--repo", str(project.path), "-o", target)
    assert code == 2
    assert "symbolic link" in err


def test_not_a_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "next", "--repo", str(tmp_path))
    assert code == 2
    assert "not a git repository" in err


@pytest.mark.parametrize("prefix", ["v;rm", "../v", "-v", "v v", "x" * 65])
def test_invalid_tag_prefix(
    project: GitRepo, prefix: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["next", "--repo", str(project.path), f"--tag-prefix={prefix}"])
    assert exc.value.code == 2
    assert "invalid tag prefix" in capsys.readouterr().err


def test_custom_tag_prefix(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.commit("feat: api")
    repo.tag("api/v1.0.0")
    repo.commit("fix: api bug")
    code, out, _ = run(capsys, "next", "--repo", str(repo.path), "--tag-prefix", "api/v")
    assert (code, out) == (0, "1.0.1\n")


def test_shallow_clone_warns(
    project: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clone = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "--quiet", "--depth=1", project.path.as_uri(), str(clone)],
        check=True,
        capture_output=True,
    )
    code, _, err = run(capsys, "next", "--repo", str(clone))
    assert code == 0
    assert "shallow clone" in err


def test_module_entry_point(project: GitRepo) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "commit_changelog", "next", "--repo", str(project.path)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "0.1.1"
