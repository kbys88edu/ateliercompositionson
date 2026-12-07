#!/usr/bin/env python3
"""Method 14 — Prism sparkle: footage dissolved into light through a lattice of square / hex prisms,
then filmed out of focus with a shaky lens (polygon bokeh + motion blur).

Look: the picture is no longer recognisable — it becomes overlapping polygons of light (hexagons, squares)
cut like glass facets, every edge split into rainbow fringes, highlights blooming into big polygonal bokeh
discs, the focus breathing in and out and the whole frame shaking and smearing like a handheld macro lens.

What must happen                                   code here                                     TD equivalent
  prism lattice (hex / square cells), each cell      lattice(): hex / square tiling, per-cell big     GLSL TOP (hex grid) ->
  showing a far-displaced, rotated, zoomed copy      offset, rotation, zoom, mirror                   Displace TOP
  several overlapping prism layers                   --layers "hex:0.24,square:0.14,hex:0.075"        Composite (screen)
  cut-glass facets                                   per-cell facet gradient + bright bevel edges     Ramp x Edge TOP
  dispersion                                         --spectral wavelength samples, stronger at       per-channel Displace
                                                     the cell edges (prism edges split colour)
  light, not picture                                 HDR: highlights extracted and boosted          Level -> Threshold
  lens bokeh (ボケ)                                  polygon aperture kernel (--blades 6 / 4 / 8)    Bokeh / Luma Blur TOP
                                                     via FFT; focus breathes (--focus-breath)
  lens shake (ブレ)                                  multi-harmonic handheld shake + directional     Transform + Feedback /
                                                     motion blur along the shake velocity            Directional Blur
  pearl grade                                        tonemap, desaturate, silver lift, bloom, grain  Level / HSV / Bloom

Examples:
  python3 prism_sparkle.py --input clip.mp4 --out prism.mp4
  python3 prism_sparkle.py --input photo.jpg --out prism.mp4 --seconds 6 --blades 4
  python3 prism_sparkle.py --input clip.mp4 --out x.png --at 2 --show sharp     # lattice only, no lens
  python3 prism_sparkle.py --input clip.mp4 --out x.mp4 --range 0:60           # parallel chunk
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

S3 = math.sqrt(3.0)


def bilerp(img, x, y):
    """Bilinear lookup with mirror extend; x, y in pixels."""
    H, W = img.shape[:2]
    x = np.mod(x, 2 * (W - 1))
    x = np.where(x > W - 1, 2 * (W - 1) - x, x).clip(0, W - 1.001)
    y = np.mod(y, 2 * (H - 1))
    y = np.where(y > H - 1, 2 * (H - 1) - y, y).clip(0, H - 1.001)
    x0 = x.astype(np.int32)
    y0 = y.astype(np.int32)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    return ((img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx) * (1 - fy) +
            (img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx) * fy)


def spectrum(k):
    stops = [(-1.0, (1.0, 0.05, 0.0)), (-0.5, (1.0, 0.55, 0.0)), (-0.15, (0.7, 1.0, 0.0)), (0.15, (0.0, 1.0, 0.4)),
             (0.5, (0.0, 0.45, 1.0)), (1.0, (0.45, 0.0, 1.0))]
    return vslib.ramp(np.array([k], np.float32), stops)[0]


def poly_kernel(radius, blades=6, angle_deg=0.0, rim=0.5, soft=0.0):
    """Polygonal aperture (iris with `blades` blades) as a normalised kernel; bright rim like real bokeh."""
    r = max(float(radius), 0.5)
    n = int(math.ceil(r)) + 1
    y, x = np.mgrid[-n:n + 1, -n:n + 1].astype(np.float32)
    a0 = math.radians(angle_deg)
    d = np.zeros_like(x)
    if blades < 3:                                                    # round iris
        d = np.hypot(x, y) / r
    for i in range(blades if blades >= 3 else 0):
        a = a0 + 2 * math.pi * i / blades
        d = np.maximum(d, (x * math.cos(a) + y * math.sin(a)) / (r * math.cos(math.pi / blades)))
    edge = max(1.0 / r, soft)                                         # soft = edge width as a fraction of r
    k = np.clip((1.0 - d) / edge + 0.5 / max(r * edge, 1), 0, 1) ** 1.5 * (1.0 + rim * np.clip(d, 0, 1) ** 5)
    return (k / k.sum()).astype(np.float32)


class Lattice:
    """A prism plate: hex or square cells; each cell refracts a far-away, rotated, zoomed patch of the image."""

    def __init__(self, kind, size, seed, refract, zoom_var, rot_var, table=8192):
        r = np.random.default_rng(seed)
        self.kind, self.size, self.seed, self.table = kind, size, seed, table
        ang = r.uniform(0, 2 * np.pi, table)
        mag = refract * np.sqrt(r.uniform(0.05, 1.0, table))
        self.off = (np.stack([np.cos(ang), np.sin(ang)], 1) * mag[:, None]).astype(np.float32)
        self.rot = r.uniform(-rot_var, rot_var, table).astype(np.float32)
        self.zoom = np.exp(r.normal(0, zoom_var, table)).astype(np.float32)
        self.flip = np.where(r.random(table) < 0.35, -1.0, 1.0).astype(np.float32)
        self.ph = r.uniform(0, 2 * np.pi, (table, 3)).astype(np.float32)
        la = r.uniform(0, 2 * np.pi, table)
        self.light = np.stack([np.cos(la), np.sin(la)], 1).astype(np.float32)   # facet tilt direction
        self.gain = np.exp(r.normal(0, 0.35, table)).astype(np.float32)           # facet brightness
        self.bev = (r.random(table) ** 3).astype(np.float32)                       # only some cells catch light

    def cells(self, X, Y, angle, shift):
        """-> cell id, cell centre (world px), local offset (world px), edge closeness 0 (centre) .. 1 (edge),
        outward edge normal (world)."""
        ca, sa = math.cos(angle), math.sin(angle)
        u = ca * (X - shift[0]) + sa * (Y - shift[1])
        v = -sa * (X - shift[0]) + ca * (Y - shift[1])
        s = self.size
        if self.kind == "square":
            iu, iv = np.floor(u / s), np.floor(v / s)
            cu, cv = (iu + 0.5) * s, (iv + 0.5) * s
            lu, lv = u - cu, v - cv
            e = np.maximum(np.abs(lu), np.abs(lv)) / (s / 2)
            nu = np.where(np.abs(lu) > np.abs(lv), np.sign(lu), 0.0)
            nv = np.where(np.abs(lu) > np.abs(lv), 0.0, np.sign(lv))
        else:                                                           # pointy-top hex, axial coordinates
            q = (S3 / 3 * u - v / 3) / s
            rr = (2 / 3 * v) / s
            xq, zq = q, rr
            yq = -xq - zq
            rx, ry, rz = np.round(xq), np.round(yq), np.round(zq)
            dx, dy, dz = np.abs(rx - xq), np.abs(ry - yq), np.abs(rz - zq)
            fixx = (dx > dy) & (dx > dz)
            fixy = ~fixx & (dy > dz)
            rx = np.where(fixx, -ry - rz, rx)
            ry = np.where(fixy, -rx - rz, ry)
            rz = np.where(~fixx & ~fixy, -rx - ry, rz)
            iu, iv = rx, rz
            cu = s * (S3 * rx + S3 / 2 * rz)
            cv = s * (1.5 * rz)
            lu, lv = u - cu, v - cv
            best = np.zeros_like(lu)
            nu = np.zeros_like(lu)
            nv = np.zeros_like(lu)
            for i in range(6):
                a = math.pi / 6 + i * math.pi / 3
                p = lu * math.cos(a) + lv * math.sin(a)
                m = p > best
                best = np.where(m, p, best)
                nu = np.where(m, math.cos(a), nu)
                nv = np.where(m, math.sin(a), nv)
            e = best / (s * S3 / 2)
        h = (iu.astype(np.int64) * 73856093) ^ (iv.astype(np.int64) * 19349663) ^ (self.seed * 83492791)
        cid = np.abs(h) % self.table
        # back to world orientation
        cx = shift[0] + ca * cu - sa * cv
        cy = shift[1] + sa * cu + ca * cv
        lx = ca * lu - sa * lv
        ly = sa * lu + ca * lv
        nx = ca * nu - sa * nv
        ny = sa * nu + ca * nv
        return cid, cx, cy, lx, ly, np.clip(e, 0, 1), nx, ny


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=None, help="photo or video (default: procedural)")
    ap.add_argument("--out", default="prism.mp4")
    ap.add_argument("--size", default="1080x1350")
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--seconds", type=float, default=6)
    ap.add_argument("--at", type=float, default=1.5, help="still: time in seconds")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--range", default="", help="render only frames a:b (parallel chunks, no audio)")
    ap.add_argument("--show", default="final", choices=["final", "sharp", "light", "cells"])
    ap.add_argument("--seed", type=int, default=5)
    # prism lattice
    ap.add_argument("--layers", default="hex:0.24,square:0.14,hex:0.075",
                    help="prism plates kind:cell-size(x width); kinds hex | square")
    ap.add_argument("--refract", type=float, default=0.28, help="how far each cell looks away (x width)")
    ap.add_argument("--cell-zoom", type=float, default=0.45, help="log spread of per-cell zoom")
    ap.add_argument("--cell-rot", type=float, default=0.9, help="per-cell rotation spread (rad)")
    ap.add_argument("--zoom", type=float, default=1.8, help="source zoom: >1 shows texture, not objects")
    ap.add_argument("--drift", type=float, default=0.02, help="lattice slide speed (x width / s)")
    ap.add_argument("--spin", type=float, default=0.02, help="lattice rotation speed (rad / s)")
    ap.add_argument("--facet", type=float, default=0.45, help="cut-glass shading per cell")
    ap.add_argument("--bevel", type=float, default=1.2, help="bright prism edges")
    ap.add_argument("--spectral", type=int, default=6)
    ap.add_argument("--dispersion", type=float, default=0.3, help="colour split of the refraction")
    ap.add_argument("--edge-dispersion", type=float, default=0.06, help="extra split at prism edges (x width)")
    # light + lens
    ap.add_argument("--threshold", type=float, default=0.7, help="what counts as a light")
    ap.add_argument("--light-gain", type=float, default=1.2, help="HDR boost of the lights")
    ap.add_argument("--glints", type=int, default=0, help="point lights that open into crisp polygon bokeh")
    ap.add_argument("--glint-gain", type=float, default=3.5)
    ap.add_argument("--sparkles", type=int, default=0, help="tiny star glints that stay sharp through the blur")
    ap.add_argument("--sparkle-gain", type=float, default=2.5)
    ap.add_argument("--shimmer", type=float, default=2.6, help="organic glints: bright prism details flickering")
    ap.add_argument("--shimmer-scale", type=float, default=9, help="size of the flicker pattern (larger = finer)")
    ap.add_argument("--smear", type=float, default=0.02, help="constant directional smear (x width), ブレ texture")
    ap.add_argument("--trail", type=float, default=0.06, help="light trails of the highlights (x width)")
    ap.add_argument("--flow", type=float, default=0.07, help="water flow of the prism borders (x width)")
    ap.add_argument("--flow-scale", type=float, default=0.8, help="size of the liquid swirls (smaller = bigger)")
    ap.add_argument("--flow-speed", type=float, default=0.12, help="how fast the liquid moves (slow = calm)")
    ap.add_argument("--ripple", type=float, default=0.25, help="travelling swells on top of the flow")
    ap.add_argument("--content-flow", type=float, default=0.4, help="how much the refracted picture flows along")
    ap.add_argument("--blades", type=int, default=0, help="aperture: 0 round, 6 hex, 4 square, 8 octagon")
    ap.add_argument("--bokeh", type=float, default=0.06, help="defocus radius (x width)")
    ap.add_argument("--bokeh-big", type=float, default=0.075, help="radius of the big highlight discs")
    ap.add_argument("--focus-breath", type=float, default=0.2, help="0 = constant blur, 1 = pulls into focus")
    ap.add_argument("--breath-speed", type=float, default=0.22, help="focus cycles per second")
    ap.add_argument("--shake", type=float, default=0.03, help="handheld shake (x width)")
    ap.add_argument("--motion-blur", type=float, default=3.0, help="shutter: blur along shake velocity")
    # grade
    ap.add_argument("--exposure", type=float, default=1.7)
    ap.add_argument("--saturation", type=float, default=0.55)
    ap.add_argument("--pearl", type=float, default=0.2)
    ap.add_argument("--warmth", type=float, default=0.05)
    ap.add_argument("--contrast", type=float, default=1.15)
    ap.add_argument("--grain", type=float, default=0.018)
    args = ap.parse_args()

    W, H = map(int, args.size.lower().split("x"))
    still = Path(args.out).suffix.lower() in (".png", ".jpg", ".jpeg")
    n_frames = 1 if still else int(round(args.seconds * args.fps))
    src = vslib.FrameSource(args.input, width=W, fps=args.fps) if args.input else None
    rng = np.random.default_rng(args.seed)

    plates = []
    for i, spec in enumerate(args.layers.split(",")):
        kind, sz = spec.split(":")
        plates.append(Lattice(kind.strip(), float(sz) * W, args.seed * 31 + i, args.refract * W,
                              args.cell_zoom, args.cell_rot))
    pw = np.array([0.55 ** i for i in range(len(plates))], np.float32)
    pw /= pw.sum()
    ks = np.linspace(-1, 1, args.spectral) if args.spectral > 1 else np.zeros(1)
    sw = np.stack([spectrum(k) for k in ks])
    sw = sw / sw.sum(0, keepdims=True)
    pang = rng.uniform(0, 2 * np.pi, len(plates))
    pdir = rng.uniform(0, 2 * np.pi, len(plates))
    shake_ph = rng.uniform(0, 2 * np.pi, (3, 4))
    perlin = vslib.Perlin3(args.seed + 101)
    swell_dir = rng.uniform(0, 2 * np.pi, 3)
    swell_k = rng.uniform(2.0, 4.0, 3)
    swell_w = rng.uniform(0.6, 1.2, 3)
    glx, gly = rng.random(args.glints), rng.random(args.glints)
    glv = rng.normal(0, 1, (args.glints, 2))
    glf = rng.uniform(0.8, 3.5, args.glints)
    glp = rng.uniform(0, 2 * np.pi, args.glints)
    glb = rng.choice(3, args.glints, p=[0.6, 0.3, 0.1])
    # star kernel for the sharp sparkles: thin 4-point cross + faint diagonals, with a soft core
    kr = max(5, W // 95)
    ky, kx = np.mgrid[-kr:kr + 1, -kr:kr + 1].astype(np.float32)
    rr = np.hypot(kx, ky) / kr
    star_k = (np.exp(-(ky / 0.55) ** 2) + np.exp(-(kx / 0.55) ** 2)) * np.clip(1 - rr, 0, 1) ** 3 * 0.6
    star_k += 0.4 * (np.exp(-((kx - ky) / 1.0) ** 2) + np.exp(-((kx + ky) / 1.0) ** 2)) * np.clip(1 - rr * 1.6, 0, 1) ** 2
    star_k += 3.0 * np.exp(-(rr * kr / 1.0) ** 2) + 0.5 * np.exp(-(rr * kr / 3.0) ** 2)
    star_k = (star_k / star_k.max()).astype(np.float32)
    sp_col = np.stack([0.65 + 0.35 * spectrum(k) for k in rng.uniform(-1, 1, max(args.glints, 1))]).astype(np.float32)

    def shake_at(t):
        """Handheld shake: 4 harmonics per axis (x, y, roll)."""
        o = np.zeros(3)
        for a in range(3):
            for h in range(4):
                f = (0.6, 1.7, 3.9, 8.3)[h]
                o[a] += math.sin(t * f * 2 * math.pi * 0.35 + shake_ph[a, h]) / (1 + h) ** 1.2
        return o * np.array([args.shake * W, args.shake * W, args.shake * 2.5])

    Y, X = np.mgrid[0:H, 0:W].astype(np.float32)
    H2, W2 = H // 2, W // 2
    Y2, X2 = np.mgrid[0:H2, 0:W2].astype(np.float32)

    f_lo, f_hi = 0, n_frames
    if args.range and not still:
        a_, b_ = args.range.split(":")
        f_lo, f_hi = int(a_), min(n_frames, int(b_))
    has_audio = bool(args.input) and Path(args.input).suffix.lower() in vslib.VIDEO_EXT and not args.range
    writer = None if still else vslib.VideoWriter(args.out, W, H, args.fps, crf=args.crf,
                                                  audio_from=args.input if has_audio else None)
    t0 = time.time()
    for fi in range(f_lo, f_hi):
        t = args.at if still else fi / args.fps
        if src is not None:
            fr = src.frame(int(t * args.fps))
            if fr.shape[:2] != (H, W):
                s = max(W / fr.shape[1], H / fr.shape[0])
                im = Image.fromarray(vslib.to_uint8(fr)).resize((int(fr.shape[1] * s + 1), int(fr.shape[0] * s + 1)),
                                                                Image.BICUBIC)
                ox, oy = (im.width - W) // 2, (im.height - H) // 2
                fr = np.asarray(im, np.float32)[oy:oy + H, ox:ox + W] / 255
        else:
            fr = vslib.procedural_texture(W, H, t)[..., :3]
        img = np.clip(fr, 0, 1).astype(np.float32) ** 2.2                       # linear light

        # ---- shake (camera moves over the prism plate)
        sk = shake_at(t)
        cr, sr_ = math.cos(sk[2]), math.sin(sk[2])
        Xs = W / 2 + cr * (X - W / 2) - sr_ * (Y - H / 2) + sk[0]
        Ys = H / 2 + sr_ * (X - W / 2) + cr * (Y - H / 2) + sk[1]

        # water flow: the prism borders sway and drift like a slow liquid surface
        # (two-stage domain-warped fBm + travelling swells, on a coarse grid, upsampled)
        if args.flow > 0:
            st = 6
            xl, yl = Xs[::st, ::st] / W * args.flow_scale, Ys[::st, ::st] / W * args.flow_scale
            tf = t * args.flow_speed
            qx = vslib.fbm(perlin, xl + 0.6 * tf, yl, np.full_like(xl, tf), octaves=2)
            qy = vslib.fbm(perlin, xl + 5.2, yl - 0.4 * tf, np.full_like(xl, tf + 3.0), octaves=2)
            rx = vslib.fbm(perlin, 1.7 * xl + 1.8 * qx + 0.8 * tf + 1.7, 1.7 * yl + 1.8 * qy,
                           np.full_like(xl, 1.3 * tf + 6.0), octaves=3, gain=0.35)
            ry = vslib.fbm(perlin, 1.7 * xl + 1.8 * qx + 8.3, 1.7 * yl + 1.8 * qy - 0.6 * tf,
                           np.full_like(xl, 1.3 * tf + 9.0), octaves=3, gain=0.35)
            sw_x = np.zeros_like(xl)
            sw_y = np.zeros_like(xl)
            for wi in range(3):                                      # slow swells crossing the frame
                ang_w = swell_dir[wi]
                ph_w = (xl * math.cos(ang_w) + yl * math.sin(ang_w)) * swell_k[wi] - t * swell_w[wi] * args.flow_speed * 8
                sw_x += np.sin(ph_w) * math.cos(ang_w) / (wi + 1)
                sw_y += np.sin(ph_w) * math.sin(ang_w) / (wi + 1)
            fx = (0.6 * qx + rx) + args.ripple * sw_x
            fy = (0.6 * qy + ry) + args.ripple * sw_y
            up = lambda a: np.asarray(Image.fromarray(a.astype(np.float32)).resize(
                (a.shape[1] * st, a.shape[0] * st), Image.BICUBIC))[:H, :W]
            wx, wy = up(fx) * args.flow * W, up(fy) * args.flow * W
            Xp, Yp = Xs + wx, Ys + wy
        else:
            wx = wy = 0.0
            Xp, Yp = Xs, Ys
        # ---- prism plates
        sharp = np.zeros((H, W, 3), np.float32)
        edge_glint = np.zeros((H, W), np.float32)
        cellvis = np.zeros((H, W, 3), np.float32)
        for pi_, pl in enumerate(plates):
            ang = pang[pi_] + args.spin * t * (1 if pi_ % 2 == 0 else -0.7)
            shift = (math.cos(pdir[pi_]) * args.drift * W * t, math.sin(pdir[pi_]) * args.drift * W * t)
            cid, cx, cy, lx, ly, e, nx, ny = pl.cells(Xp, Yp, ang, shift)
            th = pl.rot[cid] + 0.2 * np.sin(t * 0.25 + pl.ph[cid, 0])
            z = pl.zoom[cid] / args.zoom
            ct, st = np.cos(th), np.sin(th)
            lx_f = lx * pl.flip[cid]
            mx = (ct * lx_f - st * ly) * z
            my = (st * lx_f + ct * ly) * z
            osc = 0.8 + 0.2 * np.sin(t * 0.25 + pl.ph[cid, 1])
            bx = W / 2 + (cx - W / 2) / args.zoom + pl.off[cid, 0] * osc
            by = H / 2 + (cy - H / 2) / args.zoom + pl.off[cid, 1] * osc
            bx = bx + wx * args.content_flow
            by = by + wy * args.content_flow
            acc = np.zeros((H, W, 3), np.float32)
            edge_w = e ** 3 * args.edge_dispersion * W
            for k, w in zip(ks, sw):
                s_ = 1 + args.dispersion * k
                acc += bilerp(img, bx + mx * s_ + nx * edge_w * k, by + my * s_ + ny * edge_w * k) * w
            # cut-glass facet: tilt gradient + bright bevel at the prism edges
            tilt = (lx * pl.light[cid, 0] + ly * pl.light[cid, 1]) / pl.size
            shade = pl.gain[cid] * (1 + args.facet * tilt * 2)
            bev = np.clip((e - 0.84) / 0.16, 0, 1) ** 2 * args.bevel * pl.bev[cid] * \
                (0.6 + 0.4 * np.sin(t * 0.8 + pl.ph[cid, 2]))
            lum_here = vslib.luminance(acc)
            layer = acc * np.clip(shade, 0.2, None)[..., None] + (bev * (0.25 + lum_here))[..., None] * \
                np.array([1.0, 0.98, 0.95], np.float32)
            sharp += layer * pw[pi_]
            # light concentrated on the prism edges (all cells, thin) -> source of the glints
            edge_glint += np.clip((e - 0.9) / 0.1, 0, 1) ** 1.5 * (0.2 + lum_here) * (0.5 + pl.bev[cid])
            if args.show == "cells":
                cellvis += np.stack([np.cos(cid * 0.37), np.sin(cid * 0.71), e], -1).astype(np.float32) * 0.5 + 0.25

        # ---- light: highlights become HDR light sources
        lum = vslib.luminance(sharp)
        lights = sharp * (np.clip(lum - args.threshold ** 2.2, 0, None) /
                          np.maximum(lum, 1e-4))[..., None] * args.light_gain
        hdr = sharp + lights

        if args.show in ("sharp", "cells", "light"):
            out = {"sharp": sharp ** (1 / 2.2), "cells": cellvis, "light": np.clip(lights, 0, 1) ** (1 / 2.2)}[args.show]
        else:
            # ---- lens: polygon bokeh with breathing focus (half res, FFT)
            breath = 0.5 + 0.5 * math.sin(t * args.breath_speed * 2 * math.pi + 1.3)
            defocus = 1 - args.focus_breath * breath ** 3                       # mostly soft, briefly crisp
            hdr2 = vslib.downsample(hdr, 2) if H % 2 == 0 and W % 2 == 0 else hdr[::2, ::2]
            lt2 = vslib.downsample(lights, 2) if H % 2 == 0 and W % 2 == 0 else lights[::2, ::2]
            hdr2 = hdr2[:H2, :W2]
            lt2 = lt2[:H2, :W2]
            r_soft = max(0.6, args.bokeh * W2 * defocus)
            ang_k = 15 + 8 * math.sin(t * 0.3)
            soft = vslib.fft_convolve(hdr2, poly_kernel(r_soft, args.blades, ang_k, rim=0.0, soft=0.6))
            r_big = max(1.0, args.bokeh_big * W2 * (0.35 + 0.65 * defocus))
            big = vslib.fft_convolve(lt2, poly_kernel(r_big, args.blades, ang_k, rim=0.0, soft=0.7))
            # ---- shake blur: average along the shake velocity during the shutter
            v = (shake_at(t + 0.5 / args.fps) - shake_at(t - 0.5 / args.fps)) * args.motion_blur
            da = 0.6 + 0.9 * math.sin(t * 0.21) + 0.4 * math.sin(t * 0.53 + 1)       # constant drag direction
            v = v + np.array([math.cos(da), math.sin(da), 0.0]) * args.smear * W
            comb = soft + big * 0.8
            # light trails: highlights smeared along a slowly turning direction (long-exposure drag)
            if args.trail > 0:
                ta = 0.6 + 0.9 * math.sin(t * 0.21) + 0.4 * math.sin(t * 0.53 + 1)
                tdx, tdy = math.cos(ta), math.sin(ta)
                Lt = args.trail * W2
                tr = np.zeros_like(lt2)
                for j in range(12):
                    u = j / 11
                    tr += bilerp(lt2, X2 - tdx * Lt * u, Y2 - tdy * Lt * u) * (1 - u)
                comb = comb + tr / 6 * 0.9
            # point glints -> crisp polygon bokeh discs in 3 sizes (depth layers)
            if args.glints > 0:
                gx = (glx * W2 + sk[0] / 2 + glv[:, 0] * t * W2 * 0.02) % W2
                gy = (gly * H2 + sk[1] / 2 + glv[:, 1] * t * H2 * 0.02) % H2
                gix, giy = gx.astype(np.int64), gy.astype(np.int64)
                base_l = vslib.luminance(hdr2)[giy, gix]
                tw = np.clip(np.sin(t * glf + glp), 0, 1) ** 4
                val = np.clip(base_l - 0.25, 0, None) ** 1.5 * tw * args.glint_gain
                gcol = hdr2[giy, gix] / np.maximum(base_l, 1e-3)[:, None]
                for b in range(3):
                    m = glb == b
                    imp = np.zeros((H2, W2, 3), np.float32)
                    np.add.at(imp, (giy[m], gix[m]), gcol[m] * val[m, None] * (b + 1) ** 2 * 40)
                    rad = args.bokeh_big * W2 * (0.25, 0.5, 0.9)[b] * (0.5 + 0.5 * defocus)
                    comb = comb + vslib.fft_convolve(imp, poly_kernel(rad, args.blades, ang_k, rim=0.0, soft=0.6))
            if abs(v[0]) + abs(v[1]) > 0.5:
                mb = np.zeros_like(comb)
                taps = 15
                for j in range(taps):
                    u = j / (taps - 1) - 0.5
                    mb += bilerp(comb, X2 - v[0] / 2 * u, Y2 - v[1] / 2 * u)
                comb = mb / taps
            comb_up = np.stack([np.asarray(Image.fromarray(comb[..., c].astype(np.float32)).resize((W, H), Image.BICUBIC))
                                for c in range(3)], -1)
            sharp_mix = (1 - defocus) * 0.5                                    # never fully crisp
            out = hdr * sharp_mix + comb_up * (1 - sharp_mix)
            # organic shimmer: bright fine details of the prism light, gated by a fast-moving flicker field,
            # smeared a little along the drag and split into rainbow -> glints that come from the light itself
            if args.shimmer > 0:
                Lh = vslib.luminance(hdr)
                hp = np.clip(Lh - vslib.box_blur(Lh[..., None], max(2, W // 70))[..., 0] * 1.05, 0, None)
                st3 = 3
                xs3, ys3 = X[::st3, ::st3] / W * args.shimmer_scale, Y[::st3, ::st3] / W * args.shimmer_scale
                n1 = vslib.fbm(perlin, xs3 + t * 0.9, ys3 - t * 0.6, np.full_like(xs3, t * 1.7 + 20), octaves=3)
                gate = np.clip((n1 - 0.15) * 4, 0, 1) ** 2
                gate = np.asarray(Image.fromarray(gate.astype(np.float32)).resize(
                    (gate.shape[1] * st3, gate.shape[0] * st3), Image.BILINEAR))[:H, :W]
                gcol = hdr / np.maximum(Lh, 1e-3)[..., None]
                Lb = vslib.box_blur(Lh[..., None], max(4, W // 30))[..., 0]
                bright = np.clip((Lb - 0.35) / 0.5, 0, 1) ** 1.5                 # glints live on the light, not everywhere
                g = ((edge_glint * 1.5 + hp * 2.0) * gate * (0.25 + bright))[..., None] * (0.5 + 0.5 * gcol)
                g2 = vslib.downsample(g, 2)[:H2, :W2] if H % 2 == 0 and W % 2 == 0 else g[::2, ::2]
                Ls = args.smear * W2 * 3.0 + 4
                gs = np.zeros_like(g2)
                # per-pixel streak direction: follows the water flow, biased by the drag -> swirling wisps
                if isinstance(wx, np.ndarray):
                    fdx, fdy = wx[::2, ::2][:H2, :W2], wy[::2, ::2][:H2, :W2]
                    fdx, fdy = -fdy, fdx                                         # along the swirl, not across
                else:
                    fdx = np.zeros((H2, W2), np.float32)
                    fdy = fdx
                nrm = np.sqrt(fdx ** 2 + fdy ** 2) + 1e-6
                ddx = fdx / nrm + 0.5 * math.cos(da)
                ddy = fdy / nrm + 0.5 * math.sin(da)
                nrm = np.sqrt(ddx ** 2 + ddy ** 2) + 1e-6
                ddx, ddy = ddx / nrm, ddy / nrm
                for j in range(13):
                    u = j / 12 - 0.5
                    smp = np.stack([bilerp(g2[..., c:c + 1], X2 - ddx * Ls * u + (c - 1) * ddx * 1.2,
                                           Y2 - ddy * Ls * u + (c - 1) * ddy * 1.2)[..., 0]
                                    for c in range(3)], -1)
                    gs += smp * (1 - abs(u))
                gs = vslib.box_blur(gs / 6.5, 1)
                gs_up = np.stack([np.asarray(Image.fromarray(gs[..., c].astype(np.float32)).resize((W, H), Image.BICUBIC))
                                  for c in range(3)], -1)
                out = out + gs_up * args.shimmer
            # tiny star sparkles (optional, off by default: reads artificial) on the bright areas (not defocused)
            if args.sparkles > 0:
                n_sp = min(args.sparkles, args.glints)
                sx = np.clip(((glx[:n_sp] * W2 + sk[0] / 2 + glv[:n_sp, 0] * t * W2 * 0.02) % W2) * 2, 0, W - 1)
                sy = np.clip(((gly[:n_sp] * H2 + sk[1] / 2 + glv[:n_sp, 1] * t * H2 * 0.02) % H2) * 2, 0, H - 1)
                six, siy = sx.astype(np.int64), sy.astype(np.int64)
                bl = vslib.luminance(comb_up)[siy, six]
                pulse = np.clip(np.sin(t * glf[:n_sp] * 2.2 + glp[:n_sp] * 3), 0, 1) ** 16
                amp = np.clip(bl - 0.3, 0, None) * pulse * args.sparkle_gain * 60
                imp = np.zeros((H, W, 3), np.float32)
                np.add.at(imp, (siy, six), sp_col[:n_sp] * amp[:, None])
                out = out + vslib.fft_convolve(imp, star_k)
            # bloom on the lights
            hi = np.clip(out - 0.9, 0, None)
            out = out + vslib.soft_bloom(hi, radii=(3, 10, 28), weights=(0.5, 0.4, 0.3), core=0.0) * 0.6
            out = vslib.tonemap(out, args.exposure * 1.15)
            out = np.clip((out - 0.5) * args.contrast + 0.5, 0, None)
            l_ = vslib.luminance(out)[..., None]
            out = l_ + (out - l_) * args.saturation
            out = out * (1 - args.pearl) + args.pearl * np.array([0.93, 0.92, 0.9], np.float32) * (0.5 + 0.5 * l_)
            out = out * (1 + args.warmth * np.array([1.0, 0.3, -0.7], np.float32))
            vig = 1 - 0.25 * (((X / W - 0.5) * 1.3) ** 2 + ((Y / H - 0.5) * 1.1) ** 2)
            out = out * vig[..., None]
            if args.grain > 0:
                out = out + np.random.default_rng(fi).normal(0, args.grain, (H, W, 1)).astype(np.float32)
        out8 = vslib.to_uint8(out)
        if still:
            Image.fromarray(out8).save(args.out)
        else:
            writer.write(out8)
        if (fi - f_lo) % 15 == 0 or still:
            el = time.time() - t0
            done = fi - f_lo + 1
            print(f"frame {fi + 1}/{f_hi}  {el:.0f}s  (~{el / done * (f_hi - fi - 1) / 60:.1f} min left)", flush=True)
    if writer:
        writer.close()
    print("wrote", args.out)


if __name__ == "__main__":
    main()
