"""Render docs/demo.gif from the real output of commit-changelog.

Run from the repository root:

    uv run --with "pillow>=11" python docs/make_demo.py

It builds a throwaway git repository with a few commits, then runs
``commit_changelog.cli.main`` on it, so the GIF cannot drift from the actual behavior.
Pillow is needed only here, never at runtime.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from commit_changelog.cli import main

OUTPUT = Path(__file__).with_name("demo.gif")
WIDTH, PADDING, LINE_HEIGHT, FONT_SIZE, MAX_LINES = 900, 18, 24, 17, 16
BACKGROUND = (24, 26, 33)
TEXT, PROMPT, DIM, HEADING = (220, 223, 228), (110, 170, 240), (140, 146, 160), (120, 200, 120)

HISTORY = [
    ("feat: user login", "v1.0.0"),
    ("fix(api): retry on network timeout", None),
    ("feat(ui): dark mode", None),
    ("docs: fix typo in README", None),
    ("Merge branch 'dark-mode'", None),  # plain commit with a merge-like subject
    ("refactor(config)!: read settings from pyproject.toml", None),
]

Segment = tuple[str, tuple[int, int, int]]


def git(repo: Path, *args: str, stamp: int = 0) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Demo",
        "GIT_AUTHOR_EMAIL": "demo@example.invalid",
        "GIT_COMMITTER_NAME": "Demo",
        "GIT_COMMITTER_EMAIL": "demo@example.invalid",
        "GIT_AUTHOR_DATE": f"{1767225600 + stamp * 86400} +0000",
        "GIT_COMMITTER_DATE": f"{1767225600 + stamp * 86400} +0000",
    }
    result = subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    )
    return result.stdout


def run_cli(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        main(list(argv))
    return out.getvalue()


def _font() -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"):
        with contextlib.suppress(OSError):
            return ImageFont.truetype(candidate, FONT_SIZE)
    return ImageFont.load_default()


FONT = _font()


def styled(text: str) -> list[list[Segment]]:
    lines: list[list[Segment]] = []
    for line in text.rstrip("\n").split("\n"):
        color = HEADING if line.startswith("#") else TEXT
        lines.append([(line, color)])
    return lines


def draw(screen: list[list[Segment]]) -> Image.Image:
    image = Image.new("RGB", (WIDTH, PADDING * 2 + LINE_HEIGHT * MAX_LINES), BACKGROUND)
    pen = ImageDraw.Draw(image)
    for row, line in enumerate(screen[-MAX_LINES:]):
        x = PADDING
        for text, color in line:
            pen.text((x, PADDING + row * LINE_HEIGHT), text, font=FONT, fill=color)
            x += int(pen.textlength(text, font=FONT))
    return image


def build(repo: Path) -> tuple[list[Image.Image], list[int]]:
    frames: list[Image.Image] = []
    durations: list[int] = []
    screen: list[list[Segment]] = []

    def show(ms: int) -> None:
        frames.append(draw(screen))
        durations.append(ms)

    def command(text: str) -> None:
        for end in range(0, len(text) + 1, 3):
            screen.append([("$ ", PROMPT), (text[:end], TEXT)])
            show(40)
            screen.pop()
        screen.append([("$ ", PROMPT), (text, TEXT)])
        show(300)

    log = git(repo, "log", "--format=%h %s%d", "--decorate=short")
    command("git log --oneline")
    screen.extend([[(line, DIM)] for line in log.rstrip("\n").split("\n")])
    show(2600)

    command("commit-changelog next")
    screen.extend(styled(run_cli("next", "--repo", str(repo))))
    show(1800)

    screen.clear()
    command("commit-changelog notes --lang pt")
    screen.extend(styled(run_cli("notes", "--repo", str(repo), "--lang", "pt")))
    show(5000)
    return frames, durations


def main_demo() -> None:
    with tempfile.TemporaryDirectory() as workspace:
        repo = Path(workspace) / "app"
        repo.mkdir()
        git(repo, "init", "--quiet", "--initial-branch=main")
        for day, (message, tag) in enumerate(HISTORY, start=1):
            git(repo, "commit", "--quiet", "--allow-empty", "-m", message, stamp=day)
            if tag:
                git(repo, "tag", tag)
        frames, durations = build(repo)
    frames[0].save(
        OUTPUT, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True
    )
    print(f"wrote {OUTPUT} ({len(frames)} frames)", file=sys.stderr)


if __name__ == "__main__":
    main_demo()
