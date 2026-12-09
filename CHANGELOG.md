# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Two example clips, `car_turn.mp4` and `fox_walk.mp4` (AI-generated, container metadata removed), with side-by-side before/after videos, GIFs and strips of the removed frames (`scripts/make_compare.py`); both are at the top of the README and in the evaluation table.
- `scripts/check_cuts.py`: measures how much each removed and kept frame differs from its predecessor, to judge cuts without a ground truth.

### Changed
- **License changed from MIT to Apache-2.0.** `LICENSE` now carries the unmodified Apache-2.0 text, `NOTICE` names the author, and `TRADEMARKS.md` states that the name and the logo are marks of the author (Apache-2.0 section 6 grants no trademark rights). README, CITATION.cff, pyproject.toml and CONTRIBUTING.md (contributions under Apache-2.0, inbound = outbound) follow.
- Contact goes through GitHub only: questions and bug reports via [GitHub Issues](https://github.com/GameOwerMedia/duplikay-app/issues), security reports via [private security advisories](https://github.com/GameOwerMedia/duplikay-app/security/advisories/new). No email address is listed.

## [0.2.0] - 2026-12-09

First public release.

### Added
- `duplikay` command and `process_video()` API: decode, remove near-duplicate frames (pHash pre-filter plus SSIM against the last kept frames), re-encode at the source frame rate.
- Optional ffmpeg `mpdecimate` pre-pass.
- Optional HTTP API (`duplikay-web`, extra `[web]`).
- Three example clips, evaluation and preview scripts, tests and CI on Ubuntu, Windows and macOS.

### Changed
- The configurable thresholds are now applied: earlier prototypes ignored the hash threshold argument.
- Output keeps odd frame sizes working by padding to even dimensions.

