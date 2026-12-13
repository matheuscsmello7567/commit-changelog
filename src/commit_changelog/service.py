"""Use cases: group the history into releases and compute the next version.

Depends on the ``HistorySource`` protocol, not on git: the CLI plugs in ``GitReader``,
tests plug in an in-memory fake.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from commit_changelog.models import ConventionalCommit, RawCommit, Tag
from commit_changelog.parser import parse_commit
from commit_changelog.versioning import Bump, SemVer, next_version

_BUMP_BY_TYPE = {"feat": Bump.MINOR, "fix": Bump.PATCH, "perf": Bump.PATCH, "revert": Bump.PATCH}


class HistorySource(Protocol):
    def tags(self, prefix: str) -> list[Tag]: ...

    def commits(self, since: str | None, until: str = "HEAD") -> list[RawCommit]: ...


class UnknownTagError(Exception):
    """The tag asked for is not a release tag reachable from HEAD."""


@dataclass(frozen=True)
class Release:
    """A tagged release, or the unreleased work when ``version`` is ``None``."""

    version: str | None
    date: str | None
    commits: tuple[ConventionalCommit, ...]
    skipped: int


@dataclass(frozen=True)
class VersionPlan:
    current: SemVer | None
    next: SemVer
    bump: Bump


def bump_for(commits: Iterable[ConventionalCommit]) -> Bump:
    return max(
        (Bump.MAJOR if c.breaking else _BUMP_BY_TYPE.get(c.type, Bump.NONE) for c in commits),
        default=Bump.NONE,
    )


def collect(raws: list[RawCommit]) -> tuple[list[ConventionalCommit], int]:
    """Parse a range (newest first) and drop revert pairs that both fall inside it.

    Returns the commits and how many non-merge commits were not Conventional Commits.
    """
    parsed: list[ConventionalCommit] = []
    skipped = 0
    for raw in raws:
        commit = parse_commit(raw)
        if commit is not None:
            parsed.append(commit)
        elif len(raw.parents) <= 1:
            skipped += 1

    in_range = [raw.sha for raw in raws]
    dropped: set[str] = set()
    for commit in parsed:  # newest first, so a revert is seen before what it reverts
        if commit.sha in dropped or commit.reverts is None:
            continue
        prefix = commit.reverts
        target = next(
            (s for s in in_range if s.startswith(prefix) and s not in dropped and s != commit.sha),
            None,
        )
        if target is not None:
            dropped.update((commit.sha, target))
    return [c for c in parsed if c.sha not in dropped], skipped


class ChangelogService:
    def __init__(self, source: HistorySource, prefix: str = "v") -> None:
        self._source = source
        self._tags = source.tags(prefix)  # oldest version first

    def _release(self, since: Tag | None, until: Tag | None) -> Release:
        raws = self._source.commits(
            since=since.sha if since else None, until=until.sha if until else "HEAD"
        )
        commits, skipped = collect(raws)
        return Release(
            version=str(until.version) if until else None,
            date=until.date if until else None,
            commits=tuple(commits),
            skipped=skipped,
        )

    def unreleased(self) -> Release:
        return self._release(self._tags[-1] if self._tags else None, None)

    def releases(self) -> list[Release]:
        """Unreleased work first, then every tagged release, newest first."""
        tagged = [
            self._release(self._tags[i - 1] if i else None, tag)
            for i, tag in enumerate(self._tags)
        ]
        return [self.unreleased(), *reversed(tagged)]

    def release_for_tag(self, name: str) -> Release:
        for i, tag in enumerate(self._tags):
            if tag.name == name:
                return self._release(self._tags[i - 1] if i else None, tag)
        raise UnknownTagError(f"{name!r} is not a release tag reachable from HEAD")

    def plan(self, pre: str | None = None) -> VersionPlan:
        stable = [t for t in self._tags if not t.version.is_prerelease]
        last_stable = stable[-1] if stable else None
        commits, _ = collect(self._source.commits(since=last_stable.sha if last_stable else None))
        bump = bump_for(commits)
        latest = self._tags[-1].version if self._tags else None
        base = last_stable.version if last_stable else SemVer(0, 0, 0)
        return VersionPlan(current=latest, next=next_version(base, latest, bump, pre), bump=bump)
