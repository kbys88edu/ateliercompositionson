# 12 Gravity cells / "matter"

A dense, grainy field of millions of particles, grey like an electron-microscope image. Moving gravity wells push the grains away, opening dark voids ringed by a compressed bright rim: living cells that drift, swell, merge and split.
Script: `scripts/gravity_cells.py` · Source: sarv.vj "gravité" (TD screenshots).

## TD network (tutorial) → flags
| Step | TD | Flag |
|---|---|---|
| 1 Grains | Attribute POP (rest P, random brightness) | `--density 5` grains per pixel, `--grain 0.35` |
| 2 Control | Keyboard In / LFO CHOP → Math CHOP → well position & strength | `--wells 12 --drift 0.05 --cluster 0.6`, radius LFO `--breathe 0.3 --lfo 0.25` |
| 3 Gravity | displacement POP: r → r + s·R·exp(−(r/R)²·rim) | `--radius 0.06 --radius-var 0.5 --rim 1.0 --softness 0.45 --leak 0.1` |
| 4 Colour | Lookup Texture POP + Ramp TOP | `--palette micro|sepia|cyan` |
| 5 Render | Convert → Geo (Phong MAT, point sprite) → Render; Light | additive grain count per pixel; `--sag 0.6` (deeper in the well = darker), `--light 0.45` plate falloff, `--shimmer 0.25` |

## What makes the look
- The void + rim come from one radial map. With `--rim` above ~1.2 the map folds over itself and the rim becomes a hard bright line around a black disc (looks CG). Keep rim ≤ 1 and spread the push per grain (`--softness`), leaving a few grains inside (`--leak`) — that gives the fuzzy dark core and grey halo of the reference.
- Wells applied one after another interact: overlapping wells merge into peanut / cluster shapes, as in the tutorial's cluster frame. Raise `--cluster` for a central colony.
- Grain density (≥ 4 per pixel) keeps the background a smooth noisy grey; per-frame `--shimmer` makes it alive.

## Tuning
- Single big cell (close-up): `--wells 1 --radius 0.22`. Colony: `--wells 20 --cluster 0.9 --radius 0.04`.
- Speed: the push is evaluated on a half-resolution displacement grid (wells applied in sequence), then interpolated to every grain and scaled by its own push factor. Brute force over 11.6M grains × 72 wells was 30 s/frame at 1080×1350; the field version is ~1 s/still at 540×676, ~3–5 s/frame at 1080×1350.

## Detail flags
- `--micro 60 --micro-size 0.22`: small vesicle wells between the cells, wandering faster.
- `--halo 0.5`: outer membrane ring (second, softer rim at ~1.6 R).
- `--mottle 0.35`: 6-octave cloudy brightness carried by the grains (microscope plate texture).
- Well paths and radius LFO are sums of 3 harmonics; `--density 8` grains per pixel.
