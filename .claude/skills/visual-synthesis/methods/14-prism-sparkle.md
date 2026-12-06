# 14 Prism sparkle (crystal / prism lens filter)

The picture seen through a faceted crystal: it breaks into shards that are shifted, rotated and scaled. Several ghost layers overlap, and every edge splits into rainbow fringes. Light streaks swirl around a drifting centre, and thin caustic wisps sparkle where the glass concentrates light. The grade is pearly and silvery.

Script: `scripts/prism_sparkle.py` · Reference: a Pinterest clip of a face filmed through a prism.

## What must happen → flags
| Step | Code | TD equivalent |
|---|---|---|
| Facet field: piecewise-affine refraction | Voronoi cells with a per-cell offset, rotation and zoom: `--cell 0.16 --refract 0.06 --facet-rot 9 --facet-scale 0.12 --wobble 0.6` | Voronoi GLSL TOP → Displace TOP |
| Ghost layers (multi-facet prism) | `--layers 3`: each layer has smaller cells and its own seed; weights 1, ½, ¼ | several Displace TOPs → Composite (average) |
| Glass ripple | fBm warp `--warp 0.018 --warp-octaves 5` | Noise TOP (harmonics) → Displace |
| Dispersion | `--spectral 7` wavelength samples. Each refracts by `1 + dispersion·k` and is weighted by its spectrum colour, so the samples sum to white. `--dispersion 0.35` | Displace per channel / Chromatic Aberration GLSL |
| Swirl | whole-image rotation around a drifting centre, stronger near it: `--swirl 0.35 --swirl-speed 0.25` | Transform TOP rotate + Feedback |
| Streaks | Line-integral blur along shard and swirl directions: `--streak 0.08 --streak-mix 0.7 --streak-swirl 0.9`. Highlights keep their max, so wisps stay bright | Directional Blur / Feedback + Displace |
| Arc smears | rotated copies around the centre: `--spin-ghosts 9 --spin 0.09` | Feedback TOP with Transform rotate |
| Caustic wisps | Photons from a half-res grid pass through a folded warp and are accumulated, so they are bright where light concentrates. Weighted by the source light, R/G/B dispersed, then streaked: `--caustics 0.45 --caustic-warp 0.03` | GLSL caustics or Particle POP accumulation |
| Facet-edge glints | thin Voronoi borders × source light, twinkling: `--edges 0.2` | Edge TOP × Level |
| Pearl grade | Tonemap, `--contrast 1.3`, `--saturation 0.62`, `--pearl 0.08`, `--warmth`, `--bloom 0.6`, vignette, `--grain` | Level → HSV Adjust → Bloom |

Stages: `--show sharp|streaks|caustics|facets`. A still at time t: `--out x.png --at 2.0`.

## Tuning
- **More shattered crystal:** `--refract 0.1 --layers 4 --streak-mix 0.4`.
- **Dreamier and softer:** `--streak 0.12 --spin 0.15 --pearl 0.15`.
- **Stronger rainbow:** `--dispersion 0.5 --spectral 9`.
- **Less whirlpool:** `--swirl 0.15 --streak-swirl 0.4 --spin-ghosts 1`.
- **Source.** Works best with bright, high-detail sources: faces, flowers, jewellery, water. Dark sources give few sparkles because the caustics are weighted by the source light.
- **Speed.** ~6–8 s/frame at 1080×1350 on 4 CPU cores, dominated by 21 dispersed lookups plus streak taps. Preview with `--size 540x676 --spectral 5`.

## Detail (pro pass)
Three layers of facets at different cell sizes (multi-scale), fBm ripple with 5 octaves, and per-facet phase and twinkle (no two shards move alike). Caustics come from a separate high-frequency warp, so small sparkles ride on the big shards.
