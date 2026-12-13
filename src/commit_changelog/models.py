"""Plain data shared by the layers. No behavior, no I/O."""

from __future__ import annotations

from dataclasses import dataclass

from commit_changelog.versioning import SemVer


@dataclass(frozen=True)
class RawCommit:
    """A commit as git stores it. ``message`` is untrusted text written by anyone."""

    sha: str
    parents: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class Tag:
    """A release tag: its name, the version it carries and its commit's date (UTC, ISO)."""

    name: str
    version: SemVer
    sha: str
    date: str


@dataclass(frozen=True)
class ConventionalCommit:
    sha: str
    type: str
    scope: str | None
    description: str
    breaking: bool
    breaking_notes: tuple[str, ...]
    reverts: str | None
