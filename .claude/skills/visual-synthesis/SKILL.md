---
name: visual-synthesis
description: Use when asked to make or edit generative video or images — point clouds from a photo/video or depth map, curl-noise particles, procedural grass, glossy chrome/twisted surfaces, datamosh/glitch, fluid / marbling / paint simulations, bokeh macro particles, audio-reactive visuals, grain "matter" fields, TouchDesigner-style (TOP/SOP/POP) looks, Instagram reels/visuals from a tutorial — or to port a TouchDesigner, Houdini, Unity or shader tutorial into a working render. Covers choosing between local TouchDesigner and code-only (numpy + ffmpeg) rendering.
---

# Visual Synthesis (動画編集・画像生成)

TouchDesigner-style generative visuals, built either **in TouchDesigner on the user's machine** or **as code only** (Python + numpy + ffmpeg, CPU, no GUI software). Every method here exists in both forms with the same parameter names, so a result can move between them.

## Step 1 — pick the route (decide before writing anything)

Check these in order; the first match wins.

| Situation (observable) | Route |
|---|---|
| User asks for live / interactive / realtime output (camera, audio-reactive, projection, MIDI) | **TouchDesigner** — code can't do realtime |
| An attached machine has TouchDesigner (`TouchDesigner.exe` / `/Applications/TouchDesigner.app`) **and** the job is heavy: > 1M points per frame, PBR/raytraced look, > 30 s at 1080p, or the user wants a `.toe` to keep tweaking | **TouchDesigner** (see `td/README.md`) |
| Anything else — offline render of a still or a short clip, cloud session, no machine attached, TD not installed | **Code only** with `scripts/` (this is the default) |

Code-only render cost on a 4-core cloud CPU (measured, 720×900 unless noted): texture points 0.7 s/still · grass 2–3 s/frame · glossy 6–18 s/frame · curl particles ~0.4 s/frame · datamosh ~15 fps · point-cloud lines ~6 fps · wavy sheets ~3 s/frame · text sweep ~1 s/frame · FLIP marble 1.3 s/frame (540×676) · fluid paint 0.4 s/frame (540×676) · depth points ~1 s/frame · gravity cells ~0.1–1 s/frame · prism sparkle ~25 s/frame (use `--range` chunks in parallel) · video to 3D ~3 s/frame at 1080×1350 + 0.4 s/frame depth (needs `pip install onnxruntime`; the Depth Anything model, ~100 MB, downloads from github.com on first use). For a 1080×1350, 6 s reel expect 1–30 min. If an estimate exceeds ~30 min, either lower `--ssaa`/`--quality`/size for a preview first, or switch to the TD route when a machine has it.

To check for TD on an attached machine, run the check there (`_host`), never in this container: Windows `where /r "C:\Program Files\Derivative" TouchDesigner.exe`, macOS `ls /Applications | grep -i touchdesigner`.

## Step 2 — pick the method

| Want | Method | Script | TD core nodes |
|---|---|---|---|
| Photo/video → 3D point cloud, colours from the image | 01 Texture lookup | `texture_lookup_points.py` | Grid POP → Lookup Texture POP |
| Fluid swirl / smoke-like dissolve of points | 02 Curl noise | `curl_noise_particles.py` | Noise ×3 → curl → Feedback POP |
| Wind-blown field of grass/hair/fur, flowers | 03 Living grass | `living_grass.py` | Line → Pattern → Copy → Noise(curl3d) → LineSmooth |
| Chrome / glossy twisted ribbon sculpture | 04 Glossy surface | `glossy_surface.py` | Pattern → Copy → Skin → Twist → PBR |
| Glitch smear, pixels dragged by motion | 05 Datamosh | `datamosh.py` | opticalFlow → GLSL Multi ↔ Feedback |
| 3D scan (.ply) as particles with threads of lines | 06 Point-cloud lines | `point_cloud_lines.py` | Point File In → Particle POP → Line Break POP |
| Soft glowing silk / aurora ribbons blowing in wind | 07 Wavy particles | `wavy_particles.py` | Particle POP → Math Mix (PartLifeNormalized) |
| Text / logo dissolving into particles behind a sweep line | 08 Particle sweep | `text_sweep.py` | Text TOP → TOP to POP → Delete → Particle → Group P(0)<slider → Noise |
| Two-colour glossy beads marbled by a fluid, macro hex bokeh (Houdini FLIP look) | 09 FLIP marble | `fluid_marble.py` | Houdini: Points from Volume → Group (bbox) → FLIP + sphere colliders → Redshift DOF · TD: fluid GLSL feedback → Lookup Texture POP |
| Oil-paint / marbled-stone fluid blown by a wind map, with relief shading | 10 Maelstrom paint | `fluid_paint.py` | UV → Displace ×4 → Ramp → wind map → fluid (Feedback + Displace) → Normal Map → Phong → grade |
| One image + depth map → 3D point figure that breathes / frays to the beat | 11 Depth points (audio) | `depth_points.py` | Level → Threshold → TOP to POP → Noise ← Audio Analysis (kick/snare) → Delete layers → Bloom |
| Grainy microscope "matter": gravity wells open cells with dense rims | 12 Gravity cells | `gravity_cells.py` | Attribute POP → (Keyboard/LFO → Math) → radial push → Lookup + Ramp → Phong point sprites |
| Turn a video/photo itself into 3D: per-frame AI depth → solved camera → fly-through over a grid floor, cyber HUD + SFX on events | 13 Video to 3D | `video_to_3d.py` | Depth Anything (TOP) → TOP to POP → Point Transform → Camera COMP keyframes + Grid SOP → HUD TOPs · Blender: point cloud + camera |
| Footage shot through a hand-held cut crystal (prisming): soft overlapping ghosts, silky streaks, rainbow fringes, pearly veil — physically based | 14 Prism sparkle | `prism_sparkle.py` | GLSL ray refraction (Snell ×2, Sellmeier dispersion, aperture samples) or Blender/Karma spectral render |

Watch `samples/NN-*.mp4` (poster: `.jpg`) to see what each method's defaults look like before choosing; `samples/README.md` lists the command for each. Regenerate all with `bash scripts/make_samples.sh`.

Read `methods/NN-*.md` for the method you use: it has the TD (or Houdini) network with the tutorial's parameter values, the code flag for each, and tuning notes. Methods chain: 01's colours seed 02's particles; any output can go through 05.

**User footage as material:** every script takes `--input image|video` (01, 02, 05, 06, 08, 11 natively; 03 grass colours, 04 chrome reflects it, 07 ribbon colours, 09 the picture gets marbled, 10 it becomes the paint, 12 the grains reveal it, 13 it becomes the 3D scene, 14 it is refracted through the crystal). Video stays live where it can (03, 04, 07, 10, 11, 12 read frame *i* for output frame *i*) via `vslib.FrameSource`, which also applies phone rotation metadata. For a portrait reel from landscape footage, crop once first (`ffmpeg -i in.mp4 -vf "crop=ih*4/5:ih,scale=720:900" -c:a aac src.mp4`) and feed `src.mp4` to everything; 11 takes `--audio src.mp4` to react to the clip's own sound.

## Step 3 — run (code route)

```bash
S=.claude/skills/visual-synthesis/scripts       # run with python3, never by bare path
pip install numpy pillow                         # ffmpeg must be on PATH; opencv-python-headless optional (05 is better with it)
python3 $S/texture_lookup_points.py --input photo.jpg --out still.png
python3 $S/texture_lookup_points.py --input photo.jpg --out orbit.mp4 --frames 150 --orbit 35
python3 $S/curl_noise_particles.py  --input photo.jpg --out swirl.mp4 --seconds 6
python3 $S/living_grass.py          --out grass.mp4 --seconds 6
python3 $S/glossy_surface.py        --out glossy.mp4 --seconds 6 --quality 1   # preview, then --quality 2
python3 $S/datamosh.py              --input clip.mp4 --out mosh.mp4 --mosh-at 2.0
python3 $S/point_cloud_lines.py     --ply scan.ply --out lines.mp4 --rotate -90,0,0 --mono
python3 $S/wavy_particles.py        --out wavy.mp4 --seconds 8 --palette ice
python3 $S/text_sweep.py            --text "風を\n感じる" --out sweep.mp4
python3 $S/fluid_marble.py          --out marble.mp4 --seconds 6               # --input clip.mp4 marbles your picture
python3 $S/fluid_paint.py           --out paint.mp4 --seconds 8                # --show warp|color|wind|normal per stage
python3 $S/depth_points.py          --input photo.jpg --depth depth.png --audio song.mp3 --out reel.mp4
python3 $S/gravity_cells.py         --out cells.mp4 --seconds 8
python3 $S/prism_sparkle.py         --input clip.mp4 --out prism.mp4                                  # --show coverage|source
python3 $S/video_to_3d.py           --input clip.mp4 --out cloud3d.mp4 --depth-cache clip_depth.npz   # --show depth first
```

Every script: `--help` lists all flags; `.png` output = one still, `.mp4` = H.264 yuv420p (plays on Instagram/phones); default size 1080×1350 (IG portrait), `--size 1080x1920` for Reels/Stories.

Long single-threaded renders (14, 04, 07): split into frame ranges and run in parallel (each process keeps the clip in memory, ~1–2 GB):
`for r in 0:63 63:126 126:189 189:249; do python3 $S/prism_sparkle.py --input c.mp4 --out part_${r%%:*}.mp4 --range $r & done; wait`, then `ffmpeg -f concat -safe 0 -i list.txt -i c.mp4 -map 0:v -map 1:a? -c:v libx264 -crf 20 -c:a aac -shortest out.mp4`.

Workflow that keeps cost down:
1. Render **one still** first (`--out x.png`) and look at it (Read the PNG). Fix framing/exposure there.
2. Then a short low-res clip (`--size 540x675 --seconds 2`), then the final.
3. Keep renders and scratch in the scratchpad; put only deliverables the user asked for in the project.

## Detail pass — what separates a pro render from "only the big flow"

A first port usually gets the large motion right and looks amateur: one noise scale, identical instances, too few points. Before calling a render done, check all four:

| Layer | Do | Where it already exists |
|---|---|---|
| Harmonics | every noise/flow is fBm, 4–6 octaves (lacunarity ~2.1, gain 0.5–0.6): big shapes carry small detail | `vslib.fine_noise(octaves=)`, `vslib.fbm`, `CurlField(octaves=)`; 09 `--turbulence --wave-octaves`, 10 `--warp-octaves`, 12 `--mottle` |
| Per-instance randomness | no two elements alike: log-normal size/brightness, hue jitter, per-element phase, sway with 2–3 harmonics | 09 `--size-var`, 11 log-normal grain, 03 3-harmonic sway, 12 wells with 3 path harmonics + `--micro` vesicles |
| Multi-scale structure | small copies of the main feature between the big ones; secondary rings/edges | 12 vesicles + `--halo` membrane, 05 `--multiscale` block partition, 04 `--micro` relief |
| Density & resolution | final at 1080×1350, enough elements that single dots never read (≥ 3–8 per pixel for grain, 200k–1M particles) | defaults raised: 01 360k pts, 02 250k, 06 220k, 07 900k, 08 260k, 09 ~200k spheres, 11 grid 1000, 12 8/px |

Plus micro motion: a high-frequency, low-amplitude layer on everything (11 "micro shiver", 01 harmonics on the wave) so nothing sits frozen between the big moves. Judge detail on a full-resolution still crop, not on a thumbnail.

## Step 4 — porting a new tutorial (TD, Houdini, Unity, Shadertoy …)

When the user sends another tutorial, add it as a new method the same way:
1. Write the tutorial as a list of **what must happen** (data in → operation → data out), ignoring the platform — e.g. datamosh became "motion vectors → displace UV → recycle pixels → blend → quantize blocks → per-block noise".
2. Map each line to a TD operator *and* a numpy operation (`scripts/vslib.py` already has: texture sampling with TD extend modes, Perlin/curl noise, camera projection, point/surfel splatting with z-buffer, hole fill, glow, depth of field, Level, Ramp, video read/write, PLY read/export).
3. Implement as `scripts/<name>.py` with flags named after the TD parameters; add `methods/NN-<name>.md` and a row in the Step 2 table.
4. Verify: render a still, look at it, compare against the tutorial's screenshot; run one numeric check where the method has an invariant (e.g. `curl_noise_particles.py --check-div` shows div ≈ 0 for curl vs ≈ 3 for gradient; `fluid_marble.py --check-div` shows the pressure projection works).
5. Give multi-stage tutorials a `--show <stage>` flag (see `fluid_paint.py`) so each captioned stage can be compared on its own, and debug a simulation top-down in 2D before judging the 3D render.
6. For looks that come from a physical process (glass, water, lenses, light), research the physics first and list each visible phenomenon with its cause; implement the causes, not the appearances (see `methods/14-prism-sparkle.md`: four filter-stack attempts failed, the optics model matched at once).
7. Render a 4 s sample into `samples/` (add the job to `make_samples.sh`, recompress grainy clips harder: crf 36) and a row in `samples/README.md`.

**Reading a tutorial video.** Extract one frame per second (`ffmpeg -i tut.mp4 -vf fps=1,scale=480:-1 f_%03d.jpg`), tile them into one contact sheet and Read it; crop and Read full-res frames where parameter panels are visible. Node names tell the platform: `flipsolver`, `pointsfromvolume`, `attribwrangle`, `dopnet`, Redshift = **Houdini**; three-letter tiles (`Nul`, `Geo`, `TTo`, `Lkt`) = TouchDesigner.

**Porting from Houdini.** No Houdini here, so map to the closest cheap equivalent and say so: FLIP / Pyro → `vslib.Fluid2D` (2D stable fluids, exact FFT projection, colliders, external force) with particles or UVs advected through it — a 3D FLIP on CPU is far too slow; Points from Volume → jittered grid; Group by bounding box → attribute mask; Redshift/Karma DOF → `render_spheres_bokeh` (opaque spheres, hexagon bokeh) or `render_particles_3d` (additive). In TD the same fluid is a GLSL feedback network + Lookup Texture POP.

`vslib.py` also has (added with 09–12): `Fluid2D`, `splat_spheres`, `render_spheres_bokeh`, `hex_kernel`, `fft_convolve`, `read_audio`, `audio_bands` (kick/snare envelopes with lag), `synthetic_beat`, `FrameSource`, `cover_uv`; with 13: `DepthAnything` (monocular depth, ONNX on CPU), `fetch_depth_model`, `normalize_disparity`. Any method that wants a real depth map (01, 11) can take one made by `DepthAnything` instead of `--depth luma`.

## Common mistakes

| Symptom | Cause → fix |
|---|---|
| Image upside down / mirrored when sampling | TD UV has v=0 at the **bottom**; `vslib.sample_texture` already follows TD — don't flip again |
| Additive points blow out to white or go dark when grid size changes | Use the density-normalised `gain` (≈1–1.5), not a raw multiplier |
| Particles clump into dots / tear open holes | Using a gradient or raw noise as velocity; velocity must be `curl(ψ)` (div = 0) |
| Glossy surface shows dot/moire pattern | Surfels too sparse: raise `--quality` (2 is clean) |
| Particles look flat / 2D | Add depth cues: `vslib.render_particles_3d` (perspective size, fog, depth-of-field slices) + camera orbit/dolly; give flat sources (text, images) z thickness |
| Noise "doesn't shake" | Noise sampled at the particle's current world position is a static field the particles slide through. Sample it in the particle's own coordinates (rest position / emit id) + time, and check the offset is ≥ 10 px on screen |
| Particles look hard, dotted, "digital" | Add softness: life fade, motion streaks, stacked bloom + tonemap (`wavy_particles.py` defaults, or `--soft 1` on 02); wind feel = constant drift + gusts (`--wind`, `--gust`) |
| Datamosh does nothing | Source has no motion (still shots) or the I-frame reset is too frequent; use moving footage, `--iframe-every 0` |
| Fluid swirls never settle / particles bunch up, div stays high | Jacobi pressure with too few iterations or mismatched stencils; use `Fluid2D.project` (exact FFT) and check `--check-div` |
| Empty voids trailing moving colliders | Don't push particles out of colliders; the collider velocity in the grid carries them |
| Advected colour goes blurry, or rainbow noise with BFECC/MacCormack | Advect UV coordinates (flow map, two phases cross-faded) and look the colour up — `fluid_paint.py` |
| Upward force in a closed box only makes round vortices | Move the dye with the wind map directly (inflow/outflow); let the fluid add only eddies |
| Bokeh looks like blur, not discs | Discs need HDR highlights (`spec`, sparkle `glint`) and a blade kernel; layered DOF must blur colour AND coverage per layer |
| Saturated colour turns pink/washed on spheres | White rim/fresnel light; tint the rim by the base colour, lower exposure |
| Gravity voids are hard black discs with a razor rim | The radial map folds (rim > ~1.2); keep rim ≤ 1, spread the push per grain, leave a few grains inside |
| Landscape footage looks tiny in a portrait render | Crop to 4:5 first, or raise `--zoom`; `cover_uv` does centre-crop for colour lookups |
| Video-to-3D looks like a flat textured sheet | Points too big (`--point-size` ≤ 0.7 shows the points), camera never leaves the source view (needs ≥ 30° yaw / pull back), or `--far` too small for a deep scene |
| Process killed while rendering 13 in parallel | each holds all frames + depth: ≤ 2 at a time, or lower `--grid` |
| Prism / crystal / glass look stays "fake" however many blurs and overlays are stacked | Simulate the optics instead (method 14): the glass is out of focus but the scene is in focus (facet coverage = mask ∗ aperture), deviation from Snell's law, colour from a real dispersion formula, streaks from curvature across the aperture, veil from Fresnel loss, sparkle from HDR highlights |
| Sparkle / bokeh look "artificial" (stock overlay) | Uniform discs with bright rims and 4-point star crosses read as a stock overlay. Derive glints from the image's own light (edge highlights × flicker noise), streak them along a flow field, and use soft-edged round apertures |
| `Permission denied` running a script | Call through `python3`, not the bare path |
| ffmpeg not found | `apt-get install -y ffmpeg` (cloud) or install on the user's machine |
