<p align="center"><img src="assets/banner.svg" alt="DupliKay" width="100%"></p>

<p align="center">
  <a href="LICENSE"><img alt="License: Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-blue.svg"></a>
  <a href="https://github.com/GameOwerMedia/duplikay-app/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/GameOwerMedia/duplikay-app/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.10-3.13" src="https://img.shields.io/badge/python-3.10--3.13-informational">
</p>

DupliKay finds repeated and frozen frames in a video clip, deletes them and re-encodes the rest at the original frame rate and resolution.

## Before and after

Two AI-generated clips from the author's own work, cleaned with the default settings. Left: the original, with every frame DupliKay removes outlined in red. Right: the result. Both sides play at 24 fps, so the cleaned clip is shorter and runs ahead.

| A car taking a turn | A walking fox |
|---|---|
| <img src="assets/compare-car_turn.gif" alt="Car clip: original with removed frames outlined in red, next to the cleaned clip" width="100%"> | <img src="assets/compare-fox_walk.gif" alt="Fox clip: original with removed frames outlined in red, next to the cleaned clip" width="100%"> |
| 129 → 105 frames, 24 removed | 129 → 96 frames, 33 removed |
| [full video, 0.6 MB](examples/compare-car_turn.mp4) | [full video, 0.5 MB](examples/compare-fox_walk.mp4) |

What was removed, frame by frame (the removed frame, its predecessor, and their difference amplified 12 times; a repeat shows up as an almost black difference):

<p align="center"><img src="assets/removed-car_turn.png" alt="Four removed frames of the car clip with their predecessors and the amplified difference" width="100%"></p>
<p align="center"><img src="assets/removed-fox_walk.png" alt="Four removed frames of the fox clip with their predecessors and the amplified difference" width="100%"></p>

In both clips every removed frame differs from its predecessor in at most 0.2% of the pixels by more than 32 grey levels. In the car clip the real motion is far larger: every kept frame changes at least 6.5% of its pixels. In the fox clip the motion is slow, so a few kept frames are nearly static as well (frames 78, 86 and 104 change 0.2-0.3%) and may be repeats that were missed. More in [Evaluation](#evaluation).

## Abstract

Clips from video generators and frame-interpolation tools often contain repeated frames: a frame shown twice, a short freeze, or an A-B-A flicker. Because the repeats are re-encoded, they are rarely bit-exact, so ffmpeg's `mpdecimate` filter alone often misses them. DupliKay decodes the clip to still frames, marks a frame as a duplicate when its perceptual hash is close to a recently kept frame **and** their structural similarity (SSIM) is above a strict threshold, and rebuilds the clip from the frames that remain. On the bundled AI-generated example (129 frames, every fourth frame repeated) it removes exactly the 32 repeats and keeps every frame with real motion. It fails on near-static footage with tiny motion (see [Evaluation](#evaluation)).

## Contents

- [Before and after](#before-and-after)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Usage](#usage)
- [Evaluation](#evaluation)
- [Limitations](#limitations)
- [Related work](#related-work)
- [Development](#development)
- [Roadmap](#roadmap) · [Citation](#citation) · [License](#license)

## Quick start

Requirements: Python 3.10 or newer, and [FFmpeg](https://ffmpeg.org/download.html) (`ffmpeg` and `ffprobe` on `PATH`).

```sh
git clone https://github.com/GameOwerMedia/duplikay-app.git
cd duplikay-app
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -e .

duplikay examples/ai_dup_small.mp4 -o example_dedup.mp4
```

Output:

```text
input   .../examples/ai_dup_small.mp4
output  .../example_dedup.mp4
fps     24
frames  129 -> 97 (32 removed, 24.8%)
length  5.38s -> 4.04s
audio   none
```

To see what DupliKay would do without writing a video, add `--analyze-only` (see [Diagnosis without rendering](#diagnosis-without-rendering)).

## How it works

<p align="center"><img src="assets/pipeline.svg" alt="Pipeline: ffprobe, decode with mpdecimate, near-duplicate test, renumber, encode" width="100%"></p>

1. **Probe.** `ffprobe` reads the frame rate and counts the frames of the first video stream.
2. **Decode.** `ffmpeg` writes every frame as a PNG into a temporary folder. The optional `mpdecimate` filter drops bit-exact repeats on the way, which is cheap.
3. **Near-duplicate test.** Frames are visited in order. Each one is compared with the last `history` frames that were kept (default 2):
   - pHash Hamming distance at most `hash_threshold` (default 6), a cheap filter that rejects clearly different frames; then
   - SSIM at least `ssim_threshold` (default 0.99), computed on a greyscale copy scaled to at most 512 px on the long side.

   A frame that passes both tests against any of those frames is deleted. Comparing with two kept frames instead of one also removes A-B-A flicker.
4. **Renumber.** The kept frames are renamed into a gap-free sequence.
5. **Encode.** `ffmpeg` encodes them with libx264 (CRF 18 by default, `yuv420p`, dimensions padded to even numbers if needed) at the source frame rate.

The output is therefore shorter than the input by exactly the number of removed frames. In this default `remove` mode audio is not copied, because it would no longer be in sync; `interpolate`, `blend` and `retime` keep it (see below).

### Keeping the length: filling the removed slots

By default DupliKay removes the duplicate frames (mode `remove`). Three length-preserving modes keep the input frame count, frame rate, duration and audio:

- **interpolate** replaces each removed frame in its slot with a motion-interpolated frame built from the nearest kept neighbours before and after it (ffmpeg `minterpolate`, `mi_mode=mci`). For a gap of *g* removed frames it asks for exactly *g* in-between frames, so the count is exact.
- **blend** puts a linear cross-fade of the two neighbouring kept frames in each removed slot (Pillow `Image.blend`).
- **retime** targets periodic stutter (such as one repeated frame every 4 frames). When a confident periodic stutter pattern (confidence >= 0.8) is detected, it removes the duplicates within each scene and redistributes the kept frames evenly across that scene's original frame count using ffmpeg `minterpolate` (`mi_mode=mci`), giving a uniform cadence. When no confident periodic pattern is found (confidence < 0.8, irregular duplicates or no duplicates), `retime` falls back explicitly to `interpolate` and records `effective_mode="interpolate"`, `retimed=False`, `stutter_confidence` and `fallback_reason` in the result.

In all three modes the output has exactly the same number of frames as the input, at the same frame rate, so the duration stays the same. In `interpolate` and `blend`, duplicates after the last kept frame have no later neighbour and repeat the last kept frame. The mpdecimate pre-pass is skipped in all three modes, because it would drop frames before their slots or cadence could be rebuilt.

**Audio.** Because the frame count, frame rate and duration do not change, `interpolate`, `blend` and `retime` copy every audio stream of the input into the output without re-encoding (`-c:a copy`). The rendered video and the copied audio both start at zero and the video has the input's length, so they stay in sync. Only if the MP4 container cannot hold the source audio codec (for example PCM from a MOV file or Vorbis from a WebM file) is the audio re-encoded to AAC at 192 kbit/s; the result then reports `"audio": "reencoded"` instead of `"copied"`. A clip without audio stays silent (`"none"`). In `remove` mode the output is shorter than the soundtrack, so the audio is dropped (`"dropped"`).

**Scene cuts.** A clip with a hard cut must not get a frame that is half the old shot and half the new one. While it looks for duplicates, DupliKay also compares the greyscale histogram (64 bins, on the same downscaled copy used for SSIM) of every frame with the frame decoded before it. A total variation distance of at least `--cut-threshold` (default 0.4, on a scale from 0 = same to 1 = disjoint) marks the first frame of a new scene. On the bundled clips, which have no cuts, the largest distance between neighbouring frames is about 0.05. When the kept frames on both sides of a gap belong to different scenes, nothing is interpolated or blended across the cut: each slot repeats the nearest real frame of its own scene, which in practice is the last frame before the cut, because a duplicate belongs to the scene of the frame it repeats. Such a slot stays a visible repeat, which is the price of never mixing two shots. A duplicate is almost identical to a recent kept frame and a cut is very different from the frame before it, so no frame counts as both; a kept frame is only marked as a cut when it is not a duplicate. `--no-scene-cuts` turns the guard off. In `retime` mode, each scene between hard cuts is retimed as its own segment with its exact original frame count, so frames are never interpolated across a cut boundary. The `remove` mode does not need cut detection and does not run it. The result reports `scene_cuts` and `slots_at_cuts`.

The default stays `remove`: it is the behaviour of earlier versions, it never invents pixels, and interpolate is several times slower (it runs motion estimation for every gap). Use `interpolate`, `blend` or `retime` when the clip must keep its original length, for example to stay in sync with audio or with other clips on a timeline; pick `retime` for clips with a regular periodic stutter.

<p align="center"><img src="assets/example-ssim.svg" alt="SSIM of each frame of the example clip to the previous frame; the repeated frames are above 0.99 and are dropped" width="100%"></p>
<p align="center"><em>Figure: SSIM of each frame of <code>examples/ai_dup_small.mp4</code> to its predecessor. Red bars are the frames DupliKay drops with default settings. Regenerate with <code>python scripts/make_figure.py</code>.</em></p>

## Usage

### Command line

```text
duplikay INPUT [-o OUTPUT] [options]
```

| Option | Default | Meaning |
|---|---|---|
| `-o, --output` | `<input>_dedup.mp4` | Output file (always MP4/H.264) |
| `--hash-threshold N` | 6 | Max pHash Hamming distance for a pair to be checked with SSIM |
| `--ssim-threshold X` | 0.99 | Min SSIM for a pair to count as duplicate. Higher keeps more frames |
| `--history N` | 2 | Compare with this many previously kept frames |
| `--no-mpdecimate` | off | Skip ffmpeg's mpdecimate pre-pass |
| `--mode MODE` | `remove` | `remove`: drop duplicate frames, the output gets shorter and has no audio. `interpolate`: replace each duplicate with a motion-interpolated frame. `blend`: replace each duplicate with a blend of its kept neighbours. `retime`: redistribute kept frames evenly per scene when periodic stutter confidence >= 0.8 (falls back to `interpolate` otherwise). `interpolate`, `blend` and `retime` keep the input frame count, frame rate, duration and audio |
| `--cut-threshold X` | 0.4 | Histogram distance (0 to 1) to the previous frame that marks a hard scene cut. Lower finds more cuts |
| `--no-scene-cuts` | off | Do not detect scene cuts (`interpolate`, `blend` and `retime` may then mix two shots) |
| `--analyze-only` | off | Report duplicates, a periodic stutter pattern and scene cuts; write no video |
| `--crf N` | 18 | x264 quality (lower is better) |
| `--preset NAME` | medium | x264 speed preset |
| `--workdir DIR` | temp dir | Folder for intermediate frames |
| `--keep-workdir` | off | Keep the intermediate frames for inspection |
| `-y, --overwrite` | off | Replace an existing output file |
| `--json` | off | Print the result as JSON |

`python -m duplikay` works the same way. The exit code is 0 on success and 1 on any error (missing file, no FFmpeg, unreadable video). Set `DUPLIKAY_FFMPEG` / `DUPLIKAY_FFPROBE` to use executables that are not on `PATH`.

### Diagnosis without rendering

`--analyze-only` decodes the clip, runs the same duplicate test and the scene-cut test, and prints a report. It writes no video (`-o` is ignored) and skips the mpdecimate pre-pass, so the frame numbers match the input. Indices are 0-based.

```sh
duplikay examples/ai_dup_small.mp4 --analyze-only
```

```text
input       .../examples/ai_dup_small.mp4
frames      129 at 24 fps (5.38s), audio: no
duplicates  32 (24.8%), 0-based: 1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 65, 69, 73, 77, 81, 85, 89, 93, ... (8 more)
stutter     1 repeated frame every 4 frames (offset 1, confidence 1.00)
cuts        none
```

The stutter line looks for a fixed cadence in the duplicate positions: for each period *p* (2 up to a third of the clip) the positions inside a cycle (index mod *p*) that hold a duplicate in at least half of the cycles form the pattern, and the confidence is the overlap (intersection over union, 0 to 1) between the detected duplicates and that ideal pattern. The shortest period with the best overlap is reported, if it reaches 0.6 and covers at least 4 duplicates. With `--json` the report has the full lists: `frames`, `fps`, `duration`, `width`, `height`, `has_audio`, `duplicates`, `duplicate_count`, `duplicate_percent`, `frames_after_remove`, `cuts`, `cut_count`, `stutter` (`period`, `offsets`, `confidence`, `description`, or `null`) and the `settings` used.

### Python

```python
from duplikay import DedupOptions, analyze, process_video

result = process_video("clip.mp4", "clip_clean.mp4", DedupOptions(ssim_threshold=0.995))
print(result.frames_in, result.frames_out, result.reduction_percent)

same_length = process_video("clip.mp4", "clip_filled.mp4", DedupOptions(mode="interpolate"))
print(same_length.frames_in, same_length.frames_out, same_length.audio, same_length.scene_cuts)

retimed = process_video("clip.mp4", "clip_retimed.mp4", DedupOptions(mode="retime"))
print(retimed.effective_mode, retimed.retimed, retimed.fallback_reason)

report = analyze("clip.mp4")  # no video is written
print(report.duplicates, report.cuts, report.stutter)
```

### HTTP API (optional)

```sh
pip install -e ".[web]"
duplikay-web            # serves on http://localhost:7860, docs at /docs
curl -F "file=@clip.mp4" http://localhost:7860/dedup -o clip_dedup.mp4
```

`POST /dedup?mode=retime` (or `interpolate`, `blend`, or `remove`, the default) selects the mode. `POST /dedup` returns the cleaned MP4 with `X-Frames-In`, `X-Frames-Out`, `X-Mode`, `X-Effective-Mode`, `X-Retimed` and (on fallback) `X-Fallback-Reason` headers; `POST /analyze` takes the same upload and returns the `--analyze-only --json` report without rendering. `GET /health` is a liveness probe. The server listens on localhost only unless `DUPLIKAY_HOST` is set, `DUPLIKAY_PORT` changes the port, and uploads are capped at `DUPLIKAY_MAX_UPLOAD_MB` (default 500). It has no authentication; do not expose it to an untrusted network.

## Evaluation

Every clip in [`examples/`](examples/) was run with the default settings. Reproduce the table with `python scripts/evaluate.py examples/*.mp4` (times are wall-clock on a single consumer desktop, Python 3.11, FFmpeg 8.1; expect different numbers on other hardware).

| Clip | Size | Frames in | Frames out | Removed | Time | Cut wrongly |
|---|---|---|---|---|---|---|
| `car_turn.mp4` (AI-generated, a car taking a turn, 24 fps) | 5.6 MB | 129 | 105 | 24 (18.6%) | 11.3 s | 0 |
| `fox_walk.mp4` (AI-generated, a fox walking through a forest, 24 fps) | 5.9 MB | 129 | 96 | 33 (25.6%) | 12.3 s | 0 (3 near-static frames kept) |
| `ai_dup_small.mp4` (AI-generated, 1080p, 24 fps) | 4.6 MB | 129 | 97 | 32 (24.8%) | 10.0 s | 0 |
| `ai_dup_small_mpdecimated.mp4` (same shot, already cleaned by an earlier prototype) | 3.0 MB | 106 | 106 | 0 | 6.3 s | 0 |
| `testsrc_2s_720p30.mp4` (FFmpeg test pattern, slow localized motion) | 0.04 MB | 60 | 10 | 50 (83.3%) | 1.2 s | 50, visible motion lost (see below) |
| synthetic, 20 motion states each shown twice (generated by the tests) | n/a | 40 | 20 | 20 | n/a | 0 |
| synthetic, 30 distinct frames (generated by the tests) | n/a | 30 | 30 | 0 | n/a | 0 |

How "cut wrongly" was decided:

- **`car_turn.mp4` and `fox_walk.mp4`:** there is no ground truth for these clips, so the cuts were checked by measuring the change between neighbouring frames and by eye (see [Before and after](#before-and-after)). Car: removed frames change at most 0.09% of the pixels, kept frames at least 6.5%, so the split is unambiguous. Fox: removed frames change at most 0.2%, but three kept frames change only 0.18-0.32%, so DupliKay probably missed a few repeats there. The first four removed frames of each clip are shown above.
- **`ai_dup_small.mp4`:** the removed frames are exactly numbers 2, 6, 10, ..., 126, that is every fourth frame, and nothing else. Those frames score SSIM 0.993-0.998 against their predecessor, all other neighbouring pairs score 0.62-0.84, so the 32 repeats are unambiguous. The filmstrip below shows the first twelve frames.
- **`ai_dup_small_mpdecimated.mp4`:** contains no repeats (for every neighbouring pair, at least 0.9% of the pixels change by more than 32 levels), and nothing is removed.
- **`testsrc_2s_720p30.mp4`:** this is the failure case. The only motion is a counter and a thin colour bar that shifts a few pixels per frame, so neighbouring frames typically differ in under 0.1% of the pixels, and 58 of the 59 pairs score SSIM 0.99 or higher, as high as the real repeats of the AI clip. DupliKay removes 50 of 60 frames although the bar visibly moves (second filmstrip).

<p align="center"><img src="assets/filmstrip-ai_dup_small.png" alt="First 12 frames of the AI clip; frames 2, 6 and 10 are outlined in red and removed" width="100%"></p>
<p align="center"><em>Figure: <code>ai_dup_small.mp4</code>. Top row: the first 12 frames, removed ones outlined in red. Bottom row: what is kept.</em></p>

<p align="center"><img src="assets/preview-ai_dup_small.gif" alt="Original (left) and cleaned clip (right) side by side" width="60%"></p>
<p align="center"><em>Figure: original (left) and cleaned (right), first two seconds, both played at 24 fps. The cleaned clip contains the same motion without the stutter, so it runs slightly ahead.</em></p>

<p align="center"><img src="assets/filmstrip-testsrc_2s_720p30.png" alt="First 12 frames of the test pattern; ten are outlined in red although the colour bar moves" width="100%"></p>
<p align="center"><em>Figure: <code>testsrc_2s_720p30.mp4</code>, the failure case: the colour bar moves between frames, yet most frames are classed as duplicates.</em></p>

Frame-level SSIM and pHash cannot tell encoder noise on a repeated frame from a small genuine motion: in these clips the two overlap. If your footage has slow or small motion, run it with `--no-mpdecimate --ssim-threshold 0.999`, which keeps all 60 frames of the test pattern, and check the result by eye. On the AI clip the same setting removes nothing, because its repeats score at most 0.998.

Not measured: speed on other hardware, results on footage from specific generators other than the clip above, and perceptual quality of the re-encode beyond the CRF setting.

### The three modes side by side

The three modes only differ on the duplicate slots. In this clip every fourth frame is a repeat (32 of 129 frames); the other 97 frames are identical in all modes, so at full speed the filled clips look almost the same as the original and the gain is a smoother rhythm rather than a different picture. The difference is easiest to see slowed down or frame by frame:

- [examples/compare-modes-ai_dup_small.mp4](examples/compare-modes-ai_dup_small.mp4): `ai_dup_small.mp4` as a 2x2 grid at real speed. Top left: the original (129 frames). Top right: `remove` (97 frames, ends early and then shows "ended"). Bottom left: `interpolate` (129 frames). Bottom right: `blend` (129 frames). All panels show the same input frame index at 24 fps.
- [examples/compare-modes-ai_dup_small-slow.mp4](examples/compare-modes-ai_dup_small-slow.mp4): the same grid at 0.25x speed with a label and a frame counter on each panel. A red border and a "DUPLICATE" tag mark the repeated frames in the original; a green border and a "SYNTHESIZED" tag mark the frames that `interpolate` and `blend` put in those slots.
- [examples/compare-modes-strip.png](examples/compare-modes-strip.png): a still of one duplicate run (the frame before, the duplicate slot, the frame after), one row per mode, plus a column that shows the slot minus the frame before it, amplified eight times. In the original that column is almost black (the slot repeats the frame before); in `interpolate` and `blend` it lights up where things moved.

All three files are made by `python scripts/make_modes.py` (`--only grid slow strip` builds a subset).

## Limitations

- **Very small or low-contrast motion can be removed.** SSIM is a whole-frame score, so a tiny moving object on a static background, or a slowly scrolling smooth gradient, may score above 0.99. The bundled test pattern loses 50 of 60 frames this way. Use `--no-mpdecimate --ssim-threshold 0.999` for such footage, and check the output.
- **Timing changes.** In the default `remove` mode, removed frames are not replaced, so the clip gets shorter and repeated frames that were intended (a deliberate hold) are removed too.
- **Audio is kept only in `interpolate`, `blend` and `retime`.** `remove` drops it. The copy assumes that the input's audio and video start together; a source whose audio starts with an offset against the video is placed at zero.
- **Cut detection is histogram-based.** A cut between two shots with a very similar brightness and colour distribution can be missed (lower `--cut-threshold`), and a sudden flash can be taken for a cut (raise it). Gradual transitions such as fades and dissolves are not cuts. Next to a detected cut a duplicate stays a repeat of the last frame of its scene.
- **`retime` requires a confident periodic cadence.** It activates only when the detected stutter pattern reaches confidence >= 0.8; clips with irregular repeats or lower confidence fall back explicitly to `interpolate`.
- **Filled frames are estimates.** `interpolate` can produce warping or ghosting around fast motion, thin lines and scene cuts that were not detected; `blend` shows a double image (cross-fade) wherever the neighbours differ. Neither restores detail that the generator never drew. Filled frames are re-encoded together with the kept ones.
- **Variable frame rate** sources are rebuilt at their average frame rate.
- **Disk use:** every frame is stored as PNG during processing (about 3 MB per 1080p frame), so long clips need room in the temp folder (see `--workdir`).
- The tool reads and writes local files and calls `ffmpeg`; it makes no network requests. The optional HTTP API has no authentication.

## Related work

- FFmpeg [`mpdecimate`](https://ffmpeg.org/ffmpeg-filters.html#mpdecimate) drops frames that differ little from the previous one; DupliKay uses it as an optional pre-pass.
- Perceptual hashing with [ImageHash](https://github.com/JohannesBuchner/imagehash) (pHash).
- SSIM: Z. Wang, A. C. Bovik, H. R. Sheikh, E. P. Simoncelli, ["Image quality assessment: from error visibility to structural similarity"](https://doi.org/10.1109/TIP.2003.819861), IEEE TIP 13(4), 2004; implementation from [scikit-image](https://scikit-image.org/docs/stable/api/skimage.metrics.html#skimage.metrics.structural_similarity).
- [happy-wan-smooth](https://github.com/robbercat-dev/happy-wan-smooth) (MIT), a Machine Cinema community repository that inspired some of the later updates.

## Development

```sh
pip install -e ".[dev]"
pytest              # 83 tests; the pipeline tests need ffmpeg on PATH
ruff check .
```

`requirements.lock` lists the exact runtime versions the release was tested with (`pip install -r requirements.lock`). CI runs the tests on Ubuntu, Windows and macOS with Python 3.10 and 3.13.

## Roadmap

- Audio for the `remove` mode (cut or time-stretch the soundtrack to match the removed frames).
- Block-wise similarity to protect small moving objects.

## Citation

See [`CITATION.cff`](CITATION.cff).

## License

Licensed under the [Apache License 2.0](LICENSE) (SPDX identifier Apache-2.0); see [NOTICE](NOTICE). The name "DupliKay" and the logo are trademarks of the author and are not licensed with the code: see [TRADEMARKS.md](TRADEMARKS.md). Questions and bug reports: [GitHub issues](https://github.com/GameOwerMedia/duplikay-app/issues); security reports: [private security advisories](https://github.com/GameOwerMedia/duplikay-app/security/advisories/new) (see [SECURITY.md](SECURITY.md)).

