from __future__ import annotations

import re

import pytest

from commit_changelog.models import ConventionalCommit
from commit_changelog.render import LOCALES, MarkdownRenderer, escape
from commit_changelog.service import Release


def commit(
    description: str,
    type_: str = "feat",
    scope: str | None = None,
    *,
    breaking: bool = False,
    notes: tuple[str, ...] = (),
    n: int = 1,
) -> ConventionalCommit:
    return ConventionalCommit(
        sha=f"{n:x}" * 40,
        type=type_,
        scope=scope,
        description=description,
        breaking=breaking,
        breaking_notes=notes,
        reverts=None,
    )


def release(*commits: ConventionalCommit, version: str | None = "1.0.0") -> Release:
    return Release(
        version=version, date="2026-01-02" if version else None, commits=commits, skipped=0
    )


EN = MarkdownRenderer(LOCALES["en"])
PT = MarkdownRenderer(LOCALES["pt"])


def test_notes_group_sections_in_fixed_order() -> None:
    notes = EN.notes(
        release(
            commit("speed up", "perf", n=1),
            commit("crash on empty repo", "fix", "cli", n=2),
            commit("add notes", n=3),
            commit("update docs", "docs", n=4),
            commit("undo flag", "revert", n=5),
        )
    )
    assert notes == (
        "### Features\n\n"
        "- add notes (`3333333`)\n\n"
        "### Bug fixes\n\n"
        "- **cli:** crash on empty repo (`2222222`)\n\n"
        "### Performance\n\n"
        "- speed up (`1111111`)\n\n"
        "### Reverts\n\n"
        "- undo flag (`5555555`)\n"
    )


def test_breaking_changes_come_first_with_their_notes() -> None:
    notes = EN.notes(
        release(
            commit("new config", "refactor", "core", breaking=True, notes=("keys renamed",), n=1),
            commit("drop py39", breaking=True, n=2),
        )
    )
    assert notes == (
        "### Breaking changes\n\n"
        "- **core:** keys renamed (`1111111`)\n"
        "- drop py39 (`2222222`)\n\n"
        "### Features\n\n"
        "- drop py39 (`2222222`)\n"
    )


def test_empty_release() -> None:
    assert EN.notes(release(commit("x", "chore"))) == "_No notable changes._\n"
    assert PT.notes(release()) == "_Sem mudanças relevantes._\n"


def test_portuguese_sections() -> None:
    notes = PT.notes(release(commit("novo", n=1), commit("bug", "fix", n=2)))
    assert "### Novidades" in notes
    assert "### Correções" in notes


def test_changelog_document() -> None:
    document = EN.changelog(
        [
            release(commit("wip", n=4), version=None),
            release(commit("second", "fix", n=3), version="0.2.0"),
            release(commit("first", n=2), version="0.1.0"),
        ]
    )
    assert document.startswith("# Changelog\n\n")
    assert "## Unreleased\n\n### Features\n\n- wip (`4444444`)\n" in document
    assert "## 0.2.0 - 2026-01-02\n\n### Bug fixes\n" in document
    assert document.index("## 0.2.0") < document.index("## 0.1.0")
    assert document.endswith("- first (`2222222`)\n")
    assert "\n\n\n" not in document


def test_changelog_omits_empty_unreleased_but_keeps_empty_releases() -> None:
    document = PT.changelog([release(commit("x", "docs"), version=None), release(version="1.0.0")])
    assert "Não lançado" not in document
    assert "## 1.0.0 - 2026-01-02\n\n_Sem mudanças relevantes._\n" in document
    assert "Todas as mudanças relevantes" in document


def test_output_is_deterministic() -> None:
    releases = [release(commit("a", n=1), commit("b", "fix", n=2))]
    assert EN.changelog(releases) == EN.changelog(list(releases))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("plain text", "plain text"),
        ("<script>alert(1)</script>", r"\<script\>alert(1)\</script\>"),
        ('<img src=x onerror="alert(1)">', r'\<img src=x onerror="alert(1)"\>'),
        ("[click](https://evil.example)", "\\[click\\](https:\u200b//evil.example)"),
        ("![x](https://evil.example/t.png)", "\\!\\[x\\](https:\u200b//evil.example/t.png)"),
        ("**bold** _it_ ~~s~~ `code`", r"\*\*bold\*\* \_it\_ \~\~s\~\~ \`code\`"),
        ("a | b", r"a \| b"),
        ("&amp; &#60;", r"\&amp; \&\#60;"),
        ("back\\slash", "back\\\\slash"),
        ("# heading", r"\# heading"),
        ("- item", r"\- item"),
        ("+ item", r"\+ item"),
        ("1. item", r"1\. item"),
        ("2) item", r"2\) item"),
        ("thanks @octocat", "thanks @\u200boctocat"),
        ("line\nbreak\r\nand\ttab", "line break and tab"),
        ("ansi \x1b[31mred\x1b[0m", r"ansi \[31mred\[0m"),
        ("bidi \u202egnp.exe\u202c", "bidi gnp.exe"),
        ("zero\u200bwidth\ufeff", "zerowidth"),
        ("  padded  ", "padded"),
        ("see https://evil.example/login", "see https:\u200b//evil.example/login"),
        ("see HTTP://evil.example", "see HTTP:\u200b//evil.example"),
        ("see www.evil.example", "see www\u200b.evil.example"),
        ("cost $x^2$", r"cost \$x^2\$"),
        ("ok" + "".join(chr(0xE0000 + ord(c)) for c in "hidden"), "ok"),
        ("a\u061cb\u3164c\ufe0f\U000e0100d\u034fe\u180ef", "abcdef"),
    ],
)
def test_escape_neutralizes_untrusted_text(text: str, expected: str) -> None:
    assert escape(text) == expected


def test_escape_truncates_huge_messages() -> None:
    escaped = escape("x" * 5000)
    assert len(escaped) == 301
    assert escaped.endswith("\u2026")


def test_malicious_commit_cannot_inject_structure() -> None:
    notes = EN.notes(
        release(commit("ok\n\n## Fake section\n<iframe src=x>", scope="a](https://x)", n=1))
    )
    assert "\n## " not in notes
    assert re.search(r"(?<!\\)<", notes) is None
    assert "**a\\](https:\u200b//x):**" in notes
