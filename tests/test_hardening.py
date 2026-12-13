"""Tests that kill the mutants a manual mutation run left alive (delta-scorch)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from commit_changelog.git_reader import GitError, GitReader
from commit_changelog.models import RawCommit
from commit_changelog.parser import parse_commit
from commit_changelog.render import escape
from commit_changelog.service import collect
from tests.conftest import GitRepo
from tests.test_service import raw as fake_raw
from tests.test_service import sha


def test_revision_cannot_become_an_option(repo: GitRepo, tmp_path: Path) -> None:
    repo.commit("feat: x")
    leak = tmp_path / "leak.txt"
    with pytest.raises(GitError, match="git log failed"):
        GitReader(repo.path).commits(since=None, until=f"--output={leak}")
    assert not leak.exists()


def test_every_git_call_disables_risky_config(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.commit("feat: x")
    seen: list[list[str]] = []
    real = subprocess.run

    envs: list[dict[str, str]] = []

    def spy(argv: list[str], **kwargs: Any) -> Any:
        seen.append(argv)
        envs.append(kwargs["env"])
        return real(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    reader = GitReader(repo.path)
    reader.tags("v")
    reader.commits(since=None)
    assert seen
    for argv in seen:
        for setting in ("core.fsmonitor=false", "protocol.allow=never", "log.showSignature=false"):
            assert setting in argv
            assert argv[argv.index(setting) - 1] == "-c"
    assert all(env.get("GIT_NO_LAZY_FETCH") == "1" for env in envs)


def test_reverts_reference_ignored_outside_revert_type() -> None:
    message = "feat: redo\n\nThis reverts commit abcdef1."
    commit = parse_commit(RawCommit(sha="a" * 40, parents=("b" * 40,), message=message))
    assert commit is not None
    assert commit.reverts is None


def test_escape_keeps_exactly_max_chars() -> None:
    assert escape("x" * 300) == "x" * 300


def test_second_revert_of_same_commit_is_kept() -> None:
    raws = [
        fake_raw(3, f'Revert "feat: a"\n\nThis reverts commit {sha(1)}.'),
        fake_raw(2, f'Revert "feat: a"\n\nThis reverts commit {sha(1)}.'),
        fake_raw(1, "feat: a"),
    ]
    commits, _ = collect(raws)
    assert [c.sha for c in commits] == [sha(2)]
