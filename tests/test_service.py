from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from commit_changelog.models import RawCommit, Tag
from commit_changelog.parser import parse_commit
from commit_changelog.service import ChangelogService, UnknownTagError, bump_for, collect
from commit_changelog.versioning import Bump, SemVer


def sha(n: int) -> str:
    return f"{n:040x}"


def raw(n: int, message: str, parents: int = 1) -> RawCommit:
    return RawCommit(
        sha=sha(n), parents=tuple(sha(900 + i) for i in range(parents)), message=message
    )


def tag(name: str, n: int, date: str = "2026-01-01") -> Tag:
    version = SemVer.parse(name.removeprefix("v"))
    assert version is not None
    return Tag(name=name, version=version, sha=sha(n), date=date)


@dataclass
class FakeHistory:
    """In-memory ``HistorySource``: proves the service depends on the protocol only."""

    history: list[RawCommit]  # newest first, linear
    tag_list: list[Tag] = field(default_factory=list)

    def tags(self, prefix: str) -> list[Tag]:
        return [t for t in self.tag_list if t.name.startswith(prefix)]

    def commits(self, since: str | None, until: str = "HEAD") -> list[RawCommit]:
        shas = [c.sha for c in self.history]
        start = 0 if until == "HEAD" else shas.index(until)
        stop = shas.index(since) if since else len(shas)
        return self.history[start:stop]


def parsed(*messages: str) -> list[RawCommit]:
    return [raw(i + 1, m) for i, m in enumerate(messages)]


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ((), Bump.NONE),
        (("docs: x", "chore: y", "random"), Bump.NONE),
        (("fix: x",), Bump.PATCH),
        (("perf: x",), Bump.PATCH),
        (("revert: x",), Bump.PATCH),
        (("fix: x", "feat: y"), Bump.MINOR),
        (("feat: y", "refactor!: z"), Bump.MAJOR),
        (("docs: x\n\nBREAKING CHANGE: moved",), Bump.MAJOR),
    ],
)
def test_bump_for(messages: tuple[str, ...], expected: Bump) -> None:
    commits = [c for c in (parse_commit(r) for r in parsed(*messages)) if c is not None]
    assert bump_for(commits) is expected


def test_collect_counts_skipped_but_not_merges() -> None:
    raws = [raw(1, "feat: a"), raw(2, "Merge branch 'x'", parents=2), raw(3, "oops")]
    commits, skipped = collect(raws)
    assert [c.description for c in commits] == ["a"]
    assert skipped == 1


def test_revert_inside_the_range_cancels_both() -> None:
    raws = [raw(2, f'Revert "feat: a"\n\nThis reverts commit {sha(1)}.'), raw(1, "feat: a")]
    commits, _ = collect(raws)
    assert commits == []


def test_revert_with_abbreviated_sha_cancels() -> None:
    raws = [raw(2, f"revert: undo\n\nThis reverts commit {sha(1)[:10]}."), raw(1, "feat: a")]
    assert collect(raws)[0] == []


def test_revert_of_older_release_is_kept() -> None:
    raws = [raw(5, f'Revert "feat: a"\n\nThis reverts commit {sha(1)}.')]
    commits, _ = collect(raws)
    assert [c.type for c in commits] == ["revert"]


def test_revert_of_a_revert_restores_the_original() -> None:
    raws = [
        raw(3, f'Revert "Revert "feat: a""\n\nThis reverts commit {sha(2)}.'),
        raw(2, f'Revert "feat: a"\n\nThis reverts commit {sha(1)}.'),
        raw(1, "feat: a"),
    ]
    commits, _ = collect(raws)
    assert [c.description for c in commits] == ["a"]


def test_revert_of_non_conventional_commit_in_range_cancels() -> None:
    raws = [raw(2, f'Revert "wip"\n\nThis reverts commit {sha(1)}.'), raw(1, "wip")]
    commits, skipped = collect(raws)
    assert commits == []
    assert skipped == 1


def history() -> FakeHistory:
    return FakeHistory(
        history=[
            raw(6, "fix: after rc"),
            raw(5, "feat: two"),
            raw(4, "docs: readme"),
            raw(3, "fix: one"),
            raw(2, "feat: first feature"),
            raw(1, "chore: init"),
        ],
        tag_list=[tag("v0.1.0", 2, "2026-01-02"), tag("v0.2.0-rc.1", 5, "2026-01-05")],
    )


def test_unreleased_since_latest_tag() -> None:
    release = ChangelogService(history()).unreleased()
    assert release.version is None
    assert release.date is None
    assert [c.description for c in release.commits] == ["after rc"]


def test_releases_newest_first_with_unreleased_on_top() -> None:
    releases = ChangelogService(history()).releases()
    assert [r.version for r in releases] == [None, "0.2.0-rc.1", "0.1.0"]
    assert releases[1].date == "2026-01-05"
    assert [c.description for c in releases[1].commits] == ["two", "readme", "one"]
    assert [c.description for c in releases[2].commits] == ["first feature", "init"]


def test_release_for_tag() -> None:
    release = ChangelogService(history()).release_for_tag("v0.1.0")
    assert release.version == "0.1.0"


def test_release_for_unknown_tag() -> None:
    with pytest.raises(UnknownTagError, match=r"v9\.9\.9"):
        ChangelogService(history()).release_for_tag("v9.9.9")


def test_plan_counts_everything_since_the_last_stable_release() -> None:
    plan = ChangelogService(history()).plan()
    assert plan.current == SemVer(0, 2, 0, ("rc", "1"))
    assert plan.bump is Bump.MINOR
    assert str(plan.next) == "0.2.0"


def test_plan_next_prerelease() -> None:
    plan = ChangelogService(history()).plan(pre="rc")
    assert str(plan.next) == "0.2.0-rc.2"


def test_plan_without_tags() -> None:
    plan = ChangelogService(FakeHistory(history=[raw(1, "fix: a")])).plan()
    assert plan.current is None
    assert str(plan.next) == "0.0.1"


def test_plan_nothing_to_release() -> None:
    source = FakeHistory(
        history=[raw(2, "docs: a"), raw(1, "feat: x")], tag_list=[tag("v1.0.0", 1)]
    )
    plan = ChangelogService(source).plan()
    assert plan.bump is Bump.NONE
    assert str(plan.next) == "1.0.0"


def test_custom_prefix() -> None:
    source = FakeHistory(
        history=[raw(2, "feat: b"), raw(1, "feat: a")], tag_list=[tag("v1.0.0", 1)]
    )
    assert ChangelogService(source, prefix="api-v").releases()[0].version is None
    assert len(ChangelogService(source, prefix="api-v").releases()) == 1
