# Example clips

All clips are 24-30 fps H.264 without audio. `python scripts/evaluate.py examples/*.mp4` prints the results table used in the README.

| File | Origin | Notes |
|---|---|---|
| `car_turn.mp4` | An AI-generated shot (a car taking a turn on a city street) from the author's own video-generation work, test job input. 5.6 MB, 24 fps, 129 frames. The file is a stream copy of the original without its container metadata (the generator tag was removed); the generator and its settings are not recorded here. | Real, large motion with irregular repeats. DupliKay removes 24 frames, each differing from its predecessor in at most 0.09% of the pixels. Not re-encoded. |
| `fox_walk.mp4` | An AI-generated shot (a fox walking through a forest) from the author's own video-generation work, test job input. 5.9 MB, 24 fps, 129 frames. Stream copy without container metadata, as above. | Slow motion with repeats. DupliKay removes 33 frames (at most 0.2% of the pixels differ); three nearly static frames are kept and may be missed repeats. Not re-encoded. |
| `compare-car_turn.mp4`, `compare-fox_walk.mp4` | Made by `scripts/make_compare.py` from the two clips above: original (left, removed frames outlined in red) next to the cleaned clip (right), 1280x394, re-encoded with CRF 26. | Preview material, not test input. The matching GIFs and the removed-frame strips are in `assets/`. |
| `ai_dup_small.mp4` | An AI-generated shot (night street, cars) made by the repository author as test material. The generator and its settings were not recorded. 1920x1080, 24 fps, 129 frames, 4.6 MB. | Every fourth frame repeats the previous one with only encoder noise added (SSIM 0.993-0.998, against 0.62-0.84 for neighbouring frames with real motion). ffmpeg's `mpdecimate` alone keeps all 129 frames; DupliKay removes the 32 repeats. Not edited. |
| `ai_dup_small_mpdecimated.mp4` | Output of an earlier prototype of this tool run on the clip above (1920x1080, 24 fps, 106 frames, 3.0 MB). | Contains no repeats; the expected result is that nothing is removed. |
| `testsrc_2s_720p30.mp4` | Generated with FFmpeg's `testsrc` source (1280x720, 30 fps, 60 frames, 35 KB). | Failure case: slow, localized motion that DupliKay wrongly removes (see README, Evaluation). |

Reproduce the figures and previews with `python scripts/make_figure.py`, `python scripts/make_preview.py` and `python scripts/make_compare.py examples/car_turn.mp4 examples/fox_walk.mp4`.
