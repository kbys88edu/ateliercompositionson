# 10 Maelstrom fluid paint

Oil-paint / marbled-stone fluid in slate blue, cream, rust and near-black, blown upward by a custom wind map, then given relief by a normal map and lit like thick paint.
Script: `scripts/fluid_paint.py` · Source: TD process video "Maelstrom" (process documentation, 8 captioned stages).

## TD process (tutorial) → flags
| Stage (caption) | TD | Flag / inspect |
|---|---|---|
| 1 Start with UV domain, slightly rotated | Ramp/Pattern TOP (u,v) → Transform TOP rotate | `--rotate 12` · `--show uv` |
| 2 Warp 4x | Noise TOP → Displace TOP, chained 4 times | `--warp-iter 4 --warp-amp 0.55 --warp-freq 2.2` · `--show warp` |
| 3 Colorize | Ramp TOP + Lookup TOP | `--palette maelstrom|jade|ember` · `--show color` |
| 4 Custom wind map | GLSL/Ramp TOPs: R = sideways, G = upward velocity under an animated mound | `--wind 0.5 --draft 0.35 --mound-height 0.35 --mound-width 0.2 --spread 1` · `--show wind` |
| 5 Fluid sim, noise field as coloration, wind map driving velocity | fluid component: velocity from the wind map, dye = colour field | velocity = wind map + `Fluid2D` eddies (`--shear 0.7 --turbulence 0.45 --vorticity 1.5`); colour looked up through advected UVs, `--period 3` · `--show flat` |
| 6 Normal map | Normal Map TOP from luminance | `--bump 6 --grain 0.06` · `--show normal` |
| 7 Shading | GLSL / Phong with the normal map | `--light -0.5,-0.7,0.55 --spec 0.25` |
| 8 Color grading | Level TOP + HSV Adjust + vignette | `--saturation 0.95 --contrast 1.1 --gamma 1 --vignette 0.35` |

`--show <stage>` writes that stage instead of the final image: use it to match each caption of the tutorial one by one.

## Why flow-map advection (important)
Moving colours themselves through a velocity field blurs them (semi-Lagrangian) or rings into rainbow noise (BFECC/MacCormack without a limiter, especially per RGB channel). Instead the script advects **UV coordinates** and looks the colour field up through them (two coordinate maps half a period apart, each reset when its cross-fade weight is 0). That is exactly a Feedback TOP + Displace TOP loop in TD, and detail never smears. `--period` trades swirl length against stretch.

A closed box with an upward force only recirculates into big round vortices. The wind map moves the paint **directly** (inflow at the bottom, outflow at the top); the fluid sim only adds the eddies.

## Tuning
- More vertical streaks, less swirl: `--turbulence 0.2 --shear 0.3 --wind 0.7`. Wilder: `--turbulence 1 --vorticity 3`.
- Thicker paint: `--bump 10 --grain 0.1`. Flatter, watercolour: `--bump 2 --grain 0`.
- ~0.8 s/frame at 432×540, ~3 s/frame at 1080×1350.

## Detail flags
- `--warp-octaves 4 --warp-gain 0.5`: every warp pass is fBm -> fine veins inside the big folds (the difference between "marble" and "blobs").
- Turbulence force is 4-octave curl noise; grid 192.
- Grain: 4-octave fBm (40–500 cycles across the frame) + pigment speckle, advected with the paint, read by the normal map.
