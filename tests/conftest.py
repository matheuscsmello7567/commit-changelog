"""Throwaway git repositories built inside each test. No network, no user git config."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Ignore ~/.gitconfig and /etc/gitconfig (commit signing, hooks, aliases...) so the
    # tests behave the same on every machine and in CI.
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "empty-gitconfig"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.invalid")


class GitRepo:
    """Small driver for a real repository on disk, with a fixed clock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._clock = 0
        self._dates: dict[str, str] = {}
        path.mkdir(parents=True, exist_ok=True)
        self.git("init", "--quiet", "--initial-branch=main")

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, **self._dates},
        )
        return result.stdout.strip()

    def _tick(self) -> None:
        # One hour per commit from 2026-01-01T00:00Z: deterministic and strictly ordered.
        self._clock += 1
        stamp = f"{1767225600 + self._clock * 3600} +0000"
        self._dates = {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}

    def commit(self, message: str) -> str:
        self._tick()
        message_file = self.path.parent / f"{self.path.name}-msg.txt"
        message_file.write_bytes(message.encode("utf-8"))
        self.git(
            "commit", "--quiet", "--allow-empty", "--cleanup=verbatim", "-F", str(message_file)
        )
        return self.git("rev-parse", "HEAD")

    def tag(self, name: str, *, annotated: bool = False, target: str = "HEAD") -> None:
        if annotated:
            self._tick()
            self.git("tag", "-a", name, "-m", f"release {name}", target)
        else:
            self.git("tag", name, target)

    def merge(self, branch: str, message: str) -> str:
        self._tick()
        self.git("merge", "--quiet", "--no-ff", "-m", message, branch)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> GitRepo:
    return GitRepo(tmp_path / "repo")
