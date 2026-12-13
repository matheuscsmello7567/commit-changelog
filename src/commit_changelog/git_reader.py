"""Read tags and commits from a local repository by running ``git``.

Security rules for this layer (the only one that starts a process):

* ``git`` runs without a shell, with an argument list. Nothing is ever interpolated
  into a command string.
* No revision given by the user reaches git: ranges are built from commit SHAs that git
  itself returned, plus the literal ``HEAD``; ``--end-of-options`` guards them anyway.
* ``git`` is looked up only in absolute PATH entries, never in the current directory:
  on Windows a ``git.bat`` inside a cloned repository would otherwise run instead.
* Repository config that can run programs is neutralized for these calls: no fsmonitor,
  no transport at all (``protocol.allow=never`` and ``GIT_NO_LAZY_FETCH``, so a fake
  "partial clone" cannot reach its attacker-chosen ``core.sshCommand``), and
  ``log.showSignature`` cannot inject extra lines.
* Output is decoded as UTF-8 with replacement: bytes from commit messages never crash
  the tool and are treated as data by every later layer.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from commit_changelog.models import RawCommit, Tag
from commit_changelog.versioning import SemVer

_TIMEOUT_SECONDS = 60
_FIELD = "\x1f"
_SAFE_CONFIG = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "protocol.allow=never",
    "-c",
    "log.showSignature=false",
)
_TAG_FORMAT = "%00".join(
    [
        "%(refname:strip=2)",
        "%(objectname)",
        "%(*objectname)",
        "%(committerdate:unix)",
        "%(*committerdate:unix)",
    ]
)


class GitError(Exception):
    """git is missing, the path is not a repository, or a git command failed."""


def find_git() -> str | None:
    """First ``git`` in an absolute PATH entry that is not the current directory."""
    extensions = [ext for ext in os.environ.get("PATHEXT", "").split(os.pathsep) if ext]
    names = ["git", *(f"git{ext.lower()}" for ext in extensions)]
    here = Path.cwd().resolve()
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        directory = Path(entry)
        if not entry or not directory.is_absolute() or directory.resolve() == here:
            continue
        for name in names:
            candidate = directory / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


class GitReader:
    """History of one repository. Implements the ``HistorySource`` protocol."""

    def __init__(self, path: Path) -> None:
        if not path.is_dir():
            raise GitError(f"{path} is not a directory")
        git = find_git()
        if git is None:
            raise GitError("git executable not found on PATH")
        self.git = git
        top = self._run(path, "rev-parse", "--show-toplevel", what="not a git repository")
        self.root = Path(top).resolve()
        self._run(
            self.root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", what="no commits"
        )

    def _run(self, cwd: Path, *args: str, what: str) -> str:
        try:
            result = subprocess.run(  # noqa: S603 - fixed argv list, no shell
                [self.git, *_SAFE_CONFIG, *args],
                cwd=cwd,
                env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
                capture_output=True,
                stdin=subprocess.DEVNULL,
                check=False,
                timeout=_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git {args[0]} timed out after {_TIMEOUT_SECONDS}s") from exc
        except OSError as exc:
            raise GitError(f"could not run git in {cwd}: {exc}") from exc
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
            suffix = f": {detail[0]}" if detail else ""
            raise GitError(f"{what} ({cwd}){suffix}")
        return result.stdout.decode("utf-8", errors="replace").rstrip("\n")

    def is_shallow(self) -> bool:
        out = self._run(
            self.root, "rev-parse", "--is-shallow-repository", what="git rev-parse failed"
        )
        return out == "true"

    def tags(self, prefix: str) -> list[Tag]:
        """Release tags ``<prefix><semver>`` reachable from HEAD, oldest version first."""
        out = self._run(
            self.root,
            "for-each-ref",
            "--merged=HEAD",
            f"--format={_TAG_FORMAT}",
            "refs/tags/",
            what="git for-each-ref failed",
        )
        tags: list[Tag] = []
        for line in out.splitlines():
            name, obj, peeled, date, peeled_date = line.split("\x00")
            if not name.startswith(prefix):
                continue
            version = SemVer.parse(name[len(prefix) :])
            # Annotated tags are dated by the commit they point to, like lightweight ones.
            stamp = peeled_date if peeled else date
            if version is None or not stamp:
                continue
            day = datetime.fromtimestamp(int(stamp), tz=timezone.utc).date().isoformat()
            tags.append(Tag(name=name, version=version, sha=peeled or obj, date=day))
        return sorted(tags, key=lambda tag: (tag.version, tag.name))

    def commits(self, since: str | None, until: str = "HEAD") -> list[RawCommit]:
        """Commits reachable from ``until`` but not from ``since``, newest first."""
        revision = f"{since}..{until}" if since else until
        out = self._run(
            self.root,
            "log",
            "-z",
            "--encoding=UTF-8",
            f"--format=%H{_FIELD}%P{_FIELD}%B",
            "--end-of-options",
            revision,
            what="git log failed",
        )
        commits: list[RawCommit] = []
        for record in out.split("\x00"):
            if not record:
                continue
            sha, parents, message = record.split(_FIELD, 2)
            commits.append(
                RawCommit(sha=sha, parents=tuple(parents.split()), message=message.rstrip("\n"))
            )
        return commits
