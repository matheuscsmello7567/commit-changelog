# Changelog

All notable changes to this project are documented in this file.
It is generated from [Conventional Commits](https://www.conventionalcommits.org/) by commit-changelog: do not edit it by hand.

## 0.1.0 - 2026-12-13

### Features

- **action:** composite GitHub Action with version and notes outputs (`f13d727`)
- **cli:** next, notes and changelog commands with --check for CI (`470b29e`)
- **render:** Markdown notes and CHANGELOG in English and Portuguese (`f287234`)
- **service:** group history into releases and plan the next version (`7d5ce3b`)
- **git:** read tags and commits through git without a shell (`0b68d25`)
- **parser:** parse Conventional Commits, reverts and breaking footers (`625f550`)
- **versioning:** SemVer parsing, precedence and next-version rules (`482e2f7`)

### Bug fixes

- **cli:** \--check ignores commit SHAs and .git is refused in any case (`498e16b`)
- **cli:** write --output without following symbolic links (`8983bce`)
- **action:** never import Python modules from the workspace (`8dada3f`)
- **versioning:** reject absurdly long versions instead of crashing (`f966cda`)
- **render:** neutralize bare URLs, math and more hidden characters (`6bd8aa1`)
- **git:** never run a git found in the current directory or fetch objects (`e7fca28`)
