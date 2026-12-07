# Samples — one short video per effect

Rendered code-only (no TouchDesigner) by `bash scripts/make_samples.sh 540x676 4 3`.
Inputs are procedural (a Mandelbrot still for 01/02/06, a rotating test pattern for 05, a procedural figure + depth for 11; 09/10/12 need no input), so the samples
rebuild anywhere. To render the same set from your own material:
`IMG=photo.jpg CLIP=footage.mp4 bash scripts/make_samples.sh 1080x1350 6 2`.

| File | Effect | Command (core flags) |
|---|---|---|
| `01-texture-lookup.mp4` | image → 3D point cloud, luma + wave displacement, camera orbit | `texture_lookup_points.py --input IMG --frames 120 --orbit 40 --displace luma+wave` |
| `02-curl-noise.mp4` | image dissolving in curl-noise flow, soft + wind | `curl_noise_particles.py --input IMG --soft 0.8 --wind 0.2,0.04,0 --gust 0.5` |
| `03-living-grass.mp4` | wind-blown grass field with flowers | `living_grass.py` |
| `04-glossy-surface.mp4` | twisted chrome ribbon sculpture | `glossy_surface.py --quality 1.5` |
| `05-datamosh.mp4` | motion-vector smear with feedback | `datamosh.py --input CLIP --mosh-at 0 --block 16` |
| `06-point-cloud-lines.mp4` | point cloud particles + line break | `point_cloud_lines.py --ply cloud.ply --mono` |
| `07-wavy-particles.mp4` | soft silk ribbons in wind, 3D depth + noise flutter | `wavy_particles.py --particles 400000 --streak 3` |
| `08-text-sweep.mp4` | text dissolving behind a sweep line, 3D + noise | `text_sweep.py --sweep-start 0.4 --sweep-time 2.4` |
| `09-fluid-marble.mp4` | crimson/black beads marbled by a FLIP-style fluid, hex bokeh | `fluid_marble.py` |
| `10-fluid-paint.mp4` | Maelstrom: warped-noise paint blown by a wind map, normal-mapped | `fluid_paint.py` |
| `11-depth-points.mp4` | procedural figure + depth → point cloud, noise layers on a synthetic beat | `depth_points.py` |
| `12-gravity-cells.mp4` | grain field, gravity wells open drifting cells | `gravity_cells.py` |
| `13-video-to-3d.mp4` | procedural test image → depth → 3D fly-through with grid floor, frustum, HUD, SFX | `video_to_3d.py --input img.png --grid 480` |
| `14-prism-sparkle.mp4` | procedural test image shot through a simulated cut crystal (refraction, dispersion, aperture smear) | `prism_sparkle.py --input img.png --taps 17` |

Each `.jpg` is the middle frame (poster). Before promising a look to someone, open the matching sample:
it shows what the defaults produce.
