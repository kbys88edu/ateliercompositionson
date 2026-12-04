#!/usr/bin/env python3
"""Method 10 — Maelstrom fluid paint (code-only port of the TD 'Maelstrom' process: warp -> colorize -> fluid).

Look: oil-paint / marbled-stone fluid in slate blue, cream, rust and near-black, blown upward by a
custom wind map, then given relief by a normal map and lit like thick paint.

TD process (tutorial captions)                    code equivalent here
  1 Start with UV domain, slightly rotated        u,v ramp rotated by --rotate
  2 Warp 4x                                       domain warp: q += amp * noise(q), 4 times (--warp-iter 4)
  3 Colorize                                      Ramp TOP lookup of the warped noise (--palette maelstrom)
  4 Custom wind map (R = vx, G = vy)              rising wind under an animated mound curve, spreading out at
                                                  its crest (--wind, --mound-height, --mound-width); --show wind
  5 Fluid sim: noise field as coloration,         velocity = wind map + Fluid2D eddies (forced by wind shear and
    wind map driving velocity                     curl noise). The colour field is looked up through advected UVs
                                                  (flow map, 2 phases cross-faded, --period) -> never smears
  6 Normal map                                    height = dye luminance + advected grain (--bump, --grain); --show normal
  7 Shading                                       Lambert + soft specular from the normal map (--light, --spec)
  8 Color grading                                 lift / gamma / gain, saturation, S-curve, vignette

Examples:
  python3 fluid_paint.py --out paint.png
  python3 fluid_paint.py --out paint.mp4 --seconds 8
  python3 fluid_paint.py --out wind.png --show wind      # inspect each stage: uv, warp, color, wind, normal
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
    "maelstrom": [(0.00, (0.015, 0.018, 0.025)), (0.16, (0.07, 0.14, 0.32)), (0.32, (0.30, 0.44, 0.66)),
                  (0.46, (0.66, 0.74, 0.84)), (0.56, (0.93, 0.86, 0.70)), (0.68, (0.76, 0.54, 0.30)),
                  (0.82, (0.42, 0.20, 0.07)), (1.00, (0.07, 0.04, 0.02))],
    "jade":      [(0.00, (0.01, 0.02, 0.02)), (0.25, (0.04, 0.25, 0.22)), (0.5, (0.55, 0.80, 0.70)),
                  (0.65, (0.95, 0.93, 0.85)), (0.8, (0.70, 0.55, 0.30)), (1.0, (0.05, 0.04, 0.03))],
    "ember":     [(0.00, (0.02, 0.01, 0.01)), (0.3, (0.40, 0.06, 0.02)), (0.55, (0.95, 0.45, 0.10)),
                  (0.7, (1.00, 0.88, 0.60)), (0.85, (0.35, 0.30, 0.40)), (1.0, (0.03, 0.03, 0.06))],
}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--show", default="final", choices=["final", "uv", "warp", "color", "wind", "normal", "flat"],
                   help="output an intermediate stage instead of the final image")
    # 1-3 noise colour field
    p.add_argument("--rotate", type=float, default=12, help="UV domain rotation (deg)")
    p.add_argument("--warp-iter", type=int, default=4)
    p.add_argument("--warp-amp", type=float, default=0.55)
    p.add_argument("--warp-freq", type=float, default=2.2)
    p.add_argument("--warp-octaves", type=int, default=4, help="harmonics in each warp pass")
    p.add_argument("--warp-gain", type=float, default=0.5, help="harmonic gain (higher = rougher)")
    p.add_argument("--palette", default="maelstrom", choices=sorted(PALETTES))
    p.add_argument("--input", help="image/video used as the colour field instead of warped noise "
                   "(video stays live: the flow map looks the current frame up)")
    p.add_argument("--input-warp", type=float, default=0.25, help="pre-warp the --input with the noise (0 = none)")
    # 4-5 wind + fluid
    p.add_argument("--grid", type=int, default=192, help="velocity grid resolution")
    p.add_argument("--wind", type=float, default=0.35, help="upward wind speed under the mound (frames/s)")
    p.add_argument("--draft", type=float, default=0.35, help="wind above the mound, as a fraction of --wind")
    p.add_argument("--shear", type=float, default=0.7, help="how much the wind map also forces the fluid (eddies)")
    p.add_argument("--mound-height", type=float, default=0.35, help="height of the wind mound (fraction of frame)")
    p.add_argument("--mound-width", type=float, default=0.2)
    p.add_argument("--spread", type=float, default=1.0, help="sideways outflow at the mound crest")
    p.add_argument("--turbulence", type=float, default=0.45, help="curl-noise force (eddies)")
    p.add_argument("--turb-freq", type=float, default=3.0)
    p.add_argument("--vorticity", type=float, default=1.5)
    p.add_argument("--damping", type=float, default=0.6)
    p.add_argument("--period", type=float, default=2.2, help="flow-map reset period (sim s): longer = more swirl, more stretch")
    p.add_argument("--sim-speed", type=float, default=0.6, help="sim seconds per real second")
    p.add_argument("--preroll", type=float, default=2.5, help="sim seconds before frame 1")
    # 6-8 relief + grade
    p.add_argument("--bump", type=float, default=6.0, help="normal-map strength")
    p.add_argument("--light", default="-0.5,-0.7,0.55", help="light direction x,y,z (y down)")
    p.add_argument("--spec", type=float, default=0.25)
    p.add_argument("--grain", type=float, default=0.06, help="fine paint texture in the normal map")
    p.add_argument("--saturation", type=float, default=0.95)
    p.add_argument("--contrast", type=float, default=1.1)
    p.add_argument("--gamma", type=float, default=1.0)
    p.add_argument("--vignette", type=float, default=0.35)
    p.add_argument("--seed", type=int, default=7)
    return p.parse_args(argv)


def bilinear(img, x, y):
    """Sample (H,W,C) image at float pixel coords (clamped)."""
    H, W = img.shape[:2]
    x = np.clip(x, 0, W - 1.001)
    y = np.clip(y, 0, H - 1.001)
    i, j = x.astype(np.int64), y.astype(np.int64)
    fx, fy = (x - i)[..., None], (y - j)[..., None]
    return ((img[j, i] * (1 - fx) + img[j, i + 1] * fx) * (1 - fy)
            + (img[j + 1, i] * (1 - fx) + img[j + 1, i + 1] * fx) * fy)


def minmax3(img, op):
    """3x3 min or max filter (op = np.minimum / np.maximum)."""
    p = np.pad(img, ((1, 1), (1, 1), (0, 0)), mode="edge")
    H, W = img.shape[:2]
    out = img.copy()
    for dy in range(3):
        for dx in range(3):
            out = op(out, p[dy:dy + H, dx:dx + W])
    return out


class NoiseColor:
    """Steps 1-3: rotated UV -> 4x domain warp -> colorize (~ Noise TOP + Displace TOP x4 + Ramp/Lookup TOP)."""

    def __init__(self, a, W, H):
        self.a, self.W, self.H = a, W, H
        self.noise = [vslib.Perlin3(a.seed + k) for k in range(2 * a.warp_iter + 1)]
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        u, v = x / W, y / W
        r = np.radians(a.rotate)
        self.u = u * np.cos(r) - v * np.sin(r)
        self.v = u * np.sin(r) + v * np.cos(r)

    def uv(self):
        return np.stack([np.mod(self.u, 1), np.mod(self.v, 1), np.zeros_like(self.u)], -1)

    def warp(self, t, rows=None):
        a = self.a
        u, v = (self.u, self.v) if rows is None else (self.u[rows], self.v[rows])
        f, z = a.warp_freq, np.full_like(u, t * 0.15)
        qx, qy = u * f, v * f
        for k in range(a.warp_iter):                                       # Warp 4x
            # each warp pass uses fBm (harmonics), not a single octave -> fine filaments inside big folds
            dx = vslib.fbm(self.noise[2 * k], qx, qy, z + k * 3.1, a.warp_octaves, 2.1, a.warp_gain)
            dy = vslib.fbm(self.noise[2 * k + 1], qx + 5.2, qy + 1.3, z + k * 1.7, a.warp_octaves, 2.1, a.warp_gain)
            qx, qy = qx + a.warp_amp * dx * f, qy + a.warp_amp * dy * f
        n = vslib.fbm(self.noise[-1], qx, qy, z, a.warp_octaves + 1, 2.2, 0.55)
        return np.clip(n * 0.6 + 0.5, 0, 1)

    def color(self, t, rows=None):
        return vslib.ramp(self.warp(t, rows), PALETTES[self.a.palette])


def wind_map(a, X, Y, t):
    """Step 4: custom wind map (y down): a velocity field, R = sideways, G = upward (domain units / s).

    Strong rising wind under an animated mound curve, a weaker draft above it (so colour keeps leaving
    through the top), and sideways outflow along the mound edge -> the paint fans out over the crest."""
    cx = 0.5 + 0.08 * np.sin(t * 0.7)
    top = 1.0 - 0.18 - a.mound_height * (0.85 + 0.15 * np.sin(t * 1.3)) * np.exp(-((X - cx) / a.mound_width) ** 2)
    under = np.clip((Y - top) * 12 + 0.5, 0, 1)                                     # soft edge
    near_edge = np.exp(-((Y - top) / 0.1) ** 2)
    fy = -a.wind * (a.draft + (1 - a.draft) * under)
    fx = a.spread * np.tanh((X - cx) / a.mound_width) * near_edge * a.wind
    return fx, fy, top


def curl_force(perlin, X, Y, t, freq, e=1e-2, octaves=4):
    z = np.full_like(X, t * 0.4)
    psi = lambda x, y: vslib.fbm(perlin, x * freq, y * freq, z, octaves, 2.1, 0.6)   # noqa: E731
    fx = (psi(X, Y + e) - psi(X, Y - e)) / (2 * e)
    fy = -(psi(X + e, Y) - psi(X - e, Y)) / (2 * e)
    return fx / freq, fy / freq


def shade(a, paint4):
    """Steps 6-7: normal map from dye luminance (+ advected grain), then Lambert + spec
    (~ Normal Map TOP + Phong in a GLSL TOP). paint4 = RGB + grain channel."""
    dye = paint4[..., :3]
    h = vslib.box_blur(vslib.luminance(dye)[..., None], 1)[..., 0] + a.grain * paint4[..., 3]
    gx = np.gradient(h, axis=1) * a.bump
    gy = np.gradient(h, axis=0) * a.bump
    nrm = np.stack([-gx, -gy, np.ones_like(h)], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    L = np.array([float(v) for v in a.light.split(",")], np.float32)
    L /= np.linalg.norm(L)
    Hv = L + np.array([0, 0, 1], np.float32)
    Hv /= np.linalg.norm(Hv)
    ndl = np.clip((nrm * L).sum(-1), 0, 1)
    ndh = np.clip((nrm * Hv).sum(-1), 0, 1)
    lit = dye * (0.35 + 0.9 * ndl)[..., None] + a.spec * (ndh ** 40)[..., None]
    return lit, nrm


def grade(a, img, vig):
    """Step 8: colour grading (~ Level TOP + HSV Adjust TOP + vignette)."""
    lum = vslib.luminance(img)[..., None]
    img = lum + (img - lum) * a.saturation
    img = np.clip(img, 0, None) ** (1 / a.gamma)
    img = 0.5 + (img - 0.5) * a.contrast
    img = np.clip(img, 0, 1)
    img = img * img * (3 - 2 * img) * 0.35 + img * 0.65                   # gentle S-curve
    return img * vig


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    nc = NoiseColor(a, W, H)
    if a.show in ("uv", "warp", "color"):
        img = {"uv": lambda: nc.uv(), "warp": lambda: np.repeat(nc.warp(0)[..., None], 3, -1),
               "color": lambda: nc.color(0)}[a.show]()
        Image.fromarray(vslib.to_uint8(img)).save(out)
        print(f"[fluid_paint] wrote {out} ({a.show})", file=sys.stderr)
        return
    fluid = vslib.Fluid2D(a.grid, a.vorticity)
    if a.show == "wind":
        fx, fy, _ = wind_map(a, fluid.X, fluid.Y, 0.0)
        g = np.stack([np.clip(fx / a.wind, 0, 1) + np.clip(-fx / a.wind, 0, 1), np.clip(-fy / a.wind, 0, 1),
                      np.zeros_like(fx)], -1)
        small = Image.fromarray(vslib.to_uint8(g)).resize((W, H), Image.BILINEAR)
        small.save(out)
        print(f"[fluid_paint] wrote {out} (wind map: G = upward, R = sideways)", file=sys.stderr)
        return
    perlin = vslib.Perlin3(a.seed + 99)
    src = vslib.FrameSource(a.input, max(480, W // 2), a.fps) if a.input else None

    warp_cache = []

    def input_tex(i):
        """--input as colour field, scaled to cover the frame, optionally pre-warped by the noise."""
        s_ = max(W / src.w, H / src.h)
        u = (px - W / 2) / (src.w * s_) + 0.5
        v = (py - H / 2) / (src.h * s_) + 0.5
        if a.input_warp > 0:
            if not warp_cache:
                warp_cache.append(nc.warp(0.0) - 0.5)                      # computed once, reused every frame
            w_ = warp_cache[0]
            u, v = u + a.input_warp * w_ * 0.3, v + a.input_warp * np.roll(w_, H // 3, 0) * 0.3
        return src.sample(u, v, i).astype(np.float32)

    py, px = np.mgrid[0:H, 0:W].astype(np.float32)
    tex = input_tex(0) if src is not None else nc.color(0.0)                # steps 1-3, computed once
    # 4th channel: fine paint grain, advected with the colour so it stretches into streaks along the flow
    g = vslib.Perlin3(a.seed + 5)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32) / W
    grain = vslib.fbm(g, xx * 40, yy * 40, np.zeros_like(xx), 4, 2.3, 0.6)           # 40..500 cycles/frame
    grain += 0.25 * (np.random.default_rng(a.seed).random(grain.shape).astype(np.float32) - 0.5)  # pigment speckle
    grain = grain[..., None].astype(np.float32)
    tex = np.concatenate([tex, grain], -1)
    py, px = np.mgrid[0:H, 0:W].astype(np.float32)
    du, dv = px / W, py / H                                                # pixel -> sim domain coords
    vig = 1 - a.vignette * (((px / W - 0.5) * 1.6) ** 2 + ((py / H - 0.5) * 1.4) ** 2)
    vig = np.clip(vig, 0, 1)[..., None]
    # Flow-map advection (~ Feedback TOP + Displace TOP, two phases): instead of moving colours (which blurs),
    # move the UV coordinates that look the colour field up. Two coordinate maps half a period apart,
    # each reset when its weight is zero, cross-faded with a triangle weight -> detail never smears.
    coords = [np.stack([px, py], -1), np.stack([px, py], -1)]
    phase0 = [0.0, 0.5]

    def mirror(x, n):
        x = np.mod(x, 2 * (n - 1))
        return np.where(x > n - 1, 2 * (n - 1) - x, x)

    def paint(st):
        out = 0
        for k in range(2):
            ph = (st / a.period + phase0[k]) % 1.0
            w = 1 - abs(2 * ph - 1)
            c = coords[k]
            out = out + w * bilinear(tex, mirror(c[..., 0], W), mirror(c[..., 1], H))
        return out

    turb_cache = []

    def sim_step(dt, st):
        fx, fy, _ = wind_map(a, fluid.X, fluid.Y, st)
        if int(st * 30) % 2 == 0 or not turb_cache:                         # multi-octave force, every 2nd step
            turb_cache[:] = curl_force(perlin, fluid.X, fluid.Y, st, a.turb_freq)
        tx, ty = turb_cache
        # the fluid holds the swirling part (eddies shed by wind shear + curl-noise turbulence);
        # the wind map itself moves the paint directly (inflow at the bottom, outflow at the top)
        fluid.step(dt, force=(a.shear * fx + a.turbulence * tx, a.shear * fy + a.turbulence * ty),
                   damping=a.damping)
        vx = fluid.sample(fluid.u + fx, du, dv) * W * dt                   # pixels per step
        vy = fluid.sample(fluid.v + fy, du, dv) * H * dt
        for k in range(2):
            ph_now = (st / a.period + phase0[k]) % 1.0
            ph_next = ((st + dt) / a.period + phase0[k]) % 1.0
            if ph_next < ph_now:                                           # weight is 0 here: reset
                coords[k] = np.stack([px, py], -1)
            else:                                                          # semi-Lagrangian on coordinates
                coords[k] = bilinear(coords[k], px - vx, py - vy)

    t0 = time.time()
    st, dt_pre = 0.0, 1 / 30
    while st < a.preroll:
        sim_step(dt_pre, st)
        st += dt_pre
    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    dt = a.sim_speed / a.fps
    print(f"[fluid_paint] {W}x{H}, grid {a.grid}^2, {total} frame(s), preroll {time.time() - t0:.1f}s", file=sys.stderr)
    for i in range(total):
        if src is not None and src.n > 1:                                  # live video colour field
            tex = np.concatenate([input_tex(i), grain], -1)
        if a.show == "normal":
            _, nrm = shade(a, paint(st))
            img = nrm * 0.5 + 0.5
        elif a.show == "flat":
            img = paint(st)[..., :3]
        else:
            lit, _ = shade(a, paint(st))
            img = grade(a, lit, vig)
        frame = vslib.to_uint8(img)
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        sim_step(dt, st)
        st += dt
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(time.time() - t0) / (i + 1):.2f} s/frame", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[fluid_paint] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
