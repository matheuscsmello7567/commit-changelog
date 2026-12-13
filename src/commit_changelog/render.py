"""Render releases as Markdown, in English or Portuguese.

Commit messages are untrusted: anyone who can open a pull request writes them, and the
output lands in a CHANGELOG and in GitHub release notes. ``escape`` makes every message
plain text: no HTML, no links or images (not even bare URLs), no emphasis or math, no
new headings or list items, no @mentions that would notify people, and no invisible or
bidirectional characters that could make the text read differently from what it is.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from commit_changelog.models import ConventionalCommit
from commit_changelog.service import Release

_MAX_CHARS = 300
_ZWSP = chr(0x200B)
_LINE_BREAKS = re.compile(r"[\t\n\r\v\f]+")
# Control, format (zero-width, bidi, tag characters), private-use, surrogate and
# line/paragraph separator categories, plus visible-but-blank fillers and selectors.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs", "Zl", "Zp"})
_HIDDEN_RANGES = (
    (0x034F, 0x034F),  # combining grapheme joiner
    (0x115F, 0x1160),  # Hangul fillers
    (0x180E, 0x180E),  # Mongolian vowel separator
    (0x3164, 0x3164),  # Hangul filler
    (0xFE00, 0xFE0F),  # variation selectors
    (0xFFA0, 0xFFA0),  # halfwidth Hangul filler
    (0xE0100, 0xE01EF),  # variation selectors supplement
)
_MARKDOWN = re.compile(r"([\\`*_\[\]<>&|~!#$])")
_LEADING_BULLET = re.compile(r"^([-+])")
_LEADING_ORDERED = re.compile(r"^(\d+)([.)])")
_URL_SCHEME = re.compile(r"://")
_WWW = re.compile(r"\b(www)\.", re.IGNORECASE)
_SECTION_TYPES = ("feat", "fix", "perf", "revert")


def _visible(char: str) -> bool:
    if unicodedata.category(char) in _HIDDEN_CATEGORIES:
        return False
    code = ord(char)
    return not any(low <= code <= high for low, high in _HIDDEN_RANGES)


def escape(text: str) -> str:
    """Turn an untrusted commit message fragment into inert, single-line Markdown text."""
    text = "".join(filter(_visible, _LINE_BREAKS.sub(" ", text))).strip()
    if len(text) > _MAX_CHARS:
        text = text[:_MAX_CHARS] + "…"
    text = _MARKDOWN.sub(r"\\\1", text)
    text = _LEADING_BULLET.sub(r"\\\1", text)
    text = _LEADING_ORDERED.sub(r"\1\\\2", text)
    # A zero-width space keeps GitHub from turning "@name" into a notification and bare
    # URLs ("https://...", "www....") into clickable links.
    text = _URL_SCHEME.sub(":" + _ZWSP + "//", text)
    text = _WWW.sub(r"\1" + _ZWSP + ".", text)
    return text.replace("@", "@" + _ZWSP)


@dataclass(frozen=True)
class Locale:
    intro: str
    unreleased: str
    empty: str
    breaking: str
    sections: dict[str, str]


LOCALES = {
    "en": Locale(
        intro=(
            "All notable changes to this project are documented in this file.\n"
            "It is generated from [Conventional Commits](https://www.conventionalcommits.org/)"
            " by commit-changelog: do not edit it by hand."
        ),
        unreleased="Unreleased",
        empty="_No notable changes._",
        breaking="Breaking changes",
        sections={
            "feat": "Features",
            "fix": "Bug fixes",
            "perf": "Performance",
            "revert": "Reverts",
        },
    ),
    "pt": Locale(
        intro=(
            "Todas as mudanças relevantes deste projeto ficam registradas neste arquivo.\n"
            "Ele é gerado a partir de [Conventional Commits](https://www.conventionalcommits.org/)"
            " pelo commit-changelog: não edite à mão."
        ),
        unreleased="Não lançado",
        empty="_Sem mudanças relevantes._",
        breaking="Mudanças incompatíveis",
        sections={
            "feat": "Novidades",
            "fix": "Correções",
            "perf": "Desempenho",
            "revert": "Reversões",
        },
    ),
}


def _item(commit: ConventionalCommit, text: str) -> str:
    scope = f"**{escape(commit.scope)}:** " if commit.scope else ""
    return f"- {scope}{escape(text)} (`{commit.sha[:7]}`)"


class MarkdownRenderer:
    def __init__(self, locale: Locale) -> None:
        self._locale = locale

    def _sections(self, release: Release) -> list[tuple[str, list[str]]]:
        breaking = [
            _item(c, note)
            for c in release.commits
            if c.breaking
            for note in (c.breaking_notes or (c.description,))
        ]
        sections = [(self._locale.breaking, breaking)]
        for type_ in _SECTION_TYPES:
            items = [_item(c, c.description) for c in release.commits if c.type == type_]
            sections.append((self._locale.sections[type_], items))
        return [(title, items) for title, items in sections if items]

    def notes(self, release: Release) -> str:
        """Release notes body: one ``###`` section per kind of change."""
        sections = self._sections(release)
        if not sections:
            return self._locale.empty + "\n"
        return "\n".join(f"### {title}\n\n" + "\n".join(items) + "\n" for title, items in sections)

    def changelog(self, releases: list[Release]) -> str:
        """The whole CHANGELOG.md: unreleased work (when there is any), then each release."""
        parts = [f"# Changelog\n\n{self._locale.intro}\n"]
        for release in releases:
            if release.version is None:
                if not self._sections(release):
                    continue
                heading = self._locale.unreleased
            else:
                heading = f"{release.version} - {release.date}"
            parts.append(f"## {heading}\n\n{self.notes(release)}")
        return "\n".join(parts)
