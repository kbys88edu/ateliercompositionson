#!/usr/bin/env python3
"""Method 14 — Prism sparkle: the picture seen through a faceted crystal / prism lens filter.

Look (reference: Pinterest "prism" clip of a face shot through crystal): the image breaks into shards, each a
shifted / rotated / scaled copy; several ghost layers overlap like a multi-facet prism; every edge splits into
rainbow fringes (dispersion); light streaks swirl around a moving centre; thin bright caustic filaments and
glints sparkle where the glass concentrates light; the whole thing is pearly, silvery and soft.

What must happen                                 code here                                    TD equivalent
  facet field: piecewise affine refraction        Voronoi cells, per-cell offset/rot/scale     Voronoi (GLSL) -> Displace TOP
  ghost layers                                    --layers (different cell sizes, seeds)        several Displace TOPs -> Composite
  dispersion                                      --spectral N wavelength samples, each its     Displace per channel / Chromatic
                                                  own refraction scale, summed to RGB           Aberration (GLSL)
  swirl + streaks                                 swirl around a drifting centre + line          Feedback TOP + Displace (rotate),
                                                  integral blur along facet/swirl directions     Directional Blur TOP
  caustic filaments                               forward-splatted photons through a folded     GLSL caustics / Particle POP
                                                  warp (bright where the map compresses)         accumulation
  facet-edge glints                               thin lines at Voronoi borders x source light  Edge TOP x Level
  pearl grade                                     lift, desaturate, warm-silver, bloom, grain   Level -> HSV Adjust -> Bloom

Examples:
  python3 prism_sparkle.py --input clip.mp4 --out prism.mp4
  python3 prism_sparkle.py --input photo.jpg --out prism.mp4 --seconds 6
  python3 prism_sparkle.py --out test.png                       # procedural source
  python3 prism_sparkle.py --input clip.mp4 --show facets|caustics|sharp --out stage.png
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vslib  # noqa: E402


def bilerp(img, x, y):
    """Bilinear lookup with mirror extend; x, y in pixels (float arrays of any shape)."""
    H, W = img.shape[:2]
    x = np.abs(x)
    x = np.where(x > W - 1, 2 * (W - 1) - x, x).clip(0, W - 1.001)
    y = np.abs(y)
    y = np.where(y > H - 1, 2 * (H - 1) - y, y).clip(0, H - 1.001)
    x0 = x.astype(np.int32)
    y0 = y.astype(np.int32)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    a = img[y0, x0]
    b = img[y0, x0 + 1]
    c = img[y0 + 1, x0]
    d = img[y0 + 1, x0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def spectrum(k):
    """k in -1..1 (red..violet) -> RGB weight of that wavelength sample."""
    stops = [(-1.0, (1.0, 0.05, 0.0)), (-0.5, (1.0, 0.55, 0.0)), (-0.15, (0.7, 1.0, 0.0)), (0.15, (0.0, 1.0, 0.4)),
             (0.5, (0.0, 0.45, 1.0)), (1.0, (0.45, 0.0, 1.0))]
    return vslib.ramp(np.array([k], np.float32), stops)[0]


class Facets:
    """Voronoi crystal: every cell is a flat facet that shows an affine (shifted, rotated, scaled) copy."""

    def __init__(self, cell, seed, refract, rot_deg, scale_var, table=4096):
        r = np.random.default_rng(seed)
        self.cell = cell
        self.seed = seed
        self.jit = r.uniform(0.1, 0.9, (table, 2)).astype(np.float32)
        ang = r.uniform(0, 2 * np.pi, table)
        mag = refract * np.sqrt(r.uniform(0.15, 1.0, table))
        self.off = np.stack([np.cos(ang), np.sin(ang)], 1).astype(np.float32) * mag[:, None]
        self.rot = np.radians(r.normal(0, rot_deg, table)).astype(np.float32)
        self.scl = np.exp(r.normal(0, scale_var, table)).astype(np.float32)
        self.ph = r.uniform(0, 2 * np.pi, (table, 3)).astype(np.float32)
        self.sdir = r.uniform(0, np.pi, table).astype(np.float32)        # per-shard streak direction
        self.table = table

    def _hash(self, gx, gy):
        h = (gx.astype(np.int64) * 73856093) ^ (gy.astype(np.int64) * 19349663) ^ (self.seed * 83492791)
        return (np.abs(h) % self.table).astype(np.int64)

    def __call__(self, X, Y, t, wobble):
        """-> displacement (dx, dy), cell id, border distance (d2 - d1, px)."""
        c = self.cell
        gx0 = np.floor(X / c).astype(np.int64)
        gy0 = np.floor(Y / c).astype(np.int64)
        d1 = np.full(X.shape, np.inf, np.float32)
        d2 = np.full(X.shape, np.inf, np.float32)
        best = np.zeros(X.shape, np.int64)
        sx = np.zeros(X.shape, np.float32)
        sy = np.zeros(X.shape, np.float32)
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                gx, gy = gx0 + di, gy0 + dj
                hid = self._hash(gx, gy)
                jx = self.jit[hid, 0] + 0.25 * np.sin(t * 0.7 + self.ph[hid, 0]) * wobble
                jy = self.jit[hid, 1] + 0.25 * np.cos(t * 0.6 + self.ph[hid, 1]) * wobble
                px, py = (gx + jx) * c, (gy + jy) * c
                d = np.hypot(X - px, Y - py)
                closer = d < d1
                d2 = np.where(closer, d1, np.minimum(d2, d))
                d1 = np.where(closer, d, d1)
                best = np.where(closer, hid, best)
                sx = np.where(closer, px, sx)
                sy = np.where(closer, py, sy)
        lx, ly = X - sx, Y - sy
        th = self.rot[best] * (1 + 0.4 * np.sin(t * 0.5 + self.ph[best, 2]))
        s = self.scl[best]
        cs, sn = np.cos(th), np.sin(th)
        ax = (cs * lx - sn * ly) * s - lx                             # (R s - I)(p - seed)
        ay = (sn * lx + cs * ly) * s - ly
        osc = 0.75 + 0.25 * np.sin(t * 0.9 + self.ph[best, 0])
        dx = self.off[best, 0] * osc + ax
        dy = self.off[best, 1] * osc + ay
        return dx, dy, best, d2 - d1


def lowres_noise(perlin, W, H, scale, t, octaves, step=6):
    """fBm warp evaluated on a coarse grid and upsampled (cheap smooth field)."""
    gw, gh = W // step + 2, H // step + 2
    yy, xx = np.mgrid[0:gh, 0:gw].astype(np.float32)
    x = xx * step / scale
    y = yy * step / scale
    nx = vslib.fbm(perlin, x, y, np.full_like(x, t), octaves=octaves)
    ny = vslib.fbm(perlin, x + 31.7, y - 12.3, np.full_like(x, t + 5.0), octaves=octaves)
    up = lambda a: np.asarray(Image.fromarray(a.astype(np.float32)).resize(
        (gw * step, gh * step), Image.BICUBIC))[:H, :W]
    return up(nx), up(ny)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=None, help="photo or video (default: procedural)")
    ap.add_argument("--out", default="prism.mp4")
    ap.add_argument("--size", default="1080x1350")
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--seconds", type=float, default=6)
    ap.add_argument("--at", type=float, default=1.5, help="still: time in seconds")
    ap.add_argument("--crf", type=int, default=20)
    ap.add_argument("--show", default="final", choices=["final", "sharp", "facets", "caustics", "streaks"])
    ap.add_argument("--zoom", type=float, default=1.15, help="source zoom (prism filters crop in)")
    # crystal
    ap.add_argument("--layers", type=int, default=3, help="ghost prism layers")
    ap.add_argument("--cell", type=float, default=0.16, help="facet size (x output width), layers get smaller")
    ap.add_argument("--refract", type=float, default=0.06, help="facet offset (x width)")
    ap.add_argument("--facet-rot", type=float, default=9, help="per-facet rotation spread (deg)")
    ap.add_argument("--facet-scale", type=float, default=0.12, help="per-facet zoom spread (log)")
    ap.add_argument("--wobble", type=float, default=0.6, help="facet drift over time")
    ap.add_argument("--warp", type=float, default=0.018, help="fBm glass ripple (x width)")
    ap.add_argument("--warp-octaves", type=int, default=5)
    # light
    ap.add_argument("--spectral", type=int, default=7, help="wavelength samples")
    ap.add_argument("--dispersion", type=float, default=0.35, help="spread of refraction across wavelengths")
    ap.add_argument("--swirl", type=float, default=0.35, help="rotation of the image around the swirl centre (rad)")
    ap.add_argument("--swirl-speed", type=float, default=0.25)
    ap.add_argument("--streak", type=float, default=0.08, help="streak length (x width)")
    ap.add_argument("--streak-mix", type=float, default=0.7)
    ap.add_argument("--streak-swirl", type=float, default=0.9, help="how much streaks follow the swirl vs. the shards")
    ap.add_argument("--spin-ghosts", type=int, default=9, help="rotated copies around the centre (arc smears)")
    ap.add_argument("--spin", type=float, default=0.09, help="angle spread of the rotated copies (rad)")
    ap.add_argument("--caustics", type=float, default=0.45)
    ap.add_argument("--caustic-warp", type=float, default=0.03)
    ap.add_argument("--edges", type=float, default=0.2, help="facet-edge glints")
    # grade
    ap.add_argument("--pearl", type=float, default=0.08, help="lift toward pearl white")
    ap.add_argument("--saturation", type=float, default=0.62)
    ap.add_argument("--warmth", type=float, default=0.06)
    ap.add_argument("--bloom", type=float, default=0.6)
    ap.add_argument("--contrast", type=float, default=1.3)
    ap.add_argument("--exposure", type=float, default=1.15)
    ap.add_argument("--grain", type=float, default=0.02)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--range", default="", help="render only frames a:b (for parallel chunks; join with ffmpeg concat)")
    args = ap.parse_args()

    W, H = map(int, args.size.lower().split("x"))
    still = Path(args.out).suffix.lower() in (".png", ".jpg", ".jpeg")
    n_frames = 1 if still else int(round(args.seconds * args.fps))
    src = vslib.FrameSource(args.input, width=W, fps=args.fps) if args.input else None
    perlin = vslib.Perlin3(args.seed)
    rng = np.random.default_rng(args.seed)

    Y, X = np.mgrid[0:H, 0:W].astype(np.float32)
    layers = []
    for l in range(args.layers):
        cell = args.cell * W * (0.62 ** l) * rng.uniform(0.9, 1.1)
        layers.append(Facets(cell, args.seed * 17 + l, args.refract * W * (1 + 0.3 * l), args.facet_rot,
                             args.facet_scale, ))
    lw = np.array([0.5 ** l for l in range(args.layers)], np.float32)
    lw /= lw.sum()
    ks = np.linspace(-1, 1, args.spectral) if args.spectral > 1 else np.zeros(1)
    sw = np.stack([spectrum(k) for k in ks])
    sw = sw / sw.sum(0, keepdims=True)                                 # white light sums back to white

    # caustic photons (half-res jittered grid)
    ph_y, ph_x = np.mgrid[0:H:2, 0:W:2].astype(np.float32)
    ph_x = (ph_x + rng.uniform(0, 2, ph_x.shape)).astype(np.float32)
    ph_y = (ph_y + rng.uniform(0, 2, ph_y.shape)).astype(np.float32)


    t0 = time.time()
    f_lo, f_hi = 0, n_frames
    if args.range and not still:
        a_, b_ = args.range.split(":")
        f_lo, f_hi = int(a_), min(n_frames, int(b_))
    has_audio = bool(args.input) and Path(args.input).suffix.lower() in vslib.VIDEO_EXT and not args.range
    writer = None if still else vslib.VideoWriter(args.out, W, H, args.fps, crf=args.crf,
                                                  audio_from=args.input if has_audio else None)  # chunks: no audio
    for fi in range(f_lo, f_hi):
        t = args.at if still else fi / args.fps
        if src is not None:
            fr = src.frame(fi if not still else int(t * args.fps))
            if fr.shape[:2] != (H, W):                                  # cover-fit to output
                s = max(W / fr.shape[1], H / fr.shape[0])
                im = Image.fromarray(vslib.to_uint8(fr)).resize((int(fr.shape[1] * s + 1), int(fr.shape[0] * s + 1)),
                                                                Image.BICUBIC)
                ox, oy = (im.width - W) // 2, (im.height - H) // 2
                fr = np.asarray(im, np.float32)[oy:oy + H, ox:ox + W] / 255
        else:
            fr = vslib.procedural_texture(W, H, t)[..., :3]
        img = fr.astype(np.float32) ** 1.1                              # a touch of linearisation

        # ---- swirl around a drifting centre (whole-image rotation that grows toward the centre)
        cx = W * (0.5 + 0.12 * math.sin(t * 0.37))
        cy = H * (0.48 + 0.10 * math.cos(t * 0.29))
        dxc, dyc = X - cx, Y - cy
        r = np.hypot(dxc, dyc) / W
        ang = args.swirl * math.sin(t * args.swirl_speed * 2 * math.pi * 0.5) * np.exp(-r * 1.5) + \
            args.swirl * 0.5 * t * args.swirl_speed
        ca, sa = np.cos(ang), np.sin(ang)
        BX = cx + (ca * dxc - sa * dyc) / args.zoom
        BY = cy + (sa * dxc + ca * dyc) / args.zoom
        # glass ripple
        wx, wy = lowres_noise(perlin, W, H, W * 0.35, t * 0.25, args.warp_octaves)
        BX = BX + wx * args.warp * W
        BY = BY + wy * args.warp * W

        # ---- prism layers x wavelengths
        sharp = np.zeros((H, W, 3), np.float32)
        streak_dir = np.zeros((H, W, 2), np.float32)
        edge_acc = np.zeros((H, W), np.float32)
        DX_all = np.zeros((H, W), np.float32)
        DY_all = np.zeros((H, W), np.float32)
        for li, fac in enumerate(layers):
            dx, dy, cid, border = fac(X, Y, t, args.wobble)
            DX_all += dx * lw[li]
            DY_all += dy * lw[li]
            acc = np.zeros((H, W, 3), np.float32)
            for k, w in zip(ks, sw):
                s = 1 + args.dispersion * k
                smp = bilerp(img, BX + dx * s, BY + dy * s)
                acc += smp * w
            sharp += acc * lw[li]
            a_ = fac.sdir[cid] + t * 0.1
            streak_dir[..., 0] += np.cos(a_) * lw[li]
            streak_dir[..., 1] += np.sin(a_) * lw[li]
            edge_acc += np.exp(-(border / max(1.5, W / 600)) ** 2) * lw[li] * \
                (0.5 + 0.5 * np.sin(t * 3 + fac.ph[cid, 1] * 7))
        if args.show == "sharp":
            out = sharp
        # ---- streaks: line-integral blur along shard + swirl directions (half res)
        tang = np.stack([-dyc, dxc], -1) / (np.hypot(dxc, dyc)[..., None] + 1e-3)
        sd = streak_dir + tang * args.streak_swirl
        sd /= np.linalg.norm(sd, axis=-1, keepdims=True) + 1e-6
        h2 = sharp[::2, ::2]
        sd2 = sd[::2, ::2]
        L = args.streak * W / 2
        taps = 12
        stk = np.zeros_like(h2)
        Y2, X2 = Y[::2, ::2] / 2, X[::2, ::2] / 2
        for j in range(taps):
            u = (j / (taps - 1) - 0.5) * 2 * L
            wgt = 1 - abs(j / (taps - 1) - 0.5) * 1.2
            stk += bilerp(h2, X2 + sd2[..., 0] * u, Y2 + sd2[..., 1] * u) * wgt
        stk /= sum(1 - abs(j / (taps - 1) - 0.5) * 1.2 for j in range(taps))
        stk = np.asarray(Image.fromarray(np.clip(stk * 255 / 2, 0, 255).astype(np.uint8)).resize(
            (W, H), Image.BICUBIC), np.float32) / 255 * 2
        base = sharp * (1 - args.streak_mix) + stk * args.streak_mix
        # streaked highlights: bright wisps survive the blur (max of streak and sharp highlights)
        base = np.maximum(base, stk * 1.15 * (vslib.luminance(stk)[..., None] > 0.7))

        # ---- caustics: photons through a folded warp, per R/G/B with dispersion
        cx_n, cy_n = lowres_noise(perlin, W, H, W * 0.12, t * 0.6 + 40, 4, step=4)
        lumsrc = vslib.luminance(bilerp(img, BX[::2, ::2], BY[::2, ::2]))
        wph = (np.clip(lumsrc, 0, 1) ** 2.2).reshape(-1)
        caus = np.zeros((H, W, 3), np.float32)
        DXh, DYh = DX_all[::2, ::2], DY_all[::2, ::2]
        cxh, cyh = cx_n[::2, ::2], cy_n[::2, ::2]
        for ch, k in enumerate((-1.0, 0.0, 1.0)):
            s = 1 + args.dispersion * 1.6 * k
            qx = ph_x + (cxh * args.caustic_warp * W + DXh * 0.15) * s
            qy = ph_y + (cyh * args.caustic_warp * W + DYh * 0.15) * s
            ix = np.clip(qx.astype(np.int64), 0, W - 1).reshape(-1)
            iy = np.clip(qy.astype(np.int64), 0, H - 1).reshape(-1)
            caus[..., ch] = np.bincount(iy * W + ix, weights=wph, minlength=W * H).reshape(H, W)
        dens = np.bincount(np.clip(ph_y.astype(np.int64), 0, H - 1).reshape(-1) * W +
                           np.clip(ph_x.astype(np.int64), 0, W - 1).reshape(-1), minlength=W * H).mean()
        caus = caus / (dens * max(wph.mean(), 1e-4))
        caus = np.clip(caus - 1.2, 0, None) ** 1.3
        caus = vslib.box_blur(caus, 1) * 0.12
        c2 = caus[::2, ::2]                                            # caustics smear into wisps as well
        cst = np.zeros_like(c2)
        for j in range(16):
            u = (j / 15 - 0.5) * L * 0.8
            cst += bilerp(c2, X2 + sd2[..., 0] * u, Y2 + sd2[..., 1] * u) * (1 - abs(j / 15 - 0.5)) / 6
        caus = np.asarray(Image.fromarray(np.clip(cst * 60, 0, 255).astype(np.uint8)).resize(
            (W, H), Image.BICUBIC), np.float32) / 60 + caus * 0.3
        # rotated multi-exposure around the swirl centre: concentric arc smears
        if args.spin_ghosts > 1:
            gacc = np.zeros_like(base)
            gmax = np.zeros_like(base)
            wsum = 0.0
            for j in range(args.spin_ghosts):
                a_ = args.spin * (j / (args.spin_ghosts - 1) - 0.5) * (1 + 0.3 * math.sin(t * 0.8))
                cg, sg = math.cos(a_), math.sin(a_)
                gx_ = cx + cg * dxc - sg * dyc
                gy_ = cy + sg * dxc + cg * dyc
                smp = bilerp(base, gx_, gy_)
                wj = 1 - abs(j / (args.spin_ghosts - 1) - 0.5)
                gacc += smp * wj
                gmax = np.maximum(gmax, smp * wj)
                wsum += wj
            ghost = gacc / wsum
            base = base * 0.5 + ghost * 0.5
            base = np.maximum(base, gmax * (vslib.luminance(gmax)[..., None] > 0.75) * 0.95)
        edges = edge_acc[..., None] * vslib.luminance(base)[..., None] ** 1.5 * \
            np.array([1.0, 0.97, 0.92], np.float32)

        if args.show == "facets":
            out = (np.stack([DX_all, DY_all, edge_acc * 50], -1) / (args.refract * W) * 0.5 + 0.5)
        elif args.show == "caustics":
            out = caus * 3
        elif args.show == "streaks":
            out = stk
        elif args.show == "final":
            out = base + caus * args.caustics + edges * args.edges
            hi = np.clip(out - 0.7, 0, None)
            out = out + vslib.soft_bloom(hi, radii=(2, 7, 22), weights=(0.6, 0.4, 0.3), core=0.0) * args.bloom
            out = vslib.tonemap(out, args.exposure)
            out = np.clip((out - 0.5) * args.contrast + 0.5, 0, None)                # S-ish: keep dark accents
            lum = vslib.luminance(out)[..., None]
            out = lum + (out - lum) * args.saturation
            out = out * (1 - args.pearl) + args.pearl * np.array([0.93, 0.91, 0.88], np.float32) * (0.55 + 0.45 * lum)
            out = out * (1 + args.warmth * np.array([1.0, 0.25, -0.8], np.float32))
            vig = 1 - 0.22 * (((X / W - 0.5) * 1.3) ** 2 + ((Y / H - 0.5) * 1.1) ** 2)
            out = out * vig[..., None]
            if args.grain > 0:
                out = out + np.random.default_rng(fi).normal(0, args.grain, (H, W, 1)).astype(np.float32)
        out8 = vslib.to_uint8(out)
        if still:
            Image.fromarray(out8).save(args.out)
        else:
            writer.write(out8)
        if fi % 15 == 0 or still:
            el = time.time() - t0
            done = fi - f_lo + 1
            print(f"frame {fi + 1}/{f_hi}  {el:.0f}s  (~{el / done * (f_hi - fi - 1) / 60:.1f} min left)",
                  flush=True)
    if writer:
        writer.close()
    print("wrote", args.out)


if __name__ == "__main__":
    main()
