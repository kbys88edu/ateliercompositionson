# 04 Glossy surface

A rippled ring (cos, sin, 0.1·sin 15θ) copied 40× with growing scale and skinned into a surface, twisted, normals rebuilt, nested 15 times with a rotation step, rendered with a sharp studio reflection (roughness ≈ 0) — the radial chrome-fin sculpture.
Script: `scripts/glossy_surface.py`

## TD network (tutorial values) → flags
| Step | TD (POPs) | Flag |
|---|---|---|
| 1 Base pattern | Pattern POP, Points 300, cosine/sine, Cycles 1,1,15, Map High Z 0.1 | `--points 300 --cycles-z 15 --map-z 0.1` |
| 2 Refine + copy | LineSmooth POP (box, edge dist 0.025) → Copy POP, Copies 40, Uniform Scale 1.05 | `--rings 40 --ring-scale 1.05` |
| 3 Skin + extrude | Skin POP → Extrude POP (0.15, per edge, max prims 3) | surface between rings (thickness omitted) |
| 4 Deform | Twist POP strength 20 → Normal POP | `--twist 20 --twist-axis x` |
| 5 Animate | Transform POP Rotate X = `absTime.seconds * -5` | `--spin -5` |
| 6 Instance | Copy, Copies 15, Rotate Z 7, Scale 1.15 → Select POP | `--copies 15 --copy-rot 7 --copy-scale 1.15` |
| 7 Material | Geometry COMP (Ty 0.2, Scale 1.5) + PBR MAT roughness 0.013 | `--roughness 0.013 --metal --tint --base` |
| 8 Post | Level TOP black 0.15, gamma 1.5 | `--black 0.15 --gamma 1.5` |
| 9 DOF | Luma Blur TOP (black filter 22, white 1) + Ramp TOP | `--dof 5` |

## Tuning
- `--quality 1` = fast preview (dotted surfels); `--quality 2` = clean final (≈3× slower).
- Reflection = studio env (overhead softbox, cool strip left, warm strip right); change colour of the key with `--tint`.
- Wilder: `--twist 35`; tighter fins: `--cycles-z 24`; calmer: `--copies 6`.

## Micro relief
`--micro 0.025 --micro-freq 40`: 5-octave noise on the normals (and a tiny ripple along them) -> hammered / brushed metal sparkle in the reflections. Above ~0.05 it turns into blotchy camouflage; keep it subtle.
