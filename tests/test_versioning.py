from __future__ import annotations

import pytest

from commit_changelog.versioning import Bump, SemVer, next_version


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.2.3", SemVer(1, 2, 3)),
        ("0.0.0", SemVer(0, 0, 0)),
        ("1.0.0-rc.1", SemVer(1, 0, 0, ("rc", "1"))),
        ("2.0.0-alpha.beta-2", SemVer(2, 0, 0, ("alpha", "beta-2"))),
        ("1.0.0+build.7", SemVer(1, 0, 0)),
    ],
)
def test_parse_valid(text: str, expected: SemVer) -> None:
    assert SemVer.parse(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "1", "1.2", "01.2.3", "1.02.3", "1.2.3-", "1.2.3-01", "v1.2.3", "1.2.3 ", "a.b.c"],
)
def test_parse_invalid(text: str) -> None:
    assert SemVer.parse(text) is None


def test_str_round_trip() -> None:
    assert str(SemVer(1, 2, 3)) == "1.2.3"
    assert str(SemVer(1, 2, 3, ("rc", "2"))) == "1.2.3-rc.2"


def test_ordering_follows_semver_precedence() -> None:
    ordered = [
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-alpha.beta",
        "1.0.0-beta",
        "1.0.0-beta.2",
        "1.0.0-beta.11",
        "1.0.0-rc.1",
        "1.0.0",
        "1.0.1",
        "1.1.0",
        "2.0.0",
    ]
    versions = [SemVer.parse(v) for v in ordered]
    assert all(v is not None for v in versions)
    parsed = [v for v in versions if v is not None]
    shuffled = parsed[1::2] + parsed[0::2]
    assert sorted(shuffled) == parsed


def test_bump_order() -> None:
    assert max(Bump.NONE, Bump.PATCH, Bump.MAJOR, Bump.MINOR) is Bump.MAJOR


@pytest.mark.parametrize(
    ("current", "bump", "expected"),
    [
        ("1.2.3", Bump.PATCH, "1.2.4"),
        ("1.2.3", Bump.MINOR, "1.3.0"),
        ("1.2.3", Bump.MAJOR, "2.0.0"),
        ("1.2.3", Bump.NONE, "1.2.3"),
        # 0.x: a breaking change only bumps the minor (SemVer item 4).
        ("0.4.1", Bump.MAJOR, "0.5.0"),
        ("0.4.1", Bump.MINOR, "0.5.0"),
        ("0.4.1", Bump.PATCH, "0.4.2"),
        # No tag yet.
        ("0.0.0", Bump.MINOR, "0.1.0"),
        ("0.0.0", Bump.PATCH, "0.0.1"),
    ],
)
def test_next_stable(current: str, bump: Bump, expected: str) -> None:
    base = SemVer.parse(current)
    assert base is not None
    assert str(next_version(base, None, bump)) == expected


def test_stable_after_prerelease_promotes_it() -> None:
    stable = SemVer(1, 2, 3)
    latest = SemVer(1, 3, 0, ("rc", "2"))
    assert str(next_version(stable, latest, Bump.MINOR)) == "1.3.0"


def test_first_prerelease() -> None:
    assert str(next_version(SemVer(1, 2, 3), None, Bump.MINOR, pre="rc")) == "1.3.0-rc.1"


def test_next_prerelease_increments_counter() -> None:
    latest = SemVer(1, 3, 0, ("rc", "1"))
    assert str(next_version(SemVer(1, 2, 3), latest, Bump.PATCH, pre="rc")) == "1.3.0-rc.2"


def test_prerelease_with_other_label_restarts_counter() -> None:
    latest = SemVer(1, 3, 0, ("beta", "4"))
    assert str(next_version(SemVer(1, 2, 3), latest, Bump.MINOR, pre="rc")) == "1.3.0-rc.1"


def test_prerelease_on_older_base_restarts() -> None:
    latest = SemVer(1, 3, 0, ("rc", "3"))
    assert str(next_version(SemVer(1, 2, 3), latest, Bump.MAJOR, pre="rc")) == "2.0.0-rc.1"


def test_prerelease_without_numeric_counter_starts_at_one() -> None:
    latest = SemVer(1, 3, 0, ("rc",))
    assert str(next_version(SemVer(1, 2, 3), latest, Bump.MINOR, pre="rc")) == "1.3.0-rc.1"


def test_prerelease_with_nothing_to_release_keeps_current() -> None:
    assert str(next_version(SemVer(1, 2, 3), None, Bump.NONE, pre="rc")) == "1.2.3"


@pytest.mark.parametrize("label", ["", "rc.1", "r c", "-", "ü"])
def test_invalid_prerelease_label(label: str) -> None:
    with pytest.raises(ValueError, match="pre-release"):
        next_version(SemVer(1, 0, 0), None, Bump.PATCH, pre=label)


def test_stable_never_goes_below_a_tagged_prerelease() -> None:
    latest = SemVer(2, 0, 0, ("rc", "1"))
    assert str(next_version(SemVer(1, 2, 3), latest, Bump.PATCH)) == "2.0.0"


def test_nothing_to_release_returns_latest_tag() -> None:
    latest = SemVer(1, 3, 0, ("rc", "1"))
    assert next_version(SemVer(1, 2, 3), latest, Bump.NONE) == latest


def test_comparison_operators() -> None:
    low, high = SemVer(1, 0, 0, ("rc", "1")), SemVer(1, 0, 0)
    assert low < high
    assert low <= high
    assert high > low
    assert high >= low
    assert high.core == high
    assert not high.is_prerelease


def test_absurdly_long_versions_are_rejected_not_crashing() -> None:
    assert SemVer.parse("1" * 5000 + ".0.0") is None
    assert SemVer.parse("1.0.0-" + "1" * 5000) is None
