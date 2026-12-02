# 03 Living grass

One blade = a line with a sine sway; copied onto a grid; bent by curl-noise wind only above a height threshold; coloured by a ramp over height; some tips get a flower.
Script: `scripts/living_grass.py`

## TD network (tutorial values) → flags
| Step | TD | Flag |
|---|---|---|
| 1 Blade | Line SOP, Divisions 24, Tz 0.3 | `--divisions 24 --height 0.3` |
| 2 Sway | Pattern SOP, Cycles 1 3.9 1, Phase Y `absTime.seconds*0.1` | `--cycles 3.9 --phase-speed 0.1 --sway` |
| 3 Field | Grid SOP 150×150 → Copy SOP (blade to points) | `--blades 150` |
| 4 Wind | Group SOP P(2) > 0.168 → Noise SOP curl3d, Period 2, Amp 0.125 → Math SOP multiply 1,1,2 → P | `--threshold 0.168 --period 2 --amp 0.125 --multiply 1,1,2 --wind` |
| 5 Smooth + colour | LineSmooth SOP (point steps, filter 32); Ramp TOP → Lookup Texture SOP (Color 0) | smoothstep bend weighting; `--palette meadow|dusk|mono` |
| 6 Material | Geometry COMP + Phong MAT (spec 0.1, emit 0.2) | height-based shading |
| 7–8 Flowers | Group P(2) V 0.25 invert, Delete every 2 → Box SOP (uniform scale 0.001) → Copy SOP (template scale, Tz 0.02) | `--flowers 0.03 --flower-color` |
| 9 Polish | Box SOP + PBR MAT (alpha 0.25, wireframe) environment; Level TOP gamma 1.5 contrast 1.25 | `--gamma 1.5 --contrast 1.25`; depth blur `--dof 4` |

## Tuning
- Closer/wider: `--zoom` (default 2.4 = ground-level close-up), `--pitch`, `--orbit`.
- Storm: `--wind 2 --amp 0.2`. Calm: `--wind 0.5 --amp 0.06`.
- Cost scales with blades² × samples; `--blades 100` for previews.
