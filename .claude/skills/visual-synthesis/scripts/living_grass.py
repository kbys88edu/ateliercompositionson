#!/usr/bin/env python3
"""Method 03 — Living Grass (code-only port of the TD 'Line -> Pattern -> Copy -> Noise(curl3d)' grass).

TD network (SOP version)                          code equivalent here
  Line SOP (Divisions 24, Tz 0.3)                  blade = 24+ samples along height H
  Pattern SOP (Cycles 1 3.9 1, Phase Y t*0.1)      sine sway along the blade, phase animated
  Grid SOP 150x150 -> Copy SOP                     one blade per grid point (+ jitter)
  Group SOP P(2) > 0.168 -> Noise SOP curl3d       curl-noise wind, only above a height threshold
     (Period 2, Amp 0.125) -> Math SOP (x1,1,2)     weighted by height, Multiply 1,1,2
  LineSmooth SOP (filter 32)                       smoothstep weighting = smooth bend, no kinks
  Ramp TOP green/brown -> Lookup Texture (Color)   colour by height through a ramp
  Group P(2) > 0.25 + Delete every 2 -> Copy Box   flowers on some tall tips
  Phong MAT (spec 0.1, emit 0.2)                   height-based shading + small specular sparkle
  Render -> Level (gamma 1.5, contrast 1.25)       level()
  (+ Luma Blur with depth ramp)                    depth_of_field()

Examples:
  python3 living_grass.py --out grass.mp4 --seconds 6
  python3 living_grass.py --out grass.png --blades 220 --flowers 0.15
  python3 living_grass.py --out grass.mp4 --palette dusk --wind 1.6 --dof 0
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vslib  # noqa: E402
from texture_lookup_points import parse_wh  # noqa: E402

PALETTES = {  # ramp stops along blade height (Ramp TOP green/brown)
    "meadow": [(0.0, (0.10, 0.07, 0.03)), (0.25, (0.20, 0.25, 0.05)), (0.7, (0.42, 0.62, 0.12)), (1.0, (0.80, 0.90, 0.40))],
    "dusk":   [(0.0, (0.05, 0.03, 0.04)), (0.3, (0.25, 0.20, 0.10)), (0.8, (0.70, 0.55, 0.25)), (1.0, (1.00, 0.85, 0.55))],
    "mono":   [(0.0, (0.02, 0.02, 0.02)), (0.6, (0.45, 0.45, 0.45)), (1.0, (0.95, 0.95, 0.95))],
}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=6)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--blades", type=int, default=220, help="grid rows = cols (Grid SOP 150x150)")
    p.add_argument("--divisions", type=int, default=24, help="Line SOP divisions (shape resolution)")
    p.add_argument("--samples", type=int, default=0, help="render samples per blade (0 = auto)")
    p.add_argument("--height", type=float, default=0.3, help="blade height (Line Tz)")
    p.add_argument("--cycles", type=float, default=3.9, help="Pattern cycles along the blade")
    p.add_argument("--sway", type=float, default=0.02, help="Pattern amplitude")
    p.add_argument("--phase-speed", type=float, default=0.1, help="Phase Y = t * this")
    p.add_argument("--threshold", type=float, default=0.168, help="Group P(2) > V: only above this height bends")
    p.add_argument("--period", type=float, default=2.0, help="Noise period (1/frequency)")
    p.add_argument("--amp", type=float, default=0.125, help="Noise amplitude")
    p.add_argument("--multiply", default="1,1,2", help="Math SOP multiply on noise x,y,z")
    p.add_argument("--wind", type=float, default=1.0, help="how fast the wind field evolves")
    p.add_argument("--flowers", type=float, default=0.03, help="fraction of tall blades with a flower")
    p.add_argument("--flower-color", default="0.95,0.9,0.85")
    p.add_argument("--palette", default="meadow", choices=sorted(PALETTES))
    p.add_argument("--input", help="image/video: blades take their colour from it (Lookup Texture by base position)")
    p.add_argument("--yaw", type=float, default=20)
    p.add_argument("--pitch", type=float, default=9)
    p.add_argument("--orbit", type=float, default=8)
    p.add_argument("--fov", type=float, default=35)
    p.add_argument("--zoom", type=float, default=2.4)
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--dof", type=float, default=4, help="max blur radius px (0 = off)")
    p.add_argument("--gamma", type=float, default=1.5)
    p.add_argument("--contrast", type=float, default=1.25)
    p.add_argument("--bg", default="0.02,0.025,0.02")
    p.add_argument("--seed", type=int, default=1)
    return p.parse_args(argv)


def build_field(a, rng):
    n = a.blades
    gx, gz = np.meshgrid(np.linspace(-1, 1, n), np.linspace(-1, 1, n))
    base = np.stack([gx.ravel(), np.zeros(n * n), gz.ravel()], 1).astype(np.float32)
    base[:, [0, 2]] += (rng.random((n * n, 2)) - 0.5) * (2.0 / n) * 1.2      # break the grid
    h = (a.height * rng.uniform(0.6, 1.3, n * n)).astype(np.float32)
    phase = rng.uniform(0, 1, n * n).astype(np.float32)
    lean = rng.normal(0, 0.15, (n * n, 2)).astype(np.float32)                   # static lean per blade
    shade = rng.uniform(0.75, 1.15, n * n).astype(np.float32)
    flower = (rng.random(n * n) < a.flowers) & (h > a.height * 0.95)
    return base, h, phase, lean, shade, flower


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(a.seed)
    base, h, phase, lean, shade, flower = build_field(a, rng)
    nb = len(base)
    ns = a.samples or max(a.divisions, int(H * S * a.zoom / 40))                 # enough to look continuous
    s = np.linspace(0, 1, ns, dtype=np.float32)                                  # param along blade
    mul = np.array([float(x) for x in a.multiply.split(",")], np.float32)
    field = vslib.CurlField("sines", scale=1.0 / a.period * 2.0, octaves=4, seed=a.seed, evolve=0.25 * a.wind)
    ramp_stops = PALETTES[a.palette]
    flower_rgb = np.array([float(x) for x in a.flower_color.split(",")], np.float32)
    bg = [float(x) for x in a.bg.split(",")]

    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    print(f"[living_grass] {nb:,} blades x {ns} samples = {nb * ns:,} pts, {total} frame(s)", file=sys.stderr)

    # per-sample static data (blade-major layout: index = blade * ns + sample)
    S_ = np.tile(s, nb)
    B = np.repeat(np.arange(nb), ns)
    weight = np.clip((S_ * h[B] - a.threshold * h[B] / a.height * 0.5) / (h[B] * 0.6), 0, 1)
    weight = weight * weight * (3 - 2 * weight)                                  # smoothstep ~ LineSmooth
    col_static = vslib.ramp(S_, ramp_stops) * shade[B, None] * (0.35 + 0.65 * S_[:, None])
    src = vslib.FrameSource(a.input, 480, a.fps) if a.input else None
    ub, vb = (base[:, 0] + 1) / 2, (base[:, 2] + 1) / 2                         # field -> image uv (far = top)
    t0 = time.time()
    for i in range(total):
        t = i / a.fps
        if src is not None:                                                      # colour from the image/video
            col_static = (src.sample(ub, vb, i)[B] * 1.25 * shade[B, None]
                          * (0.25 + 0.75 * S_[:, None])).astype(np.float32)
        # Pattern: sine sway along the blade, phase animated (Phase Y = absTime.seconds * 0.1)
        arg = 6.283 * (a.cycles * S_ * 0.25 + phase[B] + t * a.phase_speed * 10)
        sway = a.sway * (np.sin(arg) + 0.35 * np.sin(2.7 * arg + 1.3 * phase[B])
                         + 0.15 * np.sin(6.1 * arg + 4.0 * phase[B])) / 1.5 * S_       # 3 harmonics: tip flutter
        # curl3d noise wind sampled at each blade's tip region (one sample per blade, cheap & coherent)
        tip = base + np.array([0, a.height, 0], np.float32)
        wind = field.velocity(tip * 1.0, t) * a.amp * mul                         # (nb, 3)
        wind /= max(1e-6, float(np.sqrt((wind ** 2).sum(1).mean())) / a.amp)
        bend = wind[B] * weight[:, None] + np.stack([lean[B, 0], np.zeros_like(S_), lean[B, 1]], 1) * (S_ * S_ * h[B])[:, None]
        pos = base[B] + np.stack([sway, S_ * h[B], np.zeros_like(S_)], 1) + bend
        pos[:, 1] -= 0.5 * (bend[:, 0] ** 2 + bend[:, 2] ** 2) / np.maximum(h[B], 1e-3)  # keep blade length ~const
        col = col_static.copy()
        if want_video or i == total - 1:
            pts, cols = pos, col
            if flower.any():                                                     # Copy Box SOP at tips
                fb = np.flatnonzero(flower)
                tips = pos[fb * ns + ns - 1]
                k = 24
                off = (rng.random((len(fb) * k, 3)) - 0.5) * 0.012
                pts = np.concatenate([pts, np.repeat(tips, k, 0) + off])
                cols = np.concatenate([cols, np.tile(flower_rgb, (len(fb) * k, 1))])
            rgba = np.concatenate([cols, np.ones((len(cols), 1), np.float32)], 1)
            pts = pts + np.array([0, -0.12, 0.35], np.float32)   # bring the near edge past the lens
            k_ = i / max(total - 1, 1)
            dist = 2.2 / (np.tan(np.radians(a.fov) / 2) * min(W / H, 1.0)) / a.zoom * 0.55
            cam = vslib.Camera(W * S, H * S, a.fov, dist, a.yaw + (k_ - 0.5) * a.orbit, a.pitch)
            xy, depth = cam.project(pts)
            img, zb = vslib.splat_points(xy, depth, rgba, W * S, H * S, mode="opaque",
                                         point_size=max(1, S), background=bg, return_depth=True)
            # Phong-ish specular sparkle on blade tips facing the light
            img = vslib.downsample(img, S)
            zb = zb[::S, ::S]
            if a.dof > 0:
                img = vslib.depth_of_field(img, zb, near_range=dist * 0.9, max_radius=int(a.dof))
            img = vslib.level(img, gamma=a.gamma, contrast=a.contrast)
            frame = vslib.to_uint8(img)
            if writer:
                writer.write(frame)
            else:
                Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(i + 1) / (time.time() - t0):.1f} fps", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[living_grass] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
