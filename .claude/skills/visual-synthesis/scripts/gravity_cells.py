#!/usr/bin/env python3
"""Method 12 — Gravity cells / 'matter' (code-only port of sarv.vj's TD 'gravité' exploration).

Look: a dense, grainy field of millions of particles, grey like an electron-microscope image. Moving
gravity wells (repellers) push the grains away, opening dark voids ringed by a compressed bright rim:
the field reads as living cells that drift, swell, merge and split.

TD network (tutorial screenshot)                      code equivalent here
  Attribute POP (rest position, random per point)     rest positions on a jittered grid, per-grain brightness
  Keyboard In CHOP / LFO CHOP -> Math CHOP            wells move on slow noise paths, radius breathes with an LFO
     -> well positions / strength                        (--wells, --radius, --breathe, --lfo)
  displacement (gravity) in POPs                      each well maps r -> r + R*exp(-(r/R)^2*k): a void of radius
                                                         ~R with grains piled into a dense rim (--rim)
  Lookup Texture POP + Ramp TOP (Lkt, Rmp)            grey ramp by local density / depth (--palette)
  Convert -> Geo + Phong MAT + Point Sprite           additive grain sprites, light falloff across the plate (--light)
  Camera / Light / Render / Rectangle                 slight 3D: the field sags into each well (z) -> shading

Examples:
  python3 gravity_cells.py --out cells.png
  python3 gravity_cells.py --out cells.mp4 --seconds 8 --wells 9
  python3 gravity_cells.py --out cell.png --wells 1 --radius 0.22          # the single-cell close-up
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

PALETTES = {
    "micro": [(0.0, (0.02, 0.02, 0.02)), (0.5, (0.42, 0.42, 0.42)), (1.0, (0.95, 0.95, 0.95))],
    "sepia": [(0.0, (0.03, 0.02, 0.01)), (0.5, (0.45, 0.38, 0.30)), (1.0, (0.98, 0.93, 0.84))],
    "cyan":  [(0.0, (0.00, 0.02, 0.04)), (0.5, (0.20, 0.42, 0.50)), (1.0, (0.85, 0.98, 1.00))],
}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--density", type=float, default=8.0, help="grains per output pixel")
    p.add_argument("--wells", type=int, default=12, help="number of gravity wells (cells)")
    p.add_argument("--radius", type=float, default=0.06, help="mean void radius (fraction of frame width)")
    p.add_argument("--radius-var", type=float, default=0.5, help="random spread of radii")
    p.add_argument("--micro", type=int, default=60, help="small satellite wells (vesicles)")
    p.add_argument("--micro-size", type=float, default=0.22, help="vesicle radius relative to --radius")
    p.add_argument("--halo", type=float, default=0.5, help="outer membrane ring strength")
    p.add_argument("--mottle", type=float, default=0.35, help="multi-octave cloudy brightness of the plate")
    p.add_argument("--rim", type=float, default=1.0, help="rim sharpness: higher = thinner, denser rim (>1.2 folds into a hard line)")
    p.add_argument("--softness", type=float, default=0.45, help="spread of the per-grain push (soft halo vs hard disc)")
    p.add_argument("--leak", type=float, default=0.1, help="fraction of grains that stay inside the voids")
    p.add_argument("--breathe", type=float, default=0.3, help="radius LFO depth")
    p.add_argument("--lfo", type=float, default=0.25, help="radius LFO frequency (Hz)")
    p.add_argument("--drift", type=float, default=0.05, help="well drift speed (frame widths / s)")
    p.add_argument("--cluster", type=float, default=0.6, help="0 = wells spread out, 1 = clumped in the centre")
    p.add_argument("--sag", type=float, default=0.6, help="how much each well dents the plate (shading)")
    p.add_argument("--light", type=float, default=0.45, help="light falloff across the plate")
    p.add_argument("--grain", type=float, default=0.35, help="per-grain brightness spread")
    p.add_argument("--shimmer", type=float, default=0.25, help="per-frame grain jitter in pixels")
    p.add_argument("--palette", default="micro", choices=sorted(PALETTES))
    p.add_argument("--input", help="image/video: grain brightness (and colour with --color image) follows it")
    p.add_argument("--color", default="mono", choices=["mono", "image"])
    p.add_argument("--input-mix", type=float, default=0.8, help="how strongly the --input modulates the grains")
    p.add_argument("--gain", type=float, default=0.7)
    p.add_argument("--contrast", type=float, default=1.1)
    p.add_argument("--seed", type=int, default=8)
    return p.parse_args(argv)


class Wells:
    """Main wells (cells) + many small satellite wells (vesicles). Paths are sums of 3 sine harmonics each,
    so motion has slow drift AND small jitter, not one smooth orbit."""

    def __init__(self, a, rng, aspect):
        k, m = a.wells, a.micro
        self.a, self.aspect = a, aspect
        spread = (1 - a.cluster) * 0.45 + 0.12
        c_main = np.stack([0.5 + rng.normal(0, spread, k), (0.5 + rng.normal(0, spread, k)) * aspect], 1)
        if k == 1:
            c_main[:] = (0.5, 0.5 * aspect)
        c_micro = np.stack([rng.uniform(-0.05, 1.05, m), rng.uniform(-0.05, 1.05, m) * aspect], 1)
        self.c0 = np.concatenate([c_main, c_micro]).reshape(-1, 2)
        self.r0 = np.concatenate([a.radius * np.exp(rng.normal(0, a.radius_var, k)),
                                  a.radius * a.micro_size * np.exp(rng.normal(0, 0.4, m))])
        self.speed = np.concatenate([np.ones(k), np.full(m, 2.5)])          # vesicles wander faster
        n = k + m
        self.ph = rng.uniform(0, 6.283, (n, 3, 3))
        self.fr = rng.uniform(0.5, 1.5, (n, 3, 3)) * np.array([1.0, 2.7, 6.9])[None, None, :]
        self.amp = np.array([1.0, 0.35, 0.12])

    def at(self, t):
        a = self.a
        d = a.drift / 0.6 * 0.6
        off = np.zeros_like(self.c0)
        for h in range(3):                                                   # 3 harmonics per axis
            for ax in range(2):
                off[:, ax] += self.amp[h] * np.sin(t * 0.6 * self.speed * self.fr[:, ax, h] + self.ph[:, ax, h])
        c = self.c0 + d * off / (self.speed[:, None] ** 0.5)
        lfo = sum(self.amp[h] * np.sin(6.283 * a.lfo * t * self.fr[:, 2, h] + self.ph[:, 2, h]) for h in range(3))
        r = self.r0 * (1 + a.breathe * lfo / 1.47)
        return c, r


def displace(P, centers, radii, rim, scale, halo=0.0):
    """Gravity push: r -> r + s * R * exp(-(r/R)^2 * rim). Points near the centre are thrown to ~R and pile up
    into a rim (density spikes there), points far away barely move. Applied well by well. Returns P, sag.
    s = per-grain push scale: its spread blurs the rim, grains with small s stay inside -> fuzzy dark core."""
    Q = P.copy()
    sag = np.zeros(len(P), np.float32)
    for (cx, cy), R in zip(centers, radii):
        idx = np.arange(len(P))
        d = Q[idx] - np.array([cx, cy], np.float32)
        r = np.sqrt((d * d).sum(1)) + 1e-6
        near = r < R * 3.5
        idx, d, rn = idx[near], d[near], r[near]
        push = scale[idx] * R * np.exp(-(rn / R) ** 2 * rim)
        if halo > 0:                                                         # outer membrane: 2nd, softer ring
            push += halo * scale[idx] * R * 0.5 * np.exp(-((rn - 1.6 * R) / (0.35 * R)) ** 2)
        Q[idx] += d / rn[:, None] * push[:, None]
        sag[idx] += np.exp(-(rn / (R * 1.6)) ** 2)
    return Q, sag


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    aspect = H / W
    rng = np.random.default_rng(a.seed)
    n = int(W * H * a.density)
    # rest positions slightly beyond the frame so pushed grains never leave holes at the borders
    P0 = np.stack([rng.uniform(-0.08, 1.08, n), rng.uniform(-0.08, 1.08, n) * aspect], 1).astype(np.float32)
    bright = np.clip(1 + rng.normal(0, a.grain, n), 0.05, None).astype(np.float32)
    if a.mottle > 0:                       # microscope mottling: multi-octave cloudiness carried by each grain
        pm = vslib.Perlin3(a.seed + 3)
        mot = vslib.fbm(pm, P0[:, 0] * 5, P0[:, 1] * 5, np.zeros(n, np.float32), 6, 2.2, 0.6)
        bright *= np.clip(1 + a.mottle * mot, 0.1, None).astype(np.float32)
    push_scale = rng.uniform(1 - a.softness, 1 + 0.3 * a.softness, n).astype(np.float32)
    push_scale[rng.random(n) < a.leak] *= 0.3                                        # grains left inside the void
    wells = Wells(a, rng, aspect)
    # displacement field on a grid (half output res), warped well by well, then interpolated per grain:
    # 11.6M grains x 72 wells directly = 30 s/frame; field + interpolation ~1-2 s, same look.
    gx_n, gy_n = max(64, W // 2), max(64, H // 2)
    gx = np.linspace(-0.08, 1.08, gx_n, dtype=np.float32)
    gy = np.linspace(-0.08, 1.08, gy_n, dtype=np.float32) * aspect
    GX, GY = np.meshgrid(gx, gy)
    G0 = np.stack([GX.ravel(), GY.ravel()], 1)
    ones = np.ones(len(G0), np.float32)
    fx_ = (P0[:, 0] + 0.08) / 1.16 * (gx_n - 1)
    fy_ = (P0[:, 1] / aspect + 0.08) / 1.16 * (gy_n - 1)

    def interp(F):
        """Bilinear lookup of a (gy_n, gx_n, C) field at every grain's rest position."""
        x = np.clip(fx_, 0, gx_n - 1.001)
        y = np.clip(fy_, 0, gy_n - 1.001)
        i, j = x.astype(np.int64), y.astype(np.int64)
        u, v = (x - i)[:, None], (y - j)[:, None]
        return ((F[j, i] * (1 - u) + F[j, i + 1] * u) * (1 - v) + (F[j + 1, i] * (1 - u) + F[j + 1, i + 1] * u) * v)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    light = 1 - a.light * np.clip((1 - xx / W) * 0.8 + (yy / H) * 0.4 - 0.2, 0, 1)   # plate lit from top-right
    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    ramp = PALETTES[a.palette]
    src = vslib.FrameSource(a.input, 480, a.fps) if a.input else None
    print(f"[gravity_cells] {n:,} grains, {a.wells} wells, {total} frame(s)", file=sys.stderr)
    t0 = time.time()
    for i in range(total):
        t = i / a.fps
        c, r = wells.at(t)
        Gq, gsag = displace(G0, c, r, a.rim, ones, a.halo)
        F = np.concatenate([Gq - G0, gsag[:, None]], 1).reshape(gy_n, gx_n, 3)
        Fi = interp(F)
        P = P0 + Fi[:, :2] * push_scale[:, None]                      # per-grain push scale: soft halo, leaks
        sag = Fi[:, 2]
        px = P[:, 0] * W + rng.normal(0, a.shimmer, n)
        py = P[:, 1] / aspect * H + rng.normal(0, a.shimmer, n)
        ok = (px >= 0) & (px < W) & (py >= 0) & (py < H)
        lin = py[ok].astype(np.int64) * W + px[ok].astype(np.int64)
        # each grain is shaded by how deep it sits in its well (Phong on the dented plate): deeper = darker
        w = bright[ok] * (1 - 0.65 * np.clip(sag[ok] * a.sag, 0, 1))
        if src is not None:                                   # grains carry the picture from their REST position
            u, v = vslib.cover_uv(P0[ok, 0], P0[ok, 1] / aspect, W / H, src.aspect)
            c = src.sample(u, v, i)
            lum = vslib.luminance(c)
            w = w * ((1 - a.input_mix) + a.input_mix * lum * 1.6)
        acc = np.bincount(lin, weights=w, minlength=W * H).reshape(H, W) / a.density
        img = acc * a.gain * light
        img = 0.5 + (img - 0.5) * a.contrast
        if src is not None and a.color == "image":
            chroma = np.stack([np.bincount(lin, weights=w * c[:, k] / (lum + 1e-3), minlength=W * H)
                               for k in range(3)], -1).reshape(H, W, 3)
            chroma /= (np.bincount(lin, weights=w, minlength=W * H).reshape(H, W, 1) + 1e-6)
            img = np.clip(img, 0, 1)[..., None] * np.clip(chroma, 0, 2)
        else:
            img = vslib.ramp(np.clip(img, 0, 1), ramp)
        img = img * 0.85 + vslib.box_blur(img, max(1, W // 400)) * 0.15             # soft sprite falloff
        frame = vslib.to_uint8(img)
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(time.time() - t0) / (i + 1):.2f} s/frame", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[gravity_cells] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
