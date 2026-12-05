---
name: visual-synthesis
description: Use when asked to make or edit generative video or images — point clouds from a photo/video, curl-noise particles, procedural grass, glossy chrome/twisted surfaces, datamosh/glitch, TouchDesigner-style (TOP/SOP/POP) looks, Instagram reels/visuals from a tutorial — or to port a TouchDesigner, Unity or shader tutorial into a working render. Covers choosing between local TouchDesigner and code-only (numpy + ffmpeg) rendering.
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

Code-only render cost on a 4-core cloud CPU (measured, 720×900): texture points 0.7 s/still · grass 2–3 s/frame · glossy 6–18 s/frame · curl particles ~0.4 s/frame · datamosh ~15 fps · point-cloud lines ~6 fps · wavy sheets ~3 s/frame · text sweep ~1 s/frame. For a 1080×1350, 6 s reel expect 1–30 min. If an estimate exceeds ~30 min, either lower `--ssaa`/`--quality`/size for a preview first, or switch to the TD route when a machine has it.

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

Watch `samples/NN-*.mp4` (poster: `.jpg`) to see what each method's defaults look like before choosing; `samples/README.md` lists the command for each. Regenerate all with `bash scripts/make_samples.sh`.

Read `methods/NN-*.md` for the method you use: it has the TD network with the tutorial's parameter values, the code flag for each, and tuning notes. Methods chain: 01's colours seed 02's particles; any output can go through 05.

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
```

Every script: `--help` lists all flags; `.png` output = one still, `.mp4` = H.264 yuv420p (plays on Instagram/phones); default size 1080×1350 (IG portrait), `--size 1080x1920` for Reels/Stories.

Workflow that keeps cost down:
1. Render **one still** first (`--out x.png`) and look at it (Read the PNG). Fix framing/exposure there.
2. Then a short low-res clip (`--size 540x675 --seconds 2`), then the final.
3. Keep renders and scratch in the scratchpad; put only deliverables the user asked for in the project.

## Step 4 — porting a new tutorial (TD, Unity, Shadertoy …)

When the user sends another tutorial, add it as a new method the same way:
1. Write the tutorial as a list of **what must happen** (data in → operation → data out), ignoring the platform — e.g. datamosh became "motion vectors → displace UV → recycle pixels → blend → quantize blocks → per-block noise".
2. Map each line to a TD operator *and* a numpy operation (`scripts/vslib.py` already has: texture sampling with TD extend modes, Perlin/curl noise, camera projection, point/surfel splatting with z-buffer, hole fill, glow, depth of field, Level, Ramp, video read/write, PLY read/export).
3. Implement as `scripts/<name>.py` with flags named after the TD parameters; add `methods/NN-<name>.md` and a row in the Step 2 table.
4. Verify: render a still, look at it, compare against the tutorial's screenshot; run one numeric check where the method has an invariant (e.g. `curl_noise_particles.py --check-div` shows div ≈ 0 for curl vs ≈ 3 for gradient).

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
| `Permission denied` running a script | Call through `python3`, not the bare path |
| ffmpeg not found | `apt-get install -y ffmpeg` (cloud) or install on the user's machine |
