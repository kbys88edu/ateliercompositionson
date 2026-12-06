# 14 Prism sparkle (prism lattice → polygon light → lens bokeh + shake)

The footage dissolves into light. Prism plates of hexagonal and square cells each show a far-displaced, rotated, zoomed patch of the picture, so the original is no longer recognisable; only polygons of light remain. The cells are cut like glass, with a facet tilt and bright bevels, and every edge splits into rainbow fringes. Then everything is filmed with a defocused, handheld macro lens:
- highlights open into polygon bokeh discs (hexagon, square or octagon iris)
- the focus breathes in and out
- the frame shakes and smears

Script: `scripts/prism_sparkle.py` · Reference: a Pinterest prism-light clip. User feedback that shaped v2: "until the original is unrecognisable, light as squares and hexagons, plus lens bokeh and shake".

## What must happen → flags
| Step | Code | TD equivalent |
|---|---|---|
| Prism plates | `--layers "hex:0.24,square:0.14,hex:0.075"` (kind:cell size × width). Each cell looks `--refract 0.28` × width away, with zoom `--cell-zoom`, rotation `--cell-rot` and a random mirror. `--zoom 1.8` shows texture, not objects | GLSL hex/square grid → Displace TOP, 3 plates → Composite |
| Plates move | Slide with `--drift`, counter-rotate with `--spin`, and bend with `--plate-warp` (so the grid isn't tiles) | Transform TOP + Noise displace |
| Cut glass | facet tilt shading `--facet`, bright bevel edges on a random subset of cells (`--bevel`), twinkling | Ramp × Edge TOP |
| Dispersion | `--spectral 6` wavelengths, `--dispersion 0.2`, plus extra split at prism edges `--edge-dispersion` | per-channel Displace |
| Light | highlights above `--threshold` boosted to HDR (`--light-gain`) | Level → Threshold → Add |
| Bokeh (ボケ) | Polygon aperture kernel (`--blades 6` hex / `4` square / `8`) applied via FFT at half res. Defocus blur `--bokeh` and big discs from the lights `--bokeh-big`. `--glints 900` point lights open into crisp polygon discs in 3 depth sizes. Focus breathes with `--focus-breath 0.75 --breath-speed 0.22` | Bokeh / Luma Blur TOP, Depth of Field |
| Shake (ブレ) | 4-harmonic handheld shake on x, y and roll (`--shake 0.025`), plus motion blur along the shake velocity for one shutter (`--motion-blur 1`) | Transform TOP (LFO / Noise CHOP) + Directional Blur |
| Grade | tonemap `--exposure 1.7`, `--contrast`, `--saturation 0.55`, `--pearl 0.2` silver lift, `--warmth`, bloom, vignette, `--grain` | Level / HSV Adjust / Bloom |

Stages: `--show sharp` (prism plates, no lens), `--show light` (what becomes bokeh), `--show cells`. A still at time t: `--out x.png --at 2`.

## Tuning
- **More recognisable:** `--refract 0.08 --zoom 1 --focus-breath 1`.
- **Pure abstract light:** `--refract 0.4 --zoom 2.5 --bokeh 0.05`.
- **Square bokeh / square world:** `--blades 4 --layers "square:0.2,square:0.1"`.
- **Calmer camera:** `--shake 0.008 --motion-blur 0.5`.
- **Stronger sparkle:** `--glints 2000 --glint-gain 4`.
- **Speed.** ~15 s/frame single-threaded at 1080×1350. Render in parallel chunks: `--range 0:63`, `--range 63:126`, … then join with ffmpeg concat and mux the clip's audio (see the 4-chunk recipe in SKILL.md Step 3). Each process needs ~2 GB.
