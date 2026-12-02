# 01 Texture Lookup → 3D points

Colour (and optionally displace) every point of a grid by looking up a 2D texture at the point's UV.
Script: `scripts/texture_lookup_points.py`

## TD network
`Movie File In TOP` → (2nd input) `Lookup Texture POP` ← `Grid POP` (Tex attribute on) → `Math/Noise POP` (Z displace) → `Geometry COMP` → `Render TOP`

## Lookup Texture parameters → flags
| TD parameter | Meaning | Flag |
|---|---|---|
| Lookup Index Attribute = Tex, U = Tex(0), V = Tex(1) | which attribute gives the UV | built in (grid UV) |
| Lookup Index Unit = Normalized | UV in 0..1 | built in |
| Lookup Index Offset | shift UV | `--uv-offset u,v` |
| Pixel Centered Sampling | sample pixel centres | on; `--no-pixel-center` |
| Interpolate | bilinear vs nearest | on; `--no-interp` (crisp pixel look) |
| Input Extend Mode | Hold / Repeat / Mirror / Zero outside 0..1 | `--extend` |
| From Low/High → To Low/High | remap looked-up values | `--from-range`, `--to-range` |
| (Math POP) P(2) += luma | depth from brightness | `--displace luma --depth 0.35` |

## Tuning
- Point count: `--grid auto` ≈ 90k points following the texture aspect. More points = denser, brighter is auto-compensated.
- Look: `--mode additive` (glowing, default) or `--mode opaque` (solid, z-buffered). `--jitter 1` removes grid moiré.
- Camera: `--yaw --pitch --fov`, `--orbit 35` sweeps yaw over a clip. `--distance 0` auto-frames.
- Video in → video out keeps frame timing; `--keep-audio` copies audio. `--ply out.ply` exports the first frame's cloud for Blender/TD (`Point File In`).
