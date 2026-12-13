"""Turn a raw git commit into a Conventional Commit, or ``None`` when it is not one.

Follows https://www.conventionalcommits.org/en/v1.0.0/ with two practical additions:
merge commits are skipped (their changes arrive through the merged commits) and git's
own ``Revert "..."`` message counts as a ``revert``. The message is untrusted text:
this layer only matches it with anchored, linear-time patterns and never executes it.
"""

from __future__ import annotations

import re

from commit_changelog.models import ConventionalCommit, RawCommit

_HEADER = re.compile(
    r"(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()\r\n]+)\))?(?P<bang>!)?: (?P<description>\S.*)"
)
_GIT_REVERT = re.compile(r'Revert "(?P<header>.+)"')
_REVERTED_SHA = re.compile(r"This reverts commit (?P<sha>[0-9a-fA-F]{7,40})\b")
_BREAKING = re.compile(r"BREAKING[ -]CHANGE:(?: (?P<text>.*))?")
_ANY_FOOTER = re.compile(r"(?:BREAKING[ -]CHANGE|[A-Za-z][A-Za-z-]*)(?:: | #)")


def _breaking_notes(body_lines: list[str]) -> tuple[bool, tuple[str, ...]]:
    """Find ``BREAKING CHANGE:`` footers; a note runs until a blank line or another footer."""
    notes: list[list[str]] = []
    collecting = False
    for line in body_lines:
        match = _BREAKING.fullmatch(line)
        if match is not None:
            notes.append([match["text"] or ""])
            collecting = True
        elif collecting and line.strip() and not _ANY_FOOTER.match(line):
            notes[-1].append(line.strip())
        else:
            collecting = False
    joined = (" ".join(part.strip() for part in parts if part.strip()) for parts in notes)
    return bool(notes), tuple(note for note in joined if note)


def parse_commit(raw: RawCommit) -> ConventionalCommit | None:
    if len(raw.parents) > 1:
        return None
    lines = raw.message.replace("\r\n", "\n").split("\n")
    header, body = lines[0].rstrip(), lines[1:]

    reverted = _REVERTED_SHA.search("\n".join(body))
    reverts = reverted["sha"].lower() if reverted else None

    git_revert = _GIT_REVERT.fullmatch(header)
    if git_revert is not None:
        return ConventionalCommit(
            sha=raw.sha,
            type="revert",
            scope=None,
            description=git_revert["header"],
            breaking=False,
            breaking_notes=(),
            reverts=reverts,
        )

    match = _HEADER.fullmatch(header)
    if match is None:
        return None
    footer_breaking, notes = _breaking_notes(body)
    commit_type = match["type"].lower()
    return ConventionalCommit(
        sha=raw.sha,
        type=commit_type,
        scope=match["scope"],
        description=match["description"],
        breaking=bool(match["bang"]) or footer_breaking,
        breaking_notes=notes,
        reverts=reverts if commit_type == "revert" else None,
    )
