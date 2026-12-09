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
```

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

The output is therefore shorter than the input by exactly the number of removed frames. Audio is not copied, because it would no longer be in sync.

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
| `--crf N` | 18 | x264 quality (lower is better) |
| `--preset NAME` | medium | x264 speed preset |
| `--workdir DIR` | temp dir | Folder for intermediate frames |
| `--keep-workdir` | off | Keep the intermediate frames for inspection |
| `-y, --overwrite` | off | Replace an existing output file |
| `--json` | off | Print the result as JSON |

`python -m duplikay` works the same way. The exit code is 0 on success and 1 on any error (missing file, no FFmpeg, unreadable video). Set `DUPLIKAY_FFMPEG` / `DUPLIKAY_FFPROBE` to use executables that are not on `PATH`.

### Python

```python
from duplikay import DedupOptions, process_video

result = process_video("clip.mp4", "clip_clean.mp4", DedupOptions(ssim_threshold=0.995))
print(result.frames_in, result.frames_out, result.reduction_percent)
```

### HTTP API (optional)

```sh
pip install -e ".[web]"
duplikay-web            # serves on http://localhost:7860, docs at /docs
curl -F "file=@clip.mp4" http://localhost:7860/dedup -o clip_dedup.mp4
```

`POST /dedup` returns the cleaned MP4 with `X-Frames-In` and `X-Frames-Out` headers; `GET /health` is a liveness probe. The server listens on localhost only unless `DUPLIKAY_HOST` is set, `DUPLIKAY_PORT` changes the port, and uploads are capped at `DUPLIKAY_MAX_UPLOAD_MB` (default 500). It has no authentication; do not expose it to an untrusted network.

## Evaluation

Every clip in [`examples/`](examples/) was run with the default settings. Reproduce the table with `python scripts/evaluate.py examples/*.mp4` (times are wall-clock on one Windows PC at low process priority, Python 3.11, FFmpeg 8.1; expect different numbers on other hardware).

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

## Limitations

- **Very small or low-contrast motion can be removed.** SSIM is a whole-frame score, so a tiny moving object on a static background, or a slowly scrolling smooth gradient, may score above 0.99. The bundled test pattern loses 50 of 60 frames this way. Use `--no-mpdecimate --ssim-threshold 0.999` for such footage, and check the output.
- **Timing changes.** Removed frames are not replaced, so the clip gets shorter and repeated frames that were intended (a deliberate hold) are removed too.
- **No audio** in the output.
- **Variable frame rate** sources are rebuilt at their average frame rate.
- **Disk use:** every frame is stored as PNG during processing (about 3 MB per 1080p frame), so long clips need room in the temp folder (see `--workdir`).
- The tool reads and writes local files and calls `ffmpeg`; it makes no network requests. The optional HTTP API has no authentication.

## Related work

- FFmpeg [`mpdecimate`](https://ffmpeg.org/ffmpeg-filters.html#mpdecimate) drops frames that differ little from the previous one; DupliKay uses it as an optional pre-pass.
- Perceptual hashing with [ImageHash](https://github.com/JohannesBuchner/imagehash) (pHash).
- SSIM: Z. Wang, A. C. Bovik, H. R. Sheikh, E. P. Simoncelli, ["Image quality assessment: from error visibility to structural similarity"](https://doi.org/10.1109/TIP.2003.819861), IEEE TIP 13(4), 2004; implementation from [scikit-image](https://scikit-image.org/docs/stable/api/skimage.metrics.html#skimage.metrics.structural_similarity).

## Development

```sh
pip install -e ".[dev]"
pytest              # 31 tests; the pipeline tests need ffmpeg on PATH
ruff check .
```

`requirements.lock` lists the exact runtime versions the release was tested with (`pip install -r requirements.lock`). CI runs the tests on Ubuntu, Windows and macOS with Python 3.10 and 3.13.

## Roadmap

- Optional audio handling (keep audio when nothing was removed, or time-stretch).
- Report of removed frame numbers in the JSON output.
- Block-wise similarity to protect small moving objects.

## Citation

See [`CITATION.cff`](CITATION.cff).

## License

Licensed under the [Apache License 2.0](LICENSE) (SPDX identifier Apache-2.0); see [NOTICE](NOTICE). The name "DupliKay" and the logo are trademarks of the author and are not licensed with the code: see [TRADEMARKS.md](TRADEMARKS.md). Questions and bug reports: [GitHub issues](https://github.com/GameOwerMedia/duplikay-app/issues); security reports: [private security advisories](https://github.com/GameOwerMedia/duplikay-app/security/advisories/new) (see [SECURITY.md](SECURITY.md)).

