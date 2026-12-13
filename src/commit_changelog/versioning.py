"""Semantic Versioning 2.0.0: parse, order and compute the next version.

Pure functions only: no git, no I/O. The rule layer of the tool.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import IntEnum

# SemVer 2.0.0 grammar (semver.org), ASCII only. Build metadata is accepted and dropped:
# it has no effect on precedence.
_NUMBER = r"0|[1-9][0-9]*"
_PRE_ID = r"0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
_SEMVER = re.compile(
    rf"(?P<major>{_NUMBER})\.(?P<minor>{_NUMBER})\.(?P<patch>{_NUMBER})"
    rf"(?:-(?P<pre>(?:{_PRE_ID})(?:\.(?:{_PRE_ID}))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
_LABEL = re.compile(r"[A-Za-z][0-9A-Za-z-]*")
# Far beyond any real version; keeps int() away from Python's 4300-digit limit.
_MAX_LENGTH = 256


class Bump(IntEnum):
    """How much a set of commits moves the version. Ordered: max() picks the strongest."""

    NONE = 0
    PATCH = 1
    MINOR = 2
    MAJOR = 3


@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    pre: tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> SemVer | None:
        if len(text) > _MAX_LENGTH:
            return None
        match = _SEMVER.fullmatch(text)
        if match is None:
            return None
        pre = match["pre"]
        return cls(
            int(match["major"]),
            int(match["minor"]),
            int(match["patch"]),
            tuple(pre.split(".")) if pre else (),
        )

    @property
    def is_prerelease(self) -> bool:
        return bool(self.pre)

    @property
    def core(self) -> SemVer:
        return replace(self, pre=())

    def _key(self) -> tuple[int, int, int, int, tuple[tuple[int, int, str], ...]]:
        # A release outranks any of its pre-releases; numeric identifiers sort numerically
        # and below alphanumeric ones; a shorter identifier list sorts first on a tie.
        ids = tuple((0, int(i), "") if i.isdigit() else (1, 0, i) for i in self.pre)
        return (self.major, self.minor, self.patch, 0 if self.pre else 1, ids)

    def __lt__(self, other: SemVer) -> bool:
        return self._key() < other._key()

    def __le__(self, other: SemVer) -> bool:
        return self._key() <= other._key()

    def __gt__(self, other: SemVer) -> bool:
        return self._key() > other._key()

    def __ge__(self, other: SemVer) -> bool:
        return self._key() >= other._key()

    def __str__(self) -> str:
        core = f"{self.major}.{self.minor}.{self.patch}"
        return f"{core}-{'.'.join(self.pre)}" if self.pre else core


def _bumped(version: SemVer, bump: Bump) -> SemVer:
    """Apply a real bump (never ``Bump.NONE``) to a release version."""
    if bump is Bump.PATCH:
        return SemVer(version.major, version.minor, version.patch + 1)
    if bump is Bump.MAJOR and version.major > 0:
        return SemVer(version.major + 1, 0, 0)
    # MINOR, or MAJOR below 1.0.0: there anything may change (SemVer item 4), so a
    # breaking change moves the minor.
    return SemVer(version.major, version.minor + 1, 0)


def next_version(
    stable: SemVer, latest: SemVer | None, bump: Bump, pre: str | None = None
) -> SemVer:
    """Next version after ``stable`` (last release) given the strongest ``bump``.

    ``latest`` is the newest tag of any kind, which may be a pre-release of the version
    being prepared; ``pre`` asks for a pre-release such as ``rc`` (giving ``-rc.N``).
    """
    if pre is not None and _LABEL.fullmatch(pre) is None:
        raise ValueError(
            f"invalid pre-release label {pre!r}: "
            "use letters, digits and '-', starting with a letter"
        )
    if bump is Bump.NONE:
        return latest if latest is not None else stable
    base = _bumped(stable, bump)
    # Never go below a pre-release already tagged (say 2.0.0-rc.1 cut by hand).
    if latest is not None and latest.is_prerelease and latest.core > base:
        base = latest.core
    if pre is None:
        return base
    counter = 1
    if latest is not None and latest.is_prerelease and latest.core == base:
        label, *rest = latest.pre
        if label == pre:
            counter = int(rest[0]) + 1 if rest and rest[0].isdigit() else 1
    return replace(base, pre=(pre, str(counter)))
