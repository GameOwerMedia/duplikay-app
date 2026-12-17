# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `--mode retime` (also `DedupOptions(mode="retime")` and `POST /dedup?mode=retime`): when a confident periodic stutter pattern (confidence >= 0.8) is detected, removes duplicates and redistributes the kept frames evenly across each scene's original frame count using ffmpeg `minterpolate` (`mi_mode=mci`), segmented at detected hard scene cuts so frames are never interpolated across a cut boundary, while preserving the exact input frame count, frame rate, duration and audio. When no confident periodic pattern is detected, falls back explicitly to `interpolate` and reports `effective_mode`, `retimed`, `stutter_confidence` and `fallback_reason` in `DedupResult` / `--json` (and `X-Mode`, `X-Effective-Mode`, `X-Retimed`, `X-Fallback-Reason` HTTP headers). Covered by `tests/test_retime.py` and `tests/test_web.py`.
- Audio in `interpolate` and `blend`: every audio stream of the input is copied into the output without re-encoding (`-c:a copy`), in sync because the video keeps the input's frame count, frame rate and duration. If MP4 cannot hold the source codec, it is re-encoded to AAC. `remove` still drops the audio, because its output is shorter. The result reports `audio` (`none`, `copied`, `reencoded` or `dropped`).
- Scene-cut detection: a kept frame whose greyscale histogram differs from the previous frame by at least `--cut-threshold` (default 0.4, `DedupOptions(cut_threshold=...)`) starts a new scene. `interpolate` and `blend` never interpolate or blend across a cut; such slots repeat the nearest real frame of their own scene. `--no-scene-cuts` (`scene_cuts=False`) turns this off. The result reports `scene_cuts` and `slots_at_cuts`.
- `--analyze-only`, the `analyze()` function and `POST /analyze` in the HTTP API: report duplicate frames (0-based indices and count), a periodic stutter pattern (period, offsets inside the cycle, confidence) and scene cuts without rendering a video; `--json` prints the full report.
- `scan_frames()` in `duplikay.similarity` finds duplicates and cuts in one pass; `find_duplicates()` uses it and returns the same frames as before.
- Tests generate clips with an AAC tone and with a hard cut that has duplicates on both sides of it.
- `--mode remove|interpolate|blend` (also `DedupOptions(mode=...)` and the `mode` query parameter of the HTTP API). `remove` is the default and keeps the previous behaviour. `interpolate` replaces each duplicate with a motion-interpolated frame (ffmpeg `minterpolate`, mi_mode=mci) and `blend` with a cross-fade of its kept neighbours; both keep the input frame count, frame rate and duration exactly. The result reports `mode` and `frames_filled`.
- `examples/compare-modes-ai_dup_small.mp4`, a 2x2 comparison of the original and the three modes, plus a 0.25x version with frame counters and marked duplicate or synthesized slots (`compare-modes-ai_dup_small-slow.mp4`) and a still strip of one duplicate run with an amplified difference column (`compare-modes-strip.png`), made by `scripts/make_modes.py`.
- Two example clips, `car_turn.mp4` and `fox_walk.mp4` (AI-generated, container metadata removed), with side-by-side before/after videos, GIFs and strips of the removed frames (`scripts/make_compare.py`); both are at the top of the README and in the evaluation table.
- `scripts/check_cuts.py`: measures how much each removed and kept frame differs from its predecessor, to judge cuts without a ground truth.

### Changed
- The example clips and preview images were regenerated (re-encoded from the previous files, container metadata removed). Their content and the frame counts DupliKay reports for them are unchanged.
- The test for the slow-motion test pattern no longer requires that the conservative settings keep all 60 frames exactly; it checks that they keep at least 90% of them and clearly more than the default settings. The decoded frames differ slightly between ffmpeg builds, and on macOS the exact check failed.
- Timing note in the README no longer names the machine type.
- **License changed from MIT to Apache-2.0.** `LICENSE` now carries the unmodified Apache-2.0 text, `NOTICE` names the author, and `TRADEMARKS.md` states that the name and the logo are marks of the author (Apache-2.0 section 6 grants no trademark rights). README, CITATION.cff, pyproject.toml and CONTRIBUTING.md (contributions under Apache-2.0, inbound = outbound) follow.
- Contact goes through GitHub only: questions and bug reports via [GitHub Issues](https://github.com/GameOwerMedia/duplikay-app/issues), security reports via [private security advisories](https://github.com/GameOwerMedia/duplikay-app/security/advisories/new). No email address is listed.

## [0.2.0] - 2026-12-09

Initial release.

### Added
- `duplikay` command and `process_video()` API: decode, remove near-duplicate frames (pHash pre-filter plus SSIM against the last kept frames), re-encode at the source frame rate.
- Optional ffmpeg `mpdecimate` pre-pass.
- Optional HTTP API (`duplikay-web`, extra `[web]`).
- Three example clips, evaluation and preview scripts, tests and CI on Ubuntu, Windows and macOS.

### Changed
- The configurable thresholds are now applied: earlier prototypes ignored the hash threshold argument.
- Output keeps odd frame sizes working by padding to even dimensions.

