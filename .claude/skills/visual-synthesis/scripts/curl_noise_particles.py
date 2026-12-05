#!/usr/bin/env python3
"""Method 02 — Curl-noise particle advection (code-only port of a TD curl-noise POP/particle network).

v = curl(psi)  =>  div(v) = 0  (incompressible): particles swirl like fluid without clumping
into sinks or tearing open voids, and without a Navier-Stokes solver.

Pipeline (same order as the TD network):
  seed points (+ colours from Method 01 texture lookup)   ~ Grid POP -> Lookup Texture POP
  -> velocity = curl of 3 noise potentials                 ~ Noise POP x3 / curl GLSL
  -> integrate positions (RK2) every frame                  ~ Feedback POP / Particle POP
  -> render points, optional trails (feedback decay)        ~ Render TOP -> Feedback TOP
  -> MP4 / PNG

Examples:
  python3 curl_noise_particles.py --input photo.jpg --out swirl.mp4 --seconds 6
  python3 curl_noise_particles.py --input photo.jpg --out swirl.mp4 --noise perlin --trails 0.85
  python3 curl_noise_particles.py --out cloud.mp4 --seed-shape sphere --orbit 60
  python3 curl_noise_particles.py --input photo.jpg --out wrong.mp4 --field gradient   # sinks/sources demo
  python3 curl_noise_particles.py --check-div                                           # prints div(v) stats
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
from texture_lookup_points import make_grid, parse_wh  # noqa: E402


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", help="image/video whose first frame seeds + colours the particles")
    p.add_argument("--out", help=".mp4 (animation) or .png (single frame after --seconds)")
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=6)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--points", type=int, default=120000, help="approx particle count")
    p.add_argument("--seed-shape", default="image", choices=["image", "sphere", "cube"],
                   help="image = grid from texture (Method 01); sphere/cube = volume, white or textured")
    # field
    p.add_argument("--field", default="curl", choices=["curl", "gradient"], help="gradient = the 'wrong' field (div != 0)")
    p.add_argument("--noise", default="sines", choices=["sines", "perlin"], help="sines: analytic+fast, perlin: organic+slower")
    p.add_argument("--scale", type=float, default=1.6, help="noise frequency (higher = smaller eddies)")
    p.add_argument("--octaves", type=int, default=3)
    p.add_argument("--speed", type=float, default=0.22, help="units per second (plane spans 2 units)")
    p.add_argument("--evolve", type=float, default=0.15, help="how fast the field itself changes over time")
    p.add_argument("--substeps", type=int, default=1)
    p.add_argument("--respawn", type=float, default=0.0, help="fraction of particles reset to origin per second")
    p.add_argument("--seed", type=int, default=3)
    # look
    p.add_argument("--resample", action="store_true", help="re-lookup colour at the particle's current UV each frame")
    p.add_argument("--depth", type=float, default=0.15, help="initial luma Z displacement (Method 01)")
    p.add_argument("--trails", type=float, default=0.0, help="feedback decay 0..0.98 (streamlines); 0 = off")
    p.add_argument("--yaw", type=float, default=-10)
    p.add_argument("--pitch", type=float, default=15)
    p.add_argument("--orbit", type=float, default=20)
    p.add_argument("--fov", type=float, default=38)
    p.add_argument("--distance", type=float, default=0)
    p.add_argument("--mode", default="additive", choices=["additive", "opaque"])
    p.add_argument("--gain", type=float, default=1.3)
    p.add_argument("--point-size", type=float, default=1.0)
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--glow", type=float, default=0.3)
    p.add_argument("--wind", default="0,0,0", help="constant wind x,y,z added to the curl flow (units/s), e.g. 0.25,0.03,0")
    p.add_argument("--gust", type=float, default=0.0, help="0..1 wind strength breathing over time")
    p.add_argument("--soft", type=float, default=0.0, help="0..1 soft texture: motion streaks + stacked bloom + filmic roll-off")
    p.add_argument("--check-div", action="store_true", help="print divergence of curl vs gradient field and exit")
    return p.parse_args(argv)


def seed_points(a, tex, rng):
    th, tw = tex.shape[:2]
    aspect = tw / th
    if a.seed_shape == "image":
        rows = int(round((a.points / aspect) ** 0.5))
        cols = int(round(rows * aspect))
        pos, u, v = make_grid(cols, rows, aspect, 1.0, rng)
    else:
        n = a.points
        if a.seed_shape == "sphere":
            d = rng.normal(size=(n, 3)).astype(np.float32)
            d /= np.linalg.norm(d, axis=1, keepdims=True)
            pos = d * (rng.random((n, 1), dtype=np.float32) ** (1 / 3)) * 0.8
        else:
            pos = (rng.random((n, 3), dtype=np.float32) - 0.5) * 1.4
        u = np.clip(pos[:, 0] / 1.6 + 0.5, 0, 1)
        v = np.clip(pos[:, 1] / 1.6 + 0.5, 0, 1)
    rgba = vslib.sample_texture(tex, u, v)
    if a.seed_shape == "image":
        pos[:, 2] += (vslib.luminance(rgba) - 0.5) * a.depth * 2
    return pos.astype(np.float32), rgba.astype(np.float32), aspect


def check_div(a):
    rng = np.random.default_rng(0)
    p = (rng.random((4000, 3), dtype=np.float32) - 0.5) * 2
    for kind in ("sines", "perlin"):
        f = vslib.CurlField(kind, a.scale, a.octaves, a.seed)
        v = f.velocity(p.astype(np.float64)) if kind == "sines" else f.velocity(p)
        div_curl = f.divergence(p.astype(np.float64) if kind == "sines" else p, e=1e-3)
        e = 1e-3
        div_grad = np.zeros(len(p))
        for d in range(3):
            dp = np.zeros(3)
            dp[d] = e
            div_grad += (vslib.gradient_field_velocity(f, p + dp)[:, d] - vslib.gradient_field_velocity(f, p - dp)[:, d]) / (2 * e)
        vr = np.sqrt((v ** 2).sum(1).mean())
        gr = np.sqrt((vslib.gradient_field_velocity(f, p) ** 2).sum(1).mean())
        print(f"{kind:7s} curl:     |div|/|v| mean = {np.abs(div_curl).mean() / vr:.2e}")
        print(f"{kind:7s} gradient: |div|/|v| mean = {np.abs(div_grad).mean() / gr:.2e}")


def main(argv=None):
    a = parse_args(argv)
    if a.check_div:
        check_div(a)
        return
    if not a.out:
        raise SystemExit("--out is required")
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(a.seed)

    if a.input and Path(a.input).suffix.lower() in vslib.VIDEO_EXT:
        info = vslib.probe_video(a.input)
        sc = min(1.0, 960 / max(info["width"], info["height"]))
        tex = next(iter(vslib.VideoReader(a.input, int(info["width"] * sc) // 2 * 2, int(info["height"] * sc) // 2 * 2)))
    elif a.input:
        tex = vslib.read_image(a.input)
    else:
        tex = vslib.procedural_texture() if a.seed_shape == "image" else np.ones((4, 4, 4), np.float32)

    pos, rgba, aspect = seed_points(a, tex, rng)
    origin = pos.copy()
    field = vslib.CurlField(a.noise, a.scale, a.octaves, a.seed, evolve=a.evolve)
    vel_fn = (lambda p, t: field.velocity(p, t)) if a.field == "curl" else \
             (lambda p, t: vslib.gradient_field_velocity(field, p, t))
    v_rms = float(np.sqrt((vel_fn(pos[:5000], 0.0) ** 2).sum(1).mean())) or 1.0
    norm = a.speed / v_rms

    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps)))
    dist = a.distance or 1.25 / (np.tan(np.radians(a.fov) / 2) * min(W / H, 1.0))
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    print(f"[curl_noise_particles] {len(pos):,} particles  field={a.field}/{a.noise}  "
          f"{total} frames -> {out}", file=sys.stderr)

    dt = 1.0 / a.fps / a.substeps
    wind = np.array([float(x) for x in a.wind.split(",")], np.float32)
    gust = lambda t: 1.0 + a.gust * (0.4 * np.sin(t * 0.8) + 0.25 * np.sin(t * 2.1 + 1.1))  # noqa: E731
    prev_pos = None
    accum = None
    t0 = time.time()
    for i in range(total):
        t = i / a.fps
        prev_pos = pos.copy() if (a.soft > 0 and i > 0) else None   # for motion streaks
        for s in range(a.substeps):                         # RK2 (midpoint) advection
            ts = t + s * dt
            k1 = vel_fn(pos, ts) * norm
            k2 = vel_fn(pos + k1 * (dt / 2), ts + dt / 2) * norm
            pos += k2 * dt + wind * gust(ts) * dt
        if a.respawn > 0:
            m = rng.random(len(pos)) < a.respawn / a.fps
            pos[m] = origin[m]
        col = rgba
        if a.resample:
            m_ = max(aspect, 1.0)
            u = pos[:, 0] * m_ / aspect * 0.5 + 0.5
            v = pos[:, 1] * m_ * 0.5 + 0.5
            col = vslib.sample_texture(tex, u, v, extend="mirror")
        if not want_video and i < total - 1:
            continue
        k = i / max(total - 1, 1)
        cam = vslib.Camera(W * S, H * S, a.fov, dist, a.yaw + (k - 0.5) * a.orbit, a.pitch)
        n_streak = 1 + int(round(3 * a.soft)) if prev_pos is not None else 1
        img = None
        for j in range(n_streak):                          # streaks between last and current position
            f = j / max(1, n_streak - 1) if n_streak > 1 else 0.0
            pj = pos if n_streak == 1 else pos * (1 - f) + prev_pos * f
            xy, depth = cam.project(pj)
            cj = col if n_streak == 1 else col * (1.0 - 0.6 * f)
            im = vslib.splat_points(xy, depth, cj, W * S, H * S, mode=a.mode,
                                    point_size=max(1, round(a.point_size * S)), gain=a.gain)
            img = im if img is None else img + im
        img = img / n_streak
        img = vslib.downsample(img, S)
        if a.trails > 0:                                    # Feedback TOP: prev * decay + new
            accum = img if accum is None else np.maximum(img, accum * a.trails)
            img = accum
        if a.soft > 0:
            img = vslib.soft_bloom(img, radii=(max(1, W // 540), max(3, W // 180), max(8, W // 60)),
                                   weights=(0.6 * a.soft, 0.4 * a.soft, 0.3 * a.soft), core=1.0 - 0.4 * a.soft)
            img = vslib.tonemap(img, 1.0 + 1.5 * a.soft)
        else:
            img = vslib.glow(img, radius=max(2, W // 160), strength=a.glow)
        frame = vslib.to_uint8(img)
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(i + 1) / (time.time() - t0):.1f} fps", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[curl_noise_particles] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
