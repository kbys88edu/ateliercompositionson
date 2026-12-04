# 08 Particle sweep (text / logo dissolves in the wind)

Text (or a logo) becomes ~100k particles. A sweep line crosses the frame; every point the line has passed joins a group, and only that group gets noise + wind, so the letters dissolve into drifting smoke behind the line while the rest stays readable.
Script: `scripts/text_sweep.py`

## TD network (tutorial) → flags
| Step | TD (POPs) | Flag |
|---|---|---|
| 1 Source | Text TOP (white on black, bold font) | `--text "LINE1\nLINE2"`, `--font path` (Japanese text auto-picks a CJK font), or `--input logo.png` |
| 2 To points | TOP to POP → Transform POP (Translate 0.5 to centre) | built in |
| 3 Keep letters | Delete POP, Attribute Color(0), Function <, Value 0.01 | `--threshold 0.01` |
| 4 Particles | Particle POP, Max 100000, Birth Rate 100000, Life 10, Speed 50, Randomize Input Points ON | `--points 100000` |
| 5 Sweep | Group POP, Attribute P(0), Function <, Value = slider1, Invert ON | `--direction --sweep-start --sweep-time --edge-jitter` |
| 6 Motion | Noise POP Simplex 4D, Period 2, Amplitude 0.005, Group = group1 (only released points) | `--noise 0.35 --period 2` + wind `--wind x,y,z --gust` |
| 7 Render | Copy POP (Box) → Geometry COMP + PBR → Render | `--look crisp` (tiny solid boxes) or `--look soft` (default) |

## Soft + wind
Released particles accelerate as they catch the wind (each with its own drag), flutter in curl noise that grows with age, fade out over `--life` seconds, and leave short motion streaks; the soft look adds stacked bloom + filmic roll-off.

## 3D feel + visible noise (important)
- Letters get thickness (`--depth 0.06`) and the camera looks from an angle and orbits (`--yaw -22 --pitch 8 --orbit 30`), so the text has parallax; depth of field keeps the text plane sharp and blurs near/far smoke (`--dof`, `--fog`).
- Noise on released particles is sampled at each particle's rest position + time (`--noise 0.12 --noise-freq 3 --noise-speed 3`), so every particle visibly jitters while it drifts; `--idle-noise` gives the intact letters a faint shimmer.

## Tuning
- Blow sideways: `--wind 0.4,0.05,-0.1`; rise like smoke (default): `--wind 0.16,0.2,-0.22`.
- Slower, more readable sweep: `--sweep-time 6`; cleaner edge: `--edge-jitter 0.01`.
- Still image shows the moment the sweep is 45 % across.

## Photo / footage frame instead of text
`--input frame.png --color image --points 500000`: every pixel becomes a particle that keeps its colour (linearised, so the additive pile-up doesn't blow out). Without `--color image` a photo turns into grey grain.
