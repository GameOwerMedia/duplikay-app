# Example clip

`ai_dup_small.mp4`: 1920x1080, 24 fps, 129 frames, 5.4 s, no audio, H.264, 4.6 MB.

- **Origin:** an AI-generated shot (night street scene with cars) made by the repository author as test material. The generator and its settings were not recorded.
- **Edits:** none known; the file is byte-identical to the clip used while developing the tool.
- **Why it is useful:** every fourth frame repeats the previous one with only encoder noise added (SSIM 0.99 or higher, against 0.62-0.84 for neighbouring frames with real motion). ffmpeg's `mpdecimate` alone keeps all 129 frames because the repeats are not bit-exact; DupliKay removes the 32 repeats.

Reproduce:

```sh
duplikay examples/ai_dup_small.mp4 -o example_dedup.mp4 --json
python scripts/make_figure.py   # regenerates assets/example-ssim.svg
```
