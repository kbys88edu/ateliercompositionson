# 05 Datamosh

Codec idea: I-frames hold full pictures, P/B-frames hold only motion. Drop the I-frame and the old picture keeps getting pushed around by the new motion → smeared, blocky "moshed" image. Rebuilt here without a codec: motion vectors from optical flow applied to a feedback buffer.
Script: `scripts/datamosh.py`

## The six requirements → TD → code
| Need | TD | Code / flag |
|---|---|---|
| 1 Motion vectors for the whole image | opticalFlow (Palette › Tools) | OpenCV Farneback, numpy block-matching fallback (`--fallback`) |
| 2 Displace sampling UV | GLSL: `texture(fb, uv - mot)` | `warp()`; `--gain` |
| 3 Recycle pixels, don't clear | Feedback TOP (target = GLSL Multi) → input 3 | feedback buffer |
| 4 Blend clean / processed | `mix(col, moshed, amount)` | `--amount` |
| 5 Quantize into blocks | `floor(uv*res/block)` before sampling motion | `--block 16` |
| 6 Per-block noise | hash(block, frame) | `--refresh` (random clean blocks), `--jitter` |
| I-frame reset | reset Feedback TOP | `--iframe-every s`, `--mosh-at 2.0,5.5`, `--still-refresh px` |

Network: `Movie File In` → (in 0) GLSL Multi TOP; `Movie File In` → opticalFlow → (in 1); Feedback TOP (Target TOP = the GLSL Multi) → (in 2). Shader: `td/datamosh_pixel.glsl`.

Debug (the reference's "first example", `col += mot`): `--show-flow`.

## Tuning
- Classic transition mosh: cut between two shots and put the only I-frame before the cut (`--mosh-at 0`): shot 1's pixels move with shot 2's motion.
- Big chunky blocks: `--block 32 --refresh 0.01`. Liquid smear: `--block 4 --refresh 0`.
- Needs footage with motion; a static shot produces no vectors.

## Multi-scale blocks
`--multiscale 0.6`: like a real encoder, regions use half-size, normal or double-size blocks (partition re-drawn every ~0.5 s), so coarse smears and fine shredding mix. `--jitter 0.6` adds per-block sub-pixel noise. `--multiscale 0` = the old uniform grid.
