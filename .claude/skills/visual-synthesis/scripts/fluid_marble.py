#!/usr/bin/env python3
"""Method 09 — FLIP marble particles with bokeh (code-only port of a Houdini FLIP tutorial, kotov.cgl 'part I').

Look: a sheet of tiny glossy spheres in two colours (crimson / near-black, white sparkles) swirled into
marbling by a fluid, filmed macro with a very shallow depth of field and hexagonal bokeh.

Houdini network (tutorial)                             code equivalent here
  Box SOP (size 1)                                     unit-square sim domain (2D; the sheet's thickness is --layers)
  Points from Volume SOP                               jittered grid, spacing --particle-separation
  Group SOP 'density', Keep in Bounding Regions (box)  --group-box x0,y0,x1,y1: points inside -> colour A, else B
  Point VOP / Attribute Wrangle (Cd)                   --palette, --accent (random white sparkles)
  FLIP Object: Particle Separation 0.1, Radius Scale   --particle-separation, --radius-scale 1.2, --grid-scale 2
     1.2, Grid Scale 2, Input Type = Particle Field       (grid res = 1 / (separation * grid scale))
  Sphere colliders moving through the fluid            --colliders 4 --collider-radius 0.09 --stir 0.6
  FLIP Solver, Timestep 1/15, Scale Time 0.2           Fluid2D (stable fluids + vorticity) -> --sim-speed, --preroll
  Redshift: point spheres, DOF, 6-blade bokeh          splat_spheres (Lambert+Blinn highlight, HDR) +
                                                       render_spheres_bokeh (layered DOF, hexagon kernel)

Examples:
  python3 fluid_marble.py --out marble.png
  python3 fluid_marble.py --out marble.mp4 --seconds 6
  python3 fluid_marble.py --out marble.mp4 --palette ember --aperture 25 --group-mode stripes
  python3 fluid_marble.py --check-div            # numeric check: projected velocity is divergence-free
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

PALETTES = {   # (group 'density' colour A, rest colour B, accent sparkles C)
    "crimson": ((0.85, 0.006, 0.035), (0.012, 0.010, 0.028), (1.00, 0.80, 0.86)),
    "ember":   ((1.00, 0.50, 0.22), (0.020, 0.018, 0.016), (1.00, 0.92, 0.80)),   # Houdini viewport orange
    "ink":     ((0.86, 0.88, 0.92), (0.015, 0.035, 0.11), (0.55, 0.80, 1.00)),
    "gold":    ((0.95, 0.66, 0.18), (0.05, 0.035, 0.03), (1.00, 0.97, 0.88)),
}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out")
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=6)
    p.add_argument("--fps", type=float, default=30)
    # points + group
    p.add_argument("--particle-separation", type=float, default=0.0032, help="spacing in domain units (domain = 1)")
    p.add_argument("--layers", type=int, default=2, help="point layers through the sheet thickness")
    p.add_argument("--group-mode", default="box", choices=["box", "stripes", "noise"])
    p.add_argument("--group-box", default="0,0.52,1,1", help="x0,y0,x1,y1 of the 'density' bounding box")
    p.add_argument("--stripes", type=int, default=5, help="stripe count for --group-mode stripes")
    p.add_argument("--accent", type=float, default=0.025, help="fraction of white sparkle particles")
    p.add_argument("--palette", default="crimson", choices=sorted(PALETTES))
    p.add_argument("--input", help="image/video: each particle takes the colour under its start position "
                   "(the picture gets marbled); video = colours of the first frame")
    p.add_argument("--input-mix", type=float, default=1.0, help="0..1 blend of image colour over the palette")
    # FLIP
    p.add_argument("--radius-scale", type=float, default=1.2, help="sphere radius = separation/2 * this")
    p.add_argument("--grid-scale", type=float, default=2.0, help="grid cell = separation * this (lower = finer, slower)")
    p.add_argument("--max-grid", type=int, default=200)
    p.add_argument("--colliders", type=int, default=4, help="moving sphere colliders stirring the fluid")
    p.add_argument("--collider-radius", type=float, default=0.09)
    p.add_argument("--stir", type=float, default=0.6, help="collider speed (domain units / sim second)")
    p.add_argument("--vorticity", type=float, default=2.5, help="vorticity confinement (curl detail)")
    p.add_argument("--turbulence", type=float, default=0.8, help="multi-octave curl-noise force: small eddies everywhere")
    p.add_argument("--turb-octaves", type=int, default=4)
    p.add_argument("--size-var", type=float, default=0.25, help="random spread of sphere radii")
    p.add_argument("--wave-octaves", type=int, default=5, help="harmonics of the sheet's height field")
    p.add_argument("--sim-speed", type=float, default=1.0, help="sim seconds per real second (Scale Time)")
    p.add_argument("--preroll", type=float, default=5.0, help="sim seconds before frame 1 (marbling develops)")
    p.add_argument("--substeps", type=int, default=1)
    # sheet in 3D
    p.add_argument("--span", type=float, default=3.0, help="world size of the sheet")
    p.add_argument("--wave", type=float, default=0.32, help="height of the rolling waves")
    p.add_argument("--wave-freq", type=float, default=0.9)
    p.add_argument("--wave-speed", type=float, default=0.15)
    p.add_argument("--lift", type=float, default=0.03, help="group A floats this much above B (layered fluid)")
    # camera + lens
    p.add_argument("--fov", type=float, default=38)
    p.add_argument("--distance", type=float, default=1.05, help="camera distance to the sheet centre")
    p.add_argument("--yaw", type=float, default=28)
    p.add_argument("--pitch", type=float, default=24)
    p.add_argument("--orbit", type=float, default=8, help="yaw sweep over the clip")
    p.add_argument("--dolly", type=float, default=0.08)
    p.add_argument("--focus", type=float, default=0.5, help="focus depth as percentile 0..1 of visible depths")
    p.add_argument("--aperture", type=float, default=34, help="bokeh size: coc px = aperture*|z-f|/z (at 1080 px wide)")
    p.add_argument("--max-coc", type=float, default=60)
    p.add_argument("--dof-layers", type=int, default=10)
    p.add_argument("--spec", type=float, default=2.2, help="highlight strength (HDR -> bright bokeh)")
    p.add_argument("--glint", type=float, default=4.0, help="accent sparkles are this much brighter (HDR bokeh discs)")
    p.add_argument("--exposure", type=float, default=1.1)
    p.add_argument("--roll", type=float, default=-28, help="camera roll in degrees (diagonal composition)")
    p.add_argument("--ssaa", type=int, default=1)
    p.add_argument("--seed", type=int, default=3)
    p.add_argument("--check-div", action="store_true", help="print mean |div v| before/after projection, exit")
    a = p.parse_args(argv)
    if not a.out and not a.check_div:
        p.error("--out is required")
    return a


def make_points(a, rng):
    sep = a.particle_separation
    n1 = int(round(1.0 / sep))
    g = (np.arange(n1, dtype=np.float32) + 0.5) / n1
    X, Y = np.meshgrid(g, g)
    P = np.stack([X.ravel(), Y.ravel()], 1)
    P = np.concatenate([P] * a.layers, 0)
    layer = np.repeat(np.arange(a.layers), n1 * n1)
    P += rng.uniform(-0.5, 0.5, P.shape).astype(np.float32) * sep               # Jitter Scale
    P = np.clip(P, 1e-4, 1 - 1e-4)
    if a.group_mode == "box":
        x0, y0, x1, y1 = (float(v) for v in a.group_box.split(","))
        grp = (P[:, 0] >= x0) & (P[:, 0] <= x1) & (P[:, 1] >= y0) & (P[:, 1] <= y1)
    elif a.group_mode == "stripes":
        grp = (np.floor((P[:, 1] + 0.15 * np.sin(P[:, 0] * 6.283)) * a.stripes) % 2) == 0
    else:
        nz = vslib.Perlin3(a.seed)(P[:, 0] * 3, P[:, 1] * 3, np.zeros(len(P), np.float32))
        grp = nz > 0
    accent = rng.random(len(P)) < a.accent
    return P.astype(np.float32), grp, accent, layer


def colliders_at(a, t, rng_par):
    out = []
    for k in range(a.colliders):
        w1, w2, p1, p2 = rng_par[k]
        s = a.stir
        cx = 0.5 + 0.36 * np.sin(w1 * s * t + p1)
        cy = 0.5 + 0.36 * np.sin(w2 * s * t + p2)
        vx = 0.36 * w1 * s * np.cos(w1 * s * t + p1)
        vy = 0.36 * w2 * s * np.cos(w2 * s * t + p2)
        out.append((cx, cy, a.collider_radius, vx, vy))
    return out


def main(argv=None):
    a = parse_args(argv)
    rng = np.random.default_rng(a.seed)
    rng_par = np.column_stack([rng.uniform(1.0, 2.2, 8), rng.uniform(0.8, 2.0, 8),
                               rng.uniform(0, 6.283, 8), rng.uniform(0, 6.283, 8)])
    n_grid = int(min(a.max_grid, round(1.0 / (a.particle_separation * a.grid_scale))))
    fluid = vslib.Fluid2D(n_grid, a.vorticity)
    turb_p = vslib.Perlin3(a.seed + 7)

    def turb_force(t):
        """Curl of a multi-octave Perlin stream function (div-free): eddies at every scale, not only behind colliders."""
        if a.turbulence <= 0:
            return None
        X, Y = fluid.X, fluid.Y
        e = 0.5 / n_grid
        z = np.full_like(X, t * 0.3)
        psi = lambda x, y: vslib.fbm(turb_p, x * 4, y * 4, z, a.turb_octaves, 2.1, 0.6)   # noqa: E731
        fx = (psi(X, Y + e) - psi(X, Y - e)) / (2 * e)
        fy = -(psi(X + e, Y) - psi(X - e, Y)) / (2 * e)
        return fx * a.turbulence * 0.02, fy * a.turbulence * 0.02

    if a.check_div:
        for i in range(30):
            fluid.step(1 / 30, colliders_at(a, i / 30, rng_par))
        fluid.u = fluid.u + (0.4 * np.sin(fluid.X * 6.283) * np.sin(fluid.Y * 3.1416)).astype(np.float32)  # divergent kick
        before = fluid.divergence()
        fluid.step(1 / 30)
        print(f"mean |div v|: injected field {before:.3f} -> after projection {fluid.divergence():.3f}")
        return

    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    P2, grp, accent, layer = make_points(a, rng)
    pal = PALETTES[a.palette]
    base = np.where(grp[:, None], np.array(pal[0], np.float32), np.array(pal[1], np.float32))
    if a.input:                                                                 # marble the picture itself
        src = vslib.FrameSource(a.input, 640)
        img_c = src.sample(*vslib.cover_uv(P2[:, 0], 1 - P2[:, 1], 1.0, src.aspect), 0) ** 1.4 * 1.1               # a bit of contrast, sRGB-ish
        base = base * (1 - a.input_mix) + img_c.astype(np.float32) * a.input_mix
    base[accent] = np.array(pal[2], np.float32) * a.glint
    base *= rng.uniform(0.75, 1.2, (len(base), 1)).astype(np.float32)          # per-sphere brightness
    base *= 1 + rng.normal(0, 0.06, base.shape).astype(np.float32)              # slight hue jitter
    base = np.clip(base, 0, None)
    size_k = np.exp(rng.normal(0, a.size_var, len(base))).astype(np.float32)   # per-sphere radius
    print(f"[fluid_marble] {len(P2):,} particles, grid {n_grid}^2", file=sys.stderr)

    t0 = time.time()
    dt = a.sim_speed / a.fps / max(1, a.substeps)
    st = 0.0
    tf = None
    while st < a.preroll:                                                        # Start Frame / pre-roll
        cs = colliders_at(a, st, rng_par)
        if int(st * 30) % 3 == 0:
            tf = turb_force(st)
        fluid.step(1 / 30, cs, force=tf)
        P2 = fluid.advect_particles(P2, 1 / 30, cs)
        st += 1 / 30
    print(f"  preroll {a.preroll:.1f} sim s in {time.time() - t0:.1f}s", file=sys.stderr)

    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    perlin = vslib.Perlin3(a.seed + 1)
    rad_world = a.particle_separation * a.span * 0.5 * a.radius_scale
    jit = rng.normal(0, 1, len(P2)).astype(np.float32)
    ap = a.aperture * W / 1080.0
    for i in range(total):
        t = i / a.fps
        kk = i / max(total - 1, 1)
        x = (P2[:, 0] - 0.5) * a.span
        z = (0.5 - P2[:, 1]) * a.span
        f, ts = a.wave_freq, t * a.wave_speed
        h = vslib.fbm(perlin, x * f, z * f, np.full_like(x, ts), a.wave_octaves, 2.17, 0.5)
        y = (h * a.wave + grp * a.lift + layer * rad_world * 1.4 + jit * rad_world * 0.3
             - 0.25 * a.wave)
        P = np.stack([x, y, z], 1).astype(np.float32)
        cam = vslib.Camera(W * S, H * S, a.fov, a.distance * (1 - a.dolly * kk),
                           a.yaw + (kk - 0.5) * a.orbit, a.pitch)
        xy, depth = cam.project(P)
        if a.roll:                                                              # camera roll around image centre
            r_ = np.radians(a.roll)
            c0 = xy - np.array([W * S / 2, H * S / 2], np.float32)
            xy = np.stack([c0[:, 0] * np.cos(r_) - c0[:, 1] * np.sin(r_),
                           c0[:, 0] * np.sin(r_) + c0[:, 1] * np.cos(r_)], 1) + np.array([W * S / 2, H * S / 2])
        vis = (depth > 0.12) & (xy[:, 0] > -60 * S) & (xy[:, 0] < (W + 60) * S) \
            & (xy[:, 1] > -60 * S) & (xy[:, 1] < (H + 60) * S)
        xy, depth, col = xy[vis], depth[vis], base[vis]
        rpx = rad_world * cam.f * H * S / 2 / depth * size_k[vis]
        focus = float(np.quantile(depth, a.focus))
        img = vslib.render_spheres_bokeh(xy, depth, rpx, col, W, H, S, focus=focus, aperture=ap,
                                         max_coc=a.max_coc * W / 1080.0, layers=a.dof_layers,
                                         spec=a.spec, max_radius=16 * S)
        img = vslib.soft_bloom(img, radii=(max(2, W // 270), max(6, W // 90)), weights=(0.12, 0.08), core=1.0)
        frame = vslib.to_uint8(vslib.tonemap(img, a.exposure))
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        for _ in range(max(1, a.substeps)):                                     # advance the FLIP sim
            cs = colliders_at(a, st, rng_par)
            if i % 3 == 0:
                tf = turb_force(st)
            fluid.step(dt, cs, force=tf)
            P2 = fluid.advect_particles(P2, dt, cs)
            st += dt
        if (i + 1) % 15 == 0:
            print(f"  frame {i + 1}/{total}  {(time.time() - t0) / (i + 1):.2f} s/frame", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[fluid_marble] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
