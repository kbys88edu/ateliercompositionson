#!/usr/bin/env python3
"""Method 06 — Point-cloud particles + line break (code-only port of TD POPs 'Lines / Point Cloud').

TD network (tutorial)                                  code equivalent here
  Point File In POP (.ply, Color Fields r g b)          read_ply()  (or --input image -> Method 01 cloud)
  Transform POP (Rotate -90, position)                  --rotate rx,ry,rz  --translate
  Particle POP  Max Particles 100000, Birth Rate 100000  --max-particles / --birth (per second)
                Input Attributes: Color                  particles inherit the cloud colour
                Randomize Input Points: OFF              emitted in file order -> lines jump across the scan
                Life Expect 2, Speed 4                   --life 2 --speed 4 (x --speed-scale)
  Line Break POP                                         consecutive particles joined, broken when too long
  Null -> two Geometry COMPs (lines / points)            lines drawn thin + dim, points brighter
  Render -> Level                                        level()

Examples:
  python3 point_cloud_lines.py --ply scan.ply --out lines.mp4 --seconds 8
  python3 point_cloud_lines.py --input photo.jpg --out lines.mp4          # no scan? lift a photo to 3D
  python3 point_cloud_lines.py --ply scan.ply --out still.png --rotate -90,0,0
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
    src = p.add_mutually_exclusive_group()
    src.add_argument("--ply", help="point cloud .ply (photogrammetry / LiDAR scan)")
    src.add_argument("--input", help="image instead of a scan: luma-displaced grid (Method 01)")
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--rotate", default="0,0,0", help="Transform POP rotate x,y,z degrees (scans often need -90,0,0)")
    p.add_argument("--translate", default="0,0,0")
    p.add_argument("--max-points", type=int, default=400000, help="subsample big scans to this many input points")
    p.add_argument("--max-particles", type=int, default=220000)
    p.add_argument("--birth", type=float, default=220000, help="particles born per second (TD Birth Rate)")
    p.add_argument("--randomize", action="store_true", help="Randomize Input Points ON (lines get short & local)")
    p.add_argument("--life", type=float, default=2.0)
    p.add_argument("--speed", type=float, default=4.0, help="TD Speed")
    p.add_argument("--speed-scale", type=float, default=0.0015, help="TD speed units -> scene units/s (scene ~2 wide)")
    p.add_argument("--drag", type=float, default=0.6)
    p.add_argument("--line-order", default="slot", choices=["slot", "born"],
                   help="slot = particle pool order (recycled slots -> long lines across the scan, TD look); born = emission order")
    p.add_argument("--line-max", type=float, default=1.6, help="Line Break: break segments longer than this (scene units)")
    p.add_argument("--line-every", type=int, default=400, help="Line Break: keep 1 connected pair out of N")
    p.add_argument("--line-alpha", type=float, default=0.35)
    p.add_argument("--point-gain", type=float, default=2.0)
    p.add_argument("--static-cloud", type=float, default=0.5, help="dim copy of the full cloud behind particles (0=off)")
    p.add_argument("--mono", action="store_true", help="greyscale (the reference look)")
    p.add_argument("--yaw", type=float, default=-25)
    p.add_argument("--pitch", type=float, default=12)
    p.add_argument("--orbit", type=float, default=40)
    p.add_argument("--fov", type=float, default=40)
    p.add_argument("--zoom", type=float, default=1.0)
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--seed", type=int, default=2)
    return p.parse_args(argv)


def rot_matrix(rx, ry, rz):
    a, b, c = np.radians([rx, ry, rz])
    Rx = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    Ry = np.array([[np.cos(b), 0, np.sin(b)], [0, 1, 0], [-np.sin(b), 0, np.cos(b)]])
    Rz = np.array([[np.cos(c), -np.sin(c), 0], [np.sin(c), np.cos(c), 0], [0, 0, 1]])
    return (Rz @ Ry @ Rx).astype(np.float32)


def load_cloud(a, rng):
    if a.ply:
        xyz, rgb = vslib.read_ply(a.ply)
    else:
        tex = vslib.read_image(a.input) if a.input else vslib.procedural_texture()
        th, tw = tex.shape[:2]
        rows = int(round((160000 / (tw / th)) ** 0.5))
        xyz, u, v = make_grid(int(rows * tw / th), rows, tw / th, 1.0, rng)
        rgb = vslib.sample_texture(tex, u, v)[:, :3]
        xyz[:, 2] += (vslib.luminance(rgb) - 0.5) * 0.5
        order = np.argsort(rng.random(len(xyz)) + np.floor(np.arange(len(xyz)) / 4000))  # scan-like chunk order
        xyz, rgb = xyz[order], rgb[order]
    if len(xyz) > a.max_points:                                   # keep file order (matters for lines)
        keep = np.sort(rng.choice(len(xyz), a.max_points, replace=False))
        xyz, rgb = xyz[keep], rgb[keep]
    xyz = xyz @ rot_matrix(*[float(x) for x in a.rotate.split(",")]).T
    xyz -= (xyz.min(0) + xyz.max(0)) / 2                          # centre + fit to ~2 units
    xyz /= max(float(np.abs(xyz).max()), 1e-6)
    xyz += np.array([float(x) for x in a.translate.split(",")], np.float32)
    if a.mono:
        rgb = np.repeat(vslib.luminance(rgb)[:, None], 3, 1)
    return xyz.astype(np.float32), rgb.astype(np.float32)


def segment_points(p0, p1, c0, c1, px_len, max_samples=64):
    """Rasterise line segments by sampling points along them (density ~1 per output pixel)."""
    n = np.clip(px_len.astype(np.int64), 2, max_samples)
    idx = np.repeat(np.arange(len(n)), n)
    t = (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n - 1, n)
    t = t[:, None].astype(np.float32)
    return p0[idx] * (1 - t) + p1[idx] * t, c0[idx] * (1 - t) + c1[idx] * t


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(a.seed)
    cloud, ccol = load_cloud(a, rng)
    N = len(cloud)
    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else max(1, int(2.5 * a.life * a.fps))  # still: after slots recycle
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    print(f"[point_cloud_lines] cloud {N:,} pts, max particles {a.max_particles:,}, {total} frames", file=sys.stderr)

    cap = a.max_particles
    pos = np.zeros((cap, 3), np.float32); vel = np.zeros_like(pos); col = np.zeros_like(pos)
    age = np.full(cap, np.inf, np.float32); src = np.zeros(cap, np.int64)
    born = np.zeros(cap, np.int64)                                 # emission serial -> line order
    cursor, serial, carry = 0, 0, 0.0
    dt = 1.0 / a.fps
    t0 = time.time()
    for i in range(total):
        # ---- Particle POP: emit from input points
        carry += a.birth * dt
        n_new = int(carry); carry -= n_new
        dead = np.flatnonzero(age >= a.life)
        n_new = min(n_new, len(dead))
        if n_new:
            slot = rng.permutation(dead)[:n_new] if not a.randomize else dead[:n_new]
            ids = rng.integers(0, N, n_new) if a.randomize else (cursor + np.arange(n_new)) % N
            cursor = (cursor + n_new) % N
            pos[slot], col[slot], src[slot] = cloud[ids], ccol[ids], ids
            d = rng.normal(size=(n_new, 3)).astype(np.float32)
            d /= np.linalg.norm(d, axis=1, keepdims=True)
            vel[slot] = d * a.speed * a.speed_scale * rng.uniform(0.3, 1.0, (n_new, 1))
            age[slot] = 0
            born[slot] = serial + np.arange(n_new); serial += n_new
        alive = np.flatnonzero(age < a.life)
        pos[alive] += vel[alive] * dt * 10
        vel[alive] *= (1 - a.drag * dt)
        age[alive] += dt
        if not want_video and i < total - 1:
            continue

        # ---- render
        k = i / max(total - 1, 1)
        dist = 1.35 / (np.tan(np.radians(a.fov) / 2) * min(W / H, 1.0)) / a.zoom
        cam = vslib.Camera(W * S, H * S, a.fov, dist, a.yaw + (k - 0.5) * a.orbit, a.pitch)
        fade = np.clip(1 - age[alive] / a.life, 0, 1)[:, None] ** 0.7
        P, C = pos[alive], col[alive] * fade
        if a.line_order == "born":                                 # Line Break POP: which particles get joined
            order = np.argsort(born[alive])
            b_o = born[alive][order]
            seg_ok = np.diff(b_o) == 1
        else:
            order = np.arange(len(alive))
            b_o = alive
            seg_ok = np.diff(b_o) == 1
        P_o, C_o = P[order], C[order]
        seg_ok &= (b_o[1:] % max(1, a.line_every)) == 0
        L = np.linalg.norm(P_o[1:] - P_o[:-1], axis=1)
        seg_ok &= (L < a.line_max) & (L > 1e-4)
        s0, s1 = P_o[:-1][seg_ok], P_o[1:][seg_ok]
        pts_xyz, pts_rgba = [P], [np.concatenate([C * a.point_gain, np.ones((len(C), 1), np.float32)], 1)]
        if a.static_cloud > 0:                                     # Geo COMP 2: the points
            step = max(1, N // 150000)
            pts_xyz.append(cloud[::step])
            pts_rgba.append(np.concatenate([ccol[::step] * a.static_cloud, np.ones((len(cloud[::step]), 1), np.float32)], 1))
        allp, allc = np.concatenate(pts_xyz), np.concatenate(pts_rgba)
        xy, depth = cam.project(allp)
        img = vslib.splat_points(xy, depth, allc, W * S, H * S, mode="additive", point_size=1, gain=1.0)
        if len(s0):                                                # Geo COMP 1: the lines, own layer
            xy0, _ = cam.project(s0); xy1, _ = cam.project(s1)
            pl = np.linalg.norm(xy1 - xy0, axis=1)
            lp, lc = segment_points(s0, s1, C_o[:-1][seg_ok], C_o[1:][seg_ok], pl, max_samples=4096)
            lxy, ld = cam.project(lp)
            ok = (lxy[:, 0] >= 0) & (lxy[:, 0] < W * S) & (lxy[:, 1] >= 0) & (lxy[:, 1] < H * S)
            lin = lxy[ok, 1].astype(np.int64) * (W * S) + lxy[ok, 0].astype(np.int64)
            acc = np.zeros((W * S * H * S, 3), np.float32)
            for c in range(3):                                     # plain additive (no density normalisation)
                acc[:, c] = np.bincount(lin, weights=lc[ok, c], minlength=W * S * H * S)
            img = img + acc.reshape(H * S, W * S, 3) * a.line_alpha
        img = vslib.downsample(img, S)
        img = vslib.level(vslib.glow(img, max(2, W // 200), 0.3), gamma=1.2, contrast=1.1)
        frame = vslib.to_uint8(img)
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  alive {len(alive):,}  segs {int(seg_ok.sum()):,}  "
                  f"{(i + 1) / (time.time() - t0):.1f} fps", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[point_cloud_lines] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
