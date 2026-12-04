#!/usr/bin/env python3
"""Method 04 — Glossy Surface (code-only port of the TD POP 'pattern -> copy -> skin -> twist' chrome sculpture).

TD network (POPs)                                     code equivalent here
  Pattern POP (Points 300, cosine/sine,               ring c(θ) = (cos θ, sin θ, 0.1·sin 15θ)
     Cycles 1,1,15, Map High Z 0.1)
  LineSmooth POP (box, edge dist 0.025)               analytic curve -> already smooth
  Copy POP (Copies 40, Uniform Scale 1.05)            ring k scaled by 1.05^k
  Skin POP -> Extrude POP (0.15, per edge)            surface between successive rings (thickness omitted)
  Twist POP (Strength 20) -> Normal POP               rotate about an axis by strength°·coord, normals from the grid
  Transform POP (Rotate X = absTime.seconds * -5)     tumble animation
  Copy (Copies 15, Rotate Z 7, Scale 1.15) -> Select  15 nested copies
  Geometry COMP (Ty 0.2, Scale 1.5) + PBR MAT         surfel render + studio environment reflection,
     (Roughness 0.013)                                   roughness = highlight sharpness
  Render -> Level (Black 0.15, Gamma 1.5)             level()
  Luma Blur + Ramp (Black filter 22, White 1)         depth_of_field()

Examples:
  python3 glossy_surface.py --out glossy.png
  python3 glossy_surface.py --out glossy.mp4 --seconds 8
  python3 glossy_surface.py --out glossy.mp4 --twist 35 --copies 8 --tint 1,0.8,0.5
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
from texture_lookup_points import parse_wh  # noqa: E402


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=6)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--points", type=int, default=300, help="Pattern points (ring resolution base)")
    p.add_argument("--cycles-z", type=float, default=15, help="Pattern cycles on Z")
    p.add_argument("--map-z", type=float, default=0.1, help="Map High Z (ripple height)")
    p.add_argument("--rings", type=int, default=40, help="Copy POP copies")
    p.add_argument("--ring-scale", type=float, default=1.05)
    p.add_argument("--twist", type=float, default=20, help="Twist strength, degrees per unit")
    p.add_argument("--twist-axis", default="x", choices=["x", "y", "z"])
    p.add_argument("--spin", type=float, default=-5, help="Rotate X = t * spin (deg/s)")
    p.add_argument("--copies", type=int, default=15)
    p.add_argument("--copy-rot", type=float, default=7, help="Rotate Z per copy (deg)")
    p.add_argument("--copy-scale", type=float, default=1.15)
    p.add_argument("--roughness", type=float, default=0.013)
    p.add_argument("--micro", type=float, default=0.025, help="micro surface relief (normal noise, 5 octaves)")
    p.add_argument("--micro-freq", type=float, default=40.0)
    p.add_argument("--metal", type=float, default=0.35, help="Fresnel F0 (0.04 plastic .. 0.9 chrome)")
    p.add_argument("--base", default="0.01,0.012,0.015", help="diffuse base colour")
    p.add_argument("--tint", default="1,1,1", help="key light tint")
    p.add_argument("--input", help="image/video used as the environment the chrome reflects (lat-long lookup)")
    p.add_argument("--env-gain", type=float, default=0.8, help="brightness of the --input environment")
    p.add_argument("--yaw", type=float, default=0)
    p.add_argument("--pitch", type=float, default=0)
    p.add_argument("--fov", type=float, default=35)
    p.add_argument("--zoom", type=float, default=1.8, help=">1 crops into the sculpture")
    p.add_argument("--quality", type=float, default=2.0, help="sampling density (1 = fast preview with visible surfel dots, 2 = clean)")
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--dof", type=float, default=5)
    p.add_argument("--black", type=float, default=0.15)
    p.add_argument("--gamma", type=float, default=1.5)
    return p.parse_args(argv)


def rot(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], np.float32)
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float32)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], np.float32)


def base_surface(a):
    """Skinned rings, in a parametric (v, u) grid so normals come from finite differences."""
    nu = int(max(a.points, 2 * a.cycles_z * 24) * a.quality)
    nv = int(a.rings * 4 * a.quality)
    th = np.linspace(0, 2 * np.pi, nu, endpoint=False, dtype=np.float32)
    k = np.linspace(0, a.rings - 1, nv, dtype=np.float32)
    ring = np.stack([np.cos(th), np.sin(th), a.map_z * np.sin(a.cycles_z * th)], -1)   # (nu, 3)
    scale = (a.ring_scale ** k)[:, None, None]
    P = ring[None] * scale                                                               # (nv, nu, 3)
    # Twist: rotate around axis by strength * coordinate-along-axis
    ax = "xyz".index(a.twist_axis)
    ang = np.radians(a.twist) * P[..., ax]
    c, s = np.cos(ang), np.sin(ang)
    i, j = [d for d in range(3) if d != ax]
    Pi, Pj = P[..., i].copy(), P[..., j].copy()
    P[..., i], P[..., j] = c * Pi - s * Pj, s * Pi + c * Pj
    return P


def normals_and_spacing(P):
    du = np.roll(P, -1, 1) - np.roll(P, 1, 1)                 # wraps around the ring
    dv = np.gradient(P, axis=0)
    n = np.cross(du, dv)
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9
    spacing = np.maximum(np.linalg.norm(du, axis=-1) / 2, np.linalg.norm(dv, axis=-1))
    return n.reshape(-1, 3), spacing.reshape(-1)


def env(R, rough, tint):
    """Studio environment in view space: overhead softbox + two coloured vertical strips."""
    w = 0.02 + rough * 3
    ss = lambda e0, e1, x: np.clip((x - e0) / (e1 - e0), 0, 1) ** 2 * (3 - 2 * np.clip((x - e0) / (e1 - e0), 0, 1))  # noqa: E731
    key = ss(0.55 - w, 0.55 + w, R[:, 1]) * ss(0.55 + w, 0.45 - w, np.abs(R[:, 0])) * 4.0
    left = ss(0.06 + w, 0.0, np.abs(R[:, 0] + 0.82)) * ss(-0.6, -0.4, R[:, 1]) * 2.2
    right = ss(0.05 + w, 0.0, np.abs(R[:, 0] - 0.78)) * ss(-0.5, -0.3, R[:, 1]) * 1.6
    floor = ss(-0.2, -0.9, R[:, 1]) * 0.05
    col = key[:, None] * tint + left[:, None] * np.array([0.55, 0.75, 1.0]) \
        + right[:, None] * np.array([1.0, 0.72, 0.4]) + floor[:, None]
    return col.astype(np.float32)


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    base_c = np.array([float(x) for x in a.base.split(",")], np.float32)
    tint = np.array([float(x) for x in a.tint.split(",")], np.float32)

    P0 = base_surface(a)
    n0, sp0 = normals_and_spacing(P0)
    P0 = P0.reshape(-1, 3)
    if a.micro > 0:                     # hammered-metal micro relief: multi-octave noise on normals + tiny ripple
        mn = vslib.fine_noise(P0, 0.0, a.micro_freq, 0.0, seed=21, octaves=5, gain=0.6)
        P0 = P0 + n0 * (mn[:, :1] * a.micro * 0.02)
        n0 = n0 + mn * a.micro
        n0 /= np.linalg.norm(n0, axis=1, keepdims=True)
    copies = [(rot("z", a.copy_rot * c), a.copy_scale ** c) for c in range(a.copies)]
    extent = float(np.abs(P0).max())
    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    print(f"[glossy_surface] {len(P0):,} pts x {a.copies} copies = {len(P0) * a.copies:,}, {total} frame(s)",
          file=sys.stderr)
    dist = extent * 1.1 / (math.tan(math.radians(a.fov) / 2) * min(W / H, 1.0)) / a.zoom
    src = vslib.FrameSource(a.input, 480, a.fps) if a.input else None
    t0 = time.time()
    for i in range(total):
        t = i / a.fps
        Rx = rot("x", t * a.spin)
        pts, nrm, spc = [], [], []
        for Rz, sc in copies:
            M = Rz @ Rx
            pts.append(P0 @ M.T * sc)
            nrm.append(n0 @ M.T)
            spc.append(sp0 * sc)
        pts = np.concatenate(pts) * 1.5 + np.array([0, 0.2, 0], np.float32)  # Geo COMP Ty 0.2, Scale 1.5
        nrm = np.concatenate(nrm)
        spc = np.concatenate(spc) * 1.5
        cam = vslib.Camera(W * S, H * S, a.fov, dist * 1.5, a.yaw, a.pitch)
        xy, depth = cam.project(pts)
        vis = (depth > 0.05) & (xy[:, 0] > -8) & (xy[:, 0] < W * S + 8) & (xy[:, 1] > -8) & (xy[:, 1] < H * S + 8)
        xy, depth, pv, nv, sv = xy[vis], depth[vis], cam.rotate(pts[vis]), cam.rotate(nrm[vis]), spc[vis]
        V = np.stack([-pv[:, 0], -pv[:, 1], dist * 1.5 - pv[:, 2]], 1)
        V /= np.linalg.norm(V, axis=1, keepdims=True)
        ndv = (nv * V).sum(1)
        nv = np.where(ndv[:, None] < 0, -nv, nv)                              # two-sided
        ndv = np.abs(ndv)
        Rr = 2 * ndv[:, None] * nv - V
        fres = a.metal + (1 - a.metal) * (1 - ndv) ** 5
        envc = env(Rr, a.roughness, tint)
        if src is not None:                                                  # reflect the video (lat-long env map)
            u = 0.5 + np.arctan2(Rr[:, 0], -Rr[:, 2]) / (2 * np.pi)
            v = 0.5 - np.clip(Rr[:, 1], -1, 1) * 0.5
            vid = src.sample(u * 2.0, v, i)
            envc = envc + vid ** 2.2 * a.env_gain * (0.3 + 0.7 * (Rr[:, 1:2] > -0.2))   # linearised, darker floor
        col = base_c * (0.3 + 0.7 * ndv[:, None]) + envc * fres[:, None]
        rgba = np.concatenate([col, np.ones((len(col), 1), np.float32)], 1)
        px = sv * cam.f * (H * S) / 2 / depth * 1.4                              # surfel footprint in px
        psize = np.clip(np.ceil(px), 1, 6).astype(np.int64)
        img, zb = vslib.splat_points(xy, depth, rgba, W * S, H * S, mode="opaque", point_size=psize,
                                     return_depth=True)
        img, zb = vslib.fill_holes(img, zb, iters=4 * S)                       # close gaps of big surfels
        img = vslib.downsample(img, S)
        zb = zb[::S, ::S]
        if a.dof > 0:
            img = vslib.depth_of_field(img, zb, near_range=dist * 0.6, max_radius=int(a.dof))
        img = vslib.level(img, black=a.black * 0.1, gamma=a.gamma)
        frame = vslib.to_uint8(vslib.glow(img, max(2, W // 200), 0.25))
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(i + 1) / (time.time() - t0):.1f} fps", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[glossy_surface] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
