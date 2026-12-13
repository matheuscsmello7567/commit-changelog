from __future__ import annotations

import pytest

from commit_changelog.models import RawCommit
from commit_changelog.parser import parse_commit

SHA = "a" * 40
PARENT = "b" * 40


def raw(message: str, parents: tuple[str, ...] = (PARENT,)) -> RawCommit:
    return RawCommit(sha=SHA, parents=parents, message=message)


def test_simple_feature() -> None:
    commit = parse_commit(raw("feat: add notes command"))
    assert commit is not None
    assert commit.sha == SHA
    assert commit.type == "feat"
    assert commit.scope is None
    assert commit.description == "add notes command"
    assert not commit.breaking
    assert commit.breaking_notes == ()
    assert commit.reverts is None


def test_scope_and_type_case_is_normalized() -> None:
    commit = parse_commit(raw("Fix(CLI): handle empty repo\n\nlonger body"))
    assert commit is not None
    assert commit.type == "fix"
    assert commit.scope == "CLI"
    assert commit.description == "handle empty repo"


def test_bang_marks_breaking_change() -> None:
    commit = parse_commit(raw("feat(api)!: drop Python 3.9"))
    assert commit is not None
    assert commit.breaking
    assert commit.breaking_notes == ()


@pytest.mark.parametrize("token", ["BREAKING CHANGE", "BREAKING-CHANGE"])
def test_breaking_change_footer(token: str) -> None:
    message = (
        "refactor: new config format\n\n"
        "Body paragraph.\n\n"
        f"{token}: the `[tool]` table is now `[tool.x]`\n"
        "and old keys are ignored.\n"
        "Refs: #12\n"
    )
    commit = parse_commit(raw(message))
    assert commit is not None
    assert commit.breaking
    assert commit.breaking_notes == (
        "the `[tool]` table is now `[tool.x]` and old keys are ignored.",
    )


def test_lowercase_breaking_footer_is_not_a_footer() -> None:
    commit = parse_commit(raw("fix: x\n\nbreaking change: nope"))
    assert commit is not None
    assert not commit.breaking


def test_breaking_footer_stops_at_blank_line() -> None:
    commit = parse_commit(raw("feat: x\n\nBREAKING CHANGE: first\n\ntrailing text"))
    assert commit is not None
    assert commit.breaking_notes == ("first",)


def test_empty_breaking_footer_still_breaks() -> None:
    commit = parse_commit(raw("feat: x\n\nBREAKING CHANGE:"))
    assert commit is not None
    assert commit.breaking
    assert commit.breaking_notes == ()


def test_crlf_message() -> None:
    commit = parse_commit(raw("fix: windows\r\n\r\nBREAKING CHANGE: crlf\r\n"))
    assert commit is not None
    assert commit.description == "windows"
    assert commit.breaking_notes == ("crlf",)


@pytest.mark.parametrize(
    "message",
    [
        "update readme",
        "feat add thing",
        "feat:no space",
        "feat: ",
        "feat():  empty scope",
        "feat(a(b)): nested",
        "fe at: space in type",
        "WIP",
        "",
        "\n\nbody only",
    ],
)
def test_non_conventional_messages_are_ignored(message: str) -> None:
    assert parse_commit(raw(message)) is None


def test_merge_commits_are_ignored() -> None:
    assert parse_commit(raw("feat: merged", parents=(PARENT, "c" * 40))) is None


def test_root_commit_is_parsed() -> None:
    assert parse_commit(raw("feat: first", parents=())) is not None


def test_git_revert_message() -> None:
    target = "1234567" + "0" * 33
    message = f'Revert "feat(cli): add flag"\n\nThis reverts commit {target}.\n'
    commit = parse_commit(raw(message))
    assert commit is not None
    assert commit.type == "revert"
    assert commit.description == "feat(cli): add flag"
    assert commit.reverts == target


def test_conventional_revert_type_with_reference() -> None:
    commit = parse_commit(raw("revert: undo flag\n\nThis reverts commit abcdef1."))
    assert commit is not None
    assert commit.type == "revert"
    assert commit.reverts == "abcdef1"


def test_revert_without_reference() -> None:
    commit = parse_commit(raw('Revert "something odd"'))
    assert commit is not None
    assert commit.type == "revert"
    assert commit.reverts is None


def test_description_keeps_only_the_header_line() -> None:
    commit = parse_commit(raw("docs: one\ntwo"))
    assert commit is not None
    assert commit.description == "one"
