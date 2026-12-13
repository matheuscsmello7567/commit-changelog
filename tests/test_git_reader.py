from __future__ import annotations

import contextlib
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from commit_changelog.git_reader import GitError, GitReader
from commit_changelog.versioning import SemVer
from tests.conftest import GitRepo


def test_rejects_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(GitError, match="not a directory"):
        GitReader(tmp_path / "nope")


def test_rejects_directory_outside_a_repository(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(GitError, match="not a git repository"):
        GitReader(plain)


def test_rejects_repository_without_commits(repo: GitRepo) -> None:
    with pytest.raises(GitError, match="no commits"):
        GitReader(repo.path)


def test_reports_missing_git(repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.commit("feat: x")
    monkeypatch.setenv("PATH", "")
    with pytest.raises(GitError, match="git executable not found"):
        GitReader(repo.path)


def test_reports_timeout(repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.commit("feat: x")

    def slow(*_args: Any, **_kwargs: Any) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(GitError, match="timed out"):
        GitReader(repo.path)


def test_root_is_the_top_level_even_from_a_subdirectory(repo: GitRepo) -> None:
    repo.commit("feat: x")
    sub = repo.path / "pkg"
    sub.mkdir()
    assert GitReader(sub).root == repo.path.resolve()


def test_commits_newest_first_with_parents_and_raw_message(repo: GitRepo) -> None:
    first = repo.commit("feat: first")
    body = "fix: second\n\nbody with \x1f unit separator and ünïcödé\n"
    second = repo.commit(body)
    commits = GitReader(repo.path).commits(since=None)
    assert [c.sha for c in commits] == [second, first]
    assert commits[0].parents == (first,)
    assert commits[1].parents == ()
    assert commits[0].message == body.rstrip("\n")


def test_commits_since_a_commit(repo: GitRepo) -> None:
    first = repo.commit("feat: first")
    second = repo.commit("fix: second")
    assert [c.sha for c in GitReader(repo.path).commits(since=first)] == [second]


def test_commits_between_two_commits(repo: GitRepo) -> None:
    first = repo.commit("feat: first")
    second = repo.commit("fix: second")
    repo.commit("fix: third")
    commits = GitReader(repo.path).commits(since=first, until=second)
    assert [c.sha for c in commits] == [second]


def test_merge_commit_has_two_parents(repo: GitRepo) -> None:
    repo.commit("feat: base")
    repo.git("checkout", "--quiet", "-b", "topic")
    repo.commit("feat: topic work")
    repo.git("checkout", "--quiet", "main")
    repo.commit("fix: main work")
    merge = repo.merge("topic", "Merge branch 'topic'")
    commits = GitReader(repo.path).commits(since=None)
    merged = next(c for c in commits if c.sha == merge)
    assert len(merged.parents) == 2


def test_bad_revision_raises(repo: GitRepo) -> None:
    repo.commit("feat: x")
    with pytest.raises(GitError, match="git log failed"):
        GitReader(repo.path).commits(since="0" * 40)


def test_tags_filtered_parsed_and_sorted(repo: GitRepo) -> None:
    first = repo.commit("feat: one")
    repo.tag("v0.1.0")
    second = repo.commit("feat: two")
    repo.tag("v0.10.0", annotated=True)
    repo.tag("v0.2.0-rc.1", target=first)
    repo.tag("not-a-version")
    repo.tag("0.3.0")  # wrong prefix
    repo.tag("v1.0")  # not SemVer
    tags = GitReader(repo.path).tags(prefix="v")
    assert [t.name for t in tags] == ["v0.1.0", "v0.2.0-rc.1", "v0.10.0"]
    assert tags[0].version == SemVer(0, 1, 0)
    assert tags[0].sha == first
    assert tags[2].sha == second
    # The date is the tagged commit's (2026-01-01T02:00Z), not the annotated tag's.
    assert tags[2].date == "2026-01-01"


def test_tags_with_custom_prefix_for_monorepos(repo: GitRepo) -> None:
    repo.commit("feat: one")
    repo.tag("api-v1.2.0")
    repo.tag("web-v3.0.0")
    tags = GitReader(repo.path).tags(prefix="api-v")
    assert [t.name for t in tags] == ["api-v1.2.0"]


def test_tags_not_reachable_from_head_are_ignored(repo: GitRepo) -> None:
    repo.commit("feat: base")
    repo.git("checkout", "--quiet", "-b", "other")
    repo.commit("feat: elsewhere")
    repo.tag("v9.0.0")
    repo.git("checkout", "--quiet", "main")
    assert GitReader(repo.path).tags(prefix="v") == []


def test_tag_on_a_tree_is_ignored(repo: GitRepo) -> None:
    repo.commit("feat: base")
    tree = repo.git("rev-parse", "HEAD^{tree}")
    repo.tag("v5.0.0", annotated=True, target=tree)
    assert GitReader(repo.path).tags(prefix="v") == []


def test_shallow_detection(repo: GitRepo, tmp_path: Path) -> None:
    repo.commit("feat: one")
    repo.commit("feat: two")
    assert not GitReader(repo.path).is_shallow()
    clone = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "--quiet", "--depth=1", repo.path.as_uri(), str(clone)],
        check=True,
        capture_output=True,
    )
    assert GitReader(clone).is_shallow()


def test_hostile_promisor_config_cannot_run_commands(repo: GitRepo, tmp_path: Path) -> None:
    # A repository copied from an archive can claim to be a partial clone whose missing
    # objects come from a "remote" reached through an attacker-chosen sshCommand.
    repo.commit("feat: a")
    repo.tag("v1.0.0", annotated=True)
    tag_object = repo.git("rev-parse", "v1.0.0")
    loose = repo.path / ".git" / "objects" / tag_object[:2] / tag_object[2:]
    loose.chmod(0o644)  # git stores objects read-only; Windows refuses to delete those
    loose.unlink()
    marker = (tmp_path / "PWNED.txt").as_posix()
    repo.git("config", "core.repositoryformatversion", "1")
    repo.git("config", "extensions.partialClone", "origin")
    repo.git("config", "remote.origin.url", "ssh://attacker.invalid/x")
    repo.git("config", "remote.origin.promisor", "true")
    repo.git("config", "core.sshCommand", f"echo pwned > '{marker}'; exit 1; true")
    with contextlib.suppress(GitError):
        GitReader(repo.path).tags(prefix="v")
    assert not (tmp_path / "PWNED.txt").exists()


def test_git_in_current_directory_is_never_used(
    repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.commit("feat: a")
    trap = tmp_path / "trap"
    trap.mkdir()
    for name in ("git", "git.bat", "git.cmd", "git.exe"):
        fake = trap / name
        fake.write_text("#!/bin/sh\necho hijacked\n", encoding="utf-8")
        fake.chmod(0o755)
    monkeypatch.chdir(trap)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(trap), os.environ["PATH"]]))
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    reader = GitReader(repo.path)
    assert Path(reader.git).parent.resolve() != trap.resolve()
    assert reader.commits(since=None)[0].message == "feat: a"


def test_os_error_becomes_git_error(repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.commit("feat: x")

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise NotADirectoryError("nul")

    monkeypatch.setattr(subprocess, "run", broken)
    with pytest.raises(GitError, match="could not run git"):
        GitReader(repo.path)
