"""Command line: ``next``, ``notes`` and ``changelog``.

Exit codes: 0 success, 1 ``--check`` found the CHANGELOG out of date, 2 usage or git error.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path

from commit_changelog import __version__
from commit_changelog.git_reader import GitError, GitReader
from commit_changelog.render import LOCALES, MarkdownRenderer
from commit_changelog.service import ChangelogService, UnknownTagError

_PREFIX = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9._/-]{0,63})?")
_SHA_REFERENCE = re.compile(r"\(`[0-9a-f]{7}`\)$", re.MULTILINE)


def _without_shas(text: str) -> str:
    """CHANGELOG content minus commit SHAs, which a rebase merge rewrites."""
    return _SHA_REFERENCE.sub("(`sha`)", text)


class UsageError(Exception):
    """Bad input the user can fix: reported with exit code 2."""


def _tag_prefix(value: str) -> str:
    if _PREFIX.fullmatch(value) is None:
        raise argparse.ArgumentTypeError(
            f"invalid tag prefix {value!r}: up to 64 letters, digits, '.', '_', '/' or '-',"
            " starting with a letter or digit"
        )
    return value


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--repo", type=Path, default=Path(), help="repository path (default: current directory)"
    )
    common.add_argument(
        "--tag-prefix",
        type=_tag_prefix,
        default="v",
        help="release tags are <prefix><version> (default: v; use '' for bare versions)",
    )

    parser = argparse.ArgumentParser(
        prog="commit-changelog",
        description="CHANGELOG, release notes and next version from Conventional Commits.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    next_cmd = commands.add_parser(
        "next", parents=[common], help="print the next semantic version"
    )
    next_cmd.add_argument(
        "--pre", metavar="LABEL", help="pre-release label, e.g. rc -> 1.2.0-rc.1"
    )
    next_cmd.add_argument(
        "--json", action="store_true", help="print current, next and bump as JSON"
    )

    for name, help_text in (
        ("notes", "print release notes for unreleased work or for one tag"),
        ("changelog", "print or write the full CHANGELOG"),
    ):
        sub = commands.add_parser(name, parents=[common], help=help_text)
        sub.add_argument("--lang", choices=sorted(LOCALES), default="en", help="output language")
        if name == "notes":
            sub.add_argument("--tag", help="release tag to describe (default: unreleased work)")
        else:
            sub.add_argument("-o", "--output", help="write to this file inside the repository")
            sub.add_argument(
                "--check",
                action="store_true",
                help="do not write: exit 1 if --output is not up to date (SHAs ignored)",
            )
    return parser


def _output_path(raw: str, root: Path) -> Path:
    """Resolve ``--output`` and refuse anything that could write outside the work tree."""
    path = Path(raw) if Path(raw).is_absolute() else Path.cwd() / raw
    if path.is_symlink():
        raise UsageError(f"refusing to write through a symbolic link: {path}")
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(root)
    except ValueError:
        raise UsageError(f"--output must be inside the repository ({root})") from None
    # casefold: Windows and macOS file systems treat .GIT as .git.
    if relative.parts and relative.parts[0].casefold() == ".git":
        raise UsageError("--output must not point inside .git")
    if not resolved.parent.is_dir():
        raise UsageError(f"directory {resolved.parent} does not exist")
    if resolved.exists() and not resolved.is_file():
        raise UsageError(f"{resolved} is not a regular file")
    return resolved


def _run(args: argparse.Namespace) -> int:
    reader = GitReader(args.repo)
    if reader.is_shallow():
        print(
            "commit-changelog: warning: shallow clone, history and tags may be incomplete"
            " (use fetch-depth: 0 in actions/checkout)",
            file=sys.stderr,
        )
    service = ChangelogService(reader, prefix=args.tag_prefix)

    if args.command == "next":
        try:
            plan = service.plan(pre=args.pre)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if args.json:
            data = {
                "current": str(plan.current) if plan.current else None,
                "next": str(plan.next),
                "bump": plan.bump.name.lower(),
            }
            print(json.dumps(data, sort_keys=True))
        else:
            print(plan.next)
        return 0

    renderer = MarkdownRenderer(LOCALES[args.lang])
    if args.command == "notes":
        try:
            release = service.release_for_tag(args.tag) if args.tag else service.unreleased()
        except UnknownTagError as exc:
            raise UsageError(str(exc)) from None
        if release.skipped:
            print(
                f"commit-changelog: {release.skipped} commit(s) skipped: not Conventional Commits",
                file=sys.stderr,
            )
        sys.stdout.write(renderer.notes(release))
        return 0

    document = renderer.changelog(service.releases())
    if args.output is None:
        sys.stdout.write(document)
        return 0
    target = _output_path(args.output, reader.root)
    if args.check:
        current = target.read_text(encoding="utf-8") if target.is_file() else None
        if current is None or _without_shas(current) != _without_shas(document):
            print(
                f"commit-changelog: {target.name} is out of date;"
                " run commit-changelog changelog --output to update it",
                file=sys.stderr,
            )
            return 1
        return 0
    # O_NOFOLLOW (POSIX) closes the gap between the symlink check above and this write.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with open(os.open(target, flags, 0o644), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(document)
    return 0


def main(argv: list[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):  # pragma: no branch - pytest swaps stdout
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    args = parser.parse_args(argv)
    if getattr(args, "check", False) and args.output is None:
        parser.error("--check needs --output")
    try:
        return _run(args)
    except (GitError, UsageError) as exc:
        print(f"commit-changelog: error: {exc}", file=sys.stderr)
        return 2
