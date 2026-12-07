# 14 Prism sparkle (prism lattice → polygon light → lens bokeh + shake)

The footage dissolves into light. Prism plates of hexagonal and square cells each show a far-displaced, rotated, zoomed patch of the picture, so the original is no longer recognisable; only polygons of light remain. The cells are cut like glass, with a facet tilt and bright bevels, and every edge splits into rainbow fringes. Then everything is filmed with a defocused, handheld macro lens:
- highlights open into polygon bokeh discs (hexagon, square or octagon iris)
- the focus breathes in and out
- the frame shakes and smears

Script: `scripts/prism_sparkle.py` · Reference: a Pinterest prism-light clip. User feedback that shaped it:
- v2: "until the original is unrecognisable, light as squares and hexagons, plus lens bokeh and shake".
- v3: "the borders should flow slowly like water".
- v4: "I don't want to see hexagons; defocus from the start; more shake; more sparkle; crosses and bokeh discs look artificial".

## What must happen → flags
| Step | Code | TD equivalent |
|---|---|---|
| Prism plates | `--layers "hex:0.24,square:0.14,hex:0.075"` (kind:cell size × width). Each cell looks `--refract 0.28` × width away, with zoom `--cell-zoom`, rotation `--cell-rot` and a random mirror. `--zoom 1.8` shows texture, not objects | GLSL hex/square grid → Displace TOP, 3 plates → Composite |
| Plates move | Slide with `--drift 0.02` and counter-rotate with `--spin 0.02`, both slow | Transform TOP |
| Water flow of the borders | The cell borders sway and drift like a slow liquid surface. A two-stage domain-warped fBm (2 octaves, then 3 at gain 0.35, so the curves are large rather than crinkly) plus 3 travelling swells is computed on a coarse grid and upsampled: `--flow 0.07 --flow-scale 0.8 --flow-speed 0.12 --ripple 0.25`. The refracted picture flows along with it (`--content-flow 0.4`) | Noise TOP (2–3 harmonics, slow time) → Displace TOP before the cell GLSL |
| Cut glass | facet tilt shading `--facet`, bright bevel edges on a random subset of cells (`--bevel`), twinkling | Ramp × Edge TOP |
| Dispersion | `--spectral 6` wavelengths, `--dispersion 0.2`, plus extra split at prism edges `--edge-dispersion` | per-channel Displace |
| Light | highlights above `--threshold` boosted to HDR (`--light-gain`) | Level → Threshold → Add |
| Bokeh (ボケ) | Defocus from the start and never fully crisp: `--bokeh 0.06 --focus-breath 0.2`, and the sharp share stays ≤ 50 %. The aperture is round with soft edges (`--blades 0`; 6/4/8 for polygon irises), applied via FFT at half res. The lights open into big soft discs (`--bokeh-big`). Uniform disc glints (`--glints`) are off by default because they read as artificial | Bokeh / Luma Blur TOP, Depth of Field |
| Glints (きらめき) | Organic shimmer: light concentrated on the prism edges plus the bright fine detail of the light, gated by a fast-moving flicker field (`--shimmer 2.6 --shimmer-scale 9`) and limited to bright areas. Each glint is streaked along a per-pixel direction that follows the water flow and the drag, with a slight rainbow split, so they read as swirling feather-like wisps. Star crosses (`--sparkles`) are off by default (artificial) | GLSL edge mask × Noise TOP gate → Directional Blur (flow-driven) |
| Shake (ブレ) | 4-harmonic handheld shake on x, y and roll (`--shake 0.03`). Motion blur over 3 frames of shake (`--motion-blur 3`, 15 taps) plus a constant drag smear in a slowly turning direction (`--smear 0.02`). The highlights also leave light trails (`--trail 0.06`) | Transform TOP (Noise CHOP) + Directional Blur + Feedback |
| Grade | tonemap `--exposure 1.7`, `--contrast`, `--saturation 0.55`, `--pearl 0.2` silver lift, `--warmth`, bloom, vignette, `--grain` | Level / HSV Adjust / Bloom |

Stages: `--show sharp` (prism plates, no lens), `--show light` (what becomes bokeh), `--show cells`. A still at time t: `--out x.png --at 2`.

## Tuning
- **Water flow.** Keep `--flow` below about ⅓ of the smallest cell size and use few octaves; high-frequency warp turns the polygons into crumpled paper. Calmer: `--flow-speed 0.06`; more liquid: `--flow 0.1 --ripple 0.4`.
- **More recognisable:** `--refract 0.08 --zoom 1 --focus-breath 1`.
- **Pure abstract light:** `--refract 0.4 --zoom 2.5 --bokeh 0.05`.
- **Square bokeh / square world:** `--blades 4 --layers "square:0.2,square:0.1"`.
- **Show the prism shapes again:** `--focus-breath 0.75 --bokeh 0.035`.
- **More or fewer glints:** `--shimmer 4` / `--shimmer 1.5`. Finer flicker: `--shimmer-scale 16`.
- **Calmer camera:** `--shake 0.008 --motion-blur 0.5`.
- **Stronger sparkle:** `--glints 2000 --glint-gain 4`.
- **Speed.** ~15 s/frame single-threaded at 1080×1350. Render in parallel chunks: `--range 0:63`, `--range 63:126`, … then join with ffmpeg concat and mux the clip's audio (see the 4-chunk recipe in SKILL.md Step 3). Each process needs ~2 GB.
