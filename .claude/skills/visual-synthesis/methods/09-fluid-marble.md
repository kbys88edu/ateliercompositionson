# 09 FLIP marble particles with bokeh

A sheet of tiny glossy spheres in two colours, swirled into marbling by a fluid, filmed macro with a very shallow depth of field and hexagonal bokeh (crimson / near-black / white sparkles by default).
Script: `scripts/fluid_marble.py` · Source tutorial: **Houdini** (FLIP), not TouchDesigner — see "Porting from Houdini" in SKILL.md.

## Houdini network (tutorial) → flags
| Step | Houdini | Flag |
|---|---|---|
| 1 Domain | Box SOP (size 1) | unit square; sheet thickness = `--layers 2` |
| 2 Fill | Points from Volume SOP | jittered grid, `--particle-separation 0.0042` |
| 3 Two fluids | Group SOP `density`, Keep in Bounding Regions (box) | `--group-box 0,0.52,1,1` (or `--group-mode stripes|noise`) |
| 4 Colour | Point VOP / Attribute Wrangle (Cd) | `--palette crimson|ember|ink|gold`, `--accent 0.025` sparkles |
| 5 FLIP Object | Particle Separation 0.1, Radius Scale 1.2, Grid Scale 2, Input Type = Particle Field | `--radius-scale 1.2 --grid-scale 2` (grid = 1/(sep·scale), capped by `--max-grid`) |
| 6 Stir | sphere colliders moving through the tank | `--colliders 4 --collider-radius 0.09 --stir 0.6` |
| 7 Solve | FLIP Solver, Timestep 1/15, Scale Time 0.2 | `vslib.Fluid2D` (2D stable fluids + vorticity + exact FFT projection), `--sim-speed`, `--preroll 5`, `--vorticity 2.5` |
| 8 Render | Redshift: point spheres, DOF, 6-blade bokeh | `vslib.splat_spheres` + `vslib.render_spheres_bokeh`: `--aperture 55 --focus 0.35 --max-coc 60 --dof-layers 10` |

## TouchDesigner equivalent (for the TD route)
TD has no FLIP solver. Build the fluid in TOPs and advect points with it:
- Velocity: feedback loop of GLSL TOPs (advect → add collider velocity drawn with Circle TOPs → divergence → Jacobi pressure ×20 → subtract gradient). The palette `Fluid` components do this.
- Points: Grid POP → Attribute POP (group by bounding box → Cd) → Feedback POP whose step is Lookup Texture POP on the velocity TOP (P += v·dt).
- Sheet: Noise POP on P.y (rolling waves) + small offset by group.
- Render: Geometry COMP instancing a Sphere SOP (PBR, low roughness) → Render TOP + Depth TOP → Luma Blur TOP driven by |depth − focus| (use a GLSL TOP with a hexagon kernel for blade-shaped bokeh).

## What makes the look
| Ingredient | Why | Flag |
|---|---|---|
| Group attribute carried by particles (not a grid dye) | marbling stays razor sharp although the grid is coarse | `--group-*` |
| Colliders impose velocity only (no particle push-out) | pushing particles out of a moving sphere compresses them and leaves empty voids in its wake | built in |
| Opaque shaded spheres, HDR highlights | specular glints and white sparkles become bright bokeh discs once defocused | `--spec 2.2 --glint 4` |
| Layered DOF (near AND far), hexagon kernel | macro feel; blade-shaped bokeh is the signature | `--aperture`, `--focus` |
| Grazing camera + roll | the sheet crosses the frame diagonally, near part huge and blurred | `--pitch 24 --distance 1.05 --roll -28` |
| Dark palette, rim light tinted by the sphere colour | white rim light turns saturated reds pink | built in |

## Checks
- `python3 fluid_marble.py --check-div`: a divergent kick drops to ~10 % after projection (FFT projection; the old Jacobi version only went 1.35 → 1.32 — if you write a solver, check this).
- Top-down debug of the marbling before 3D: scatter the 2D positions `P2` coloured by group into a 400×400 image — fix mixing there, not in the render.

## Tuning
- More marbling: `--preroll 8 --stir 0.9 --vorticity 3`. Calmer: `--stir 0.3`.
- Bigger bokeh: `--aperture 80 --max-coc 80`; sharper overall: `--aperture 20`.
- Houdini-viewport look (orange/black, no DOF): `--palette ember --aperture 0 --pitch 60`.
- ~1.3 s/frame at 540×676 (113k spheres); ~4–5 s/frame at 1080×1350.

## Detail flags
- `--turbulence 0.8 --turb-octaves 4`: multi-octave curl-noise force inside the fluid -> fine filaments of the other colour inside each region, not just big blobs.
- `--wave-octaves 5`: harmonics in the sheet height (small ripples on the big rolls).
- `--size-var 0.25`: log-normal sphere radii; plus per-sphere brightness and hue jitter.
- Defaults: separation 0.0032 (~200k spheres), grid up to 200, focus 0.5 / aperture 34 so the in-focus band shows the fine marbling.
