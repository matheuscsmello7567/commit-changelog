"""``python -m commit_changelog``: same as the ``commit-changelog`` command."""

import sys

from commit_changelog.cli import main

if __name__ == "__main__":
    sys.exit(main())
