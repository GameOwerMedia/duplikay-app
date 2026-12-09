# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.2.0] - 2026-12-09

First public release.

### Added
- `duplikay` command and `process_video()` API: decode, remove near-duplicate frames (pHash pre-filter plus SSIM against the last kept frames), re-encode at the source frame rate.
- Optional ffmpeg `mpdecimate` pre-pass.
- Optional HTTP API (`duplikay-web`, extra `[web]`).
- Example AI-generated clip, figure script, tests and CI on Ubuntu, Windows and macOS.

### Changed
- The configurable thresholds are now applied: earlier prototypes ignored the hash threshold argument.
- Output keeps odd frame sizes working by padding to even dimensions.
