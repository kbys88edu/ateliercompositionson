# 06 Point-cloud particles + Line Break

A scanned point cloud (.ply from photogrammetry / LiDAR, e.g. Polycam, Scaniverse, RealityScan) emits particles that keep the scan's colours; consecutive particles are joined by lines, broken where they get too long. The result: a ghostly scan crossed by long thin threads (the "Lines / Point Cloud" POPs look).
Script: `scripts/point_cloud_lines.py`

## TD network (tutorial) → flags
| Step | TD (POPs) | Flag |
|---|---|---|
| 1 Load | Drop the .ply → Point File In POP; Color Fields = red green blue | `--ply scan.ply` (no scan: `--input photo.jpg` lifts an image to 3D) |
| 2 Orient | Transform POP, Rotate −90 (scans are often Z-up), adjust position | `--rotate -90,0,0 --translate` |
| 3 Emit | Particle POP, Max Particles 100000, Birth Rate 100000 | `--max-particles 100000 --birth 100000` |
| 4 Colour | Particle › Attributes: add Color to Input Attributes | built in (inherits cloud colour) |
| 5 Order | Uncheck Randomize Input Points | default; `--randomize` turns it on |
| 6 Motion | Life Expect 2, Speed 4 | `--life 2 --speed 4` (`--speed-scale` maps TD units → scene) |
| 7 Lines | Line Break POP | `--line-order slot --line-every 400 --line-max 1.6 --line-alpha` |
| 8 Render | Null → duplicate into two Geometry COMPs (lines / points), Camera, Render | lines and points drawn as separate layers |

## Tuning
- More threads: lower `--line-every` (50 = dense web, 400 = sparse, reference-like).
- Reference look is greyscale: `--mono`. The dim full scan behind the particles: `--static-cloud 0.5` (0 = only particles).
- Big scans are subsampled to `--max-points 400000` keeping file order (the order matters for the lines).
- `--orbit 40` slowly turns the camera; `--rotate` first if the scan lies on its side.
