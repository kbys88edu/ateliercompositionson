#!/usr/bin/env python3
"""Method 14 — Prism sparkle, physically based: footage shot through a hand-held cut crystal ("prisming").

This is an optics simulation, not a stack of image filters. A cut-glass crystal sits right in front of a
lens that is focused on the scene:

  camera aperture (finite disc)  ->  crystal: flat entry face + many tilted, slightly curved exit facets
                                 ->  scene at infinity (the footage, in focus, HDR highlights)

What the physics gives (each one is a term in the renderer, none is painted on):
  shifted ghost images     every facet is a thin prism: Snell's law twice (exact vector refraction) deviates the
                           view by ~ (n-1) x wedge angle, so each facet shows a different part of the scene
  soft borders, sharp      the crystal is far out of focus but the scene is in focus: a pixel collects light
  content                  through every facet its aperture cone touches. coverage_f = facet mask convolved with
                           the aperture disc -> ghosts cross-fade softly and the facet outlines vanish
  rainbow fringes          n depends on wavelength (Sellmeier equation of a real glass: BK7 / F2 / SF11), so
                           R, G, B bands are deviated by different amounts; fringe width grows with deviation
  streaks / feather wisps  facets are curved (flutes) and hand-made glass is wavy: the deviation differs across
                           the aperture (astigmatism), so every scene point smears into a line of length
                           ~ aperture x curvature x (n-1). Small HDR highlights become thin bright filaments
  mirrored ghosts          total internal reflection where the exit angle exceeds the critical angle
  pearly veil              Fresnel reflection at both faces (4-10 % each): the lost light returns as veiling glare
  motion                   hand-held: the crystal turns, drifts and tilts slowly; the camera shakes during the
                           exposure (shutter blur of the scene)

Examples:
  python3 prism_sparkle.py --input clip.mp4 --out prism.mp4
  python3 prism_sparkle.py --input clip.mp4 --out x.png --at 2 --show coverage     # which facet feeds which pixel
  python3 prism_sparkle.py --input clip.mp4 --out x.mp4 --range 0:60               # parallel chunk (no audio)
  python3 prism_sparkle.py --input photo.jpg --out prism.mp4 --glass sf11 --wedge 4,26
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

# Sellmeier coefficients (Schott catalogue): n^2 - 1 = sum B_i L^2 / (L^2 - C_i), L in micrometres
GLASS = {
    "bk7": ((1.03961212, 0.231792344, 1.01046945), (0.00600069867, 0.0200179144, 103.560653)),      # crown, V=64
    "f2": ((1.34533359, 0.209073176, 0.937357162), (0.00997743871, 0.0470450767, 111.886764)),       # flint, V=36
    "sf11": ((1.73759695, 0.313747346, 1.89878101), (0.013188707, 0.0623068142, 155.23629)),          # dense flint, V=26
}
BANDS = (0.610, 0.545, 0.465)             # centre wavelength of the R, G, B bands (micrometres)


def sellmeier(glass, lam):
    B, C = GLASS[glass]
    l2 = lam * lam
    return math.sqrt(1 + sum(b * l2 / (l2 - c) for b, c in zip(B, C)))


def tap(flat, Wp, Hp, x, y):
    """Bilinear lookup of one channel (flattened, padded image) at float pixel coords (1-D arrays)."""
    x = np.clip(x, 0, Wp - 1.001)
    y = np.clip(y, 0, Hp - 1.001)
    x0 = x.astype(np.int32)
    y0 = y.astype(np.int32)
    fx = x - x0
    fy = y - y0
    i = y0 * Wp + x0
    a = flat[i]
    b = flat[i + 1]
    top = a + (b - a) * fx
    c = flat[i + Wp]
    d = flat[i + Wp + 1]
    return top + ((c + (d - c) * fx) - top) * fy


def refract(dx, dy, dz, nx, ny, nz, eta):
    """Vector form of Snell's law. d: unit ray, n: unit normal facing the incoming ray (d.n < 0).
    Returns the refracted ray, cos(incidence), cos(transmission) and the TIR mask."""
    cosi = -(dx * nx + dy * ny + dz * nz)
    k = 1 - eta * eta * (1 - cosi * cosi)
    tir = k < 0
    cost = np.sqrt(np.maximum(k, 0))
    f = eta * cosi - cost
    return eta * dx + f * nx, eta * dy + f * ny, eta * dz + f * nz, cosi, cost, tir


def fresnel(n1, n2, cosi, cost):
    """Unpolarised Fresnel reflectance."""
    rs = (n1 * cosi - n2 * cost) / (n1 * cosi + n2 * cost + 1e-9)
    rp = (n1 * cost - n2 * cosi) / (n1 * cost + n2 * cosi + 1e-9)
    return 0.5 * (rs * rs + rp * rp)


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
    ap.add_argument("--show", default="final", choices=["final", "coverage", "source"])
    ap.add_argument("--seed", type=int, default=5)
    # camera
    ap.add_argument("--fov", type=float, default=40, help="vertical field of view of the lens (deg)")
    ap.add_argument("--aperture", type=float, default=0.13,
                    help="aperture radius / crystal distance, as a fraction of frame width (= blur of the crystal)")
    ap.add_argument("--hdr", type=float, default=10, help="highlight headroom restored to the footage (x)")
    ap.add_argument("--shake", type=float, default=0.012, help="hand-held camera shake (x width)")
    ap.add_argument("--shutter", type=float, default=2.0, help="exposure time in frames (shake blur of the scene)")
    # crystal
    ap.add_argument("--glass", default="sf11", choices=list(GLASS), help="bk7 crown, f2 lead-crystal-like flint, sf11")
    ap.add_argument("--facet", type=float, default=0.27, help="facet size (x width)")
    ap.add_argument("--wedge", default="5,24", help="facet wedge angle range in degrees (min,max)")
    ap.add_argument("--streak", type=float, default=0.05, help="typical astigmatic smear of a curved facet (x width)")
    ap.add_argument("--flat", type=float, default=0.25, help="fraction of facets that are flat (sharp ghosts)")
    ap.add_argument("--flute", default="swirl", choices=["swirl", "random"],
                    help="swirl: flutes radiate from a drifting centre, so smears follow arcs around it")
    ap.add_argument("--wavy", type=float, default=1.2, help="hand-made glass waviness: surface slope amplitude (deg)")
    ap.add_argument("--wavy-scale", type=float, default=0.3, help="wavelength of the waviness (x width)")
    ap.add_argument("--tilt", type=float, default=2.5, help="hand tilt wobble of the whole crystal (deg)")
    ap.add_argument("--spin", type=float, default=0.05, help="crystal rotation (rad/s)")
    ap.add_argument("--drift", type=float, default=0.03, help="crystal drift (x width / s)")
    ap.add_argument("--flow-speed", type=float, default=0.25, help="how fast waviness and tilt evolve")
    ap.add_argument("--taps", type=int, default=17, help="aperture samples along the smear")
    # sensor
    ap.add_argument("--glare", type=float, default=0.7, help="veiling glare from Fresnel reflections (1 = physical)")
    ap.add_argument("--bloom", type=float, default=0.35)
    ap.add_argument("--exposure", type=float, default=1.1)
    ap.add_argument("--grain", type=float, default=0.012)
    args = ap.parse_args()

    W, H = map(int, args.size.lower().split("x"))
    still = Path(args.out).suffix.lower() in (".png", ".jpg", ".jpeg")
    n_frames = 1 if still else int(round(args.seconds * args.fps))
    src = vslib.FrameSource(args.input, width=W, fps=args.fps) if args.input else None
    rng = np.random.default_rng(args.seed)

    n_rgb = [sellmeier(args.glass, l) for l in BANDS]
    n_d = sellmeier(args.glass, 0.5876)
    fpx = (H / 2) / math.tan(math.radians(args.fov) / 2)
    rho = args.aperture * W                                    # aperture footprint on the crystal, in pixels
    S = args.facet * W
    a_lo, a_hi = [float(v) for v in args.wedge.split(",")]
    print(f"glass {args.glass}: n_R={n_rgb[0]:.4f} n_G={n_rgb[1]:.4f} n_B={n_rgb[2]:.4f}  "
          f"deviation of a {a_hi:.0f} deg wedge ~ {(n_d - 1) * math.radians(a_hi) * fpx:.0f} px, "
          f"R-B fringe ~ {(n_rgb[2] - n_rgb[0]) * math.radians(a_hi) * fpx:.0f} px", flush=True)

    # per-facet random parameters (hashed by cell)
    TBL = 4096
    f_jit = rng.uniform(0.15, 0.85, (TBL, 2)).astype(np.float32)
    f_alpha = np.radians(a_lo + (a_hi - a_lo) * rng.random(TBL) ** 0.8)
    f_phi = rng.uniform(0, 2 * np.pi, TBL)
    f_len = np.exp(rng.normal(0, 0.6, TBL)) * args.streak * W * np.where(rng.random(TBL) < 0.5, 1, -1)
    f_len[rng.random(TBL) < args.flat] = 0.0
    f_psi = rng.normal(0, 0.5, TBL)                               # deviation of the flute from the swirl direction
    f_rand = rng.uniform(0, 2 * np.pi, TBL)
    wav_dir = rng.uniform(0, 2 * np.pi, 6)
    wav_k = 2 * np.pi / (args.wavy_scale * W * rng.uniform(0.5, 1.8, 6))
    wav_ph = rng.uniform(0, 2 * np.pi, 6)
    wav_w = rng.uniform(0.5, 1.5, 6)
    wav_a = math.tan(math.radians(args.wavy)) / np.sqrt(6) * rng.uniform(0.6, 1.4, 6)
    sh_ph = rng.uniform(0, 2 * np.pi, (2, 4))

    def shake_at(t):
        o = np.zeros(2)
        for a in range(2):
            for h in range(4):
                o[a] += math.sin(t * (0.6, 1.7, 3.9, 8.3)[h] * 2.2 + sh_ph[a, h]) / (1 + h) ** 1.2
        return o * args.shake * W

    Y, X = np.mgrid[0:H, 0:W].astype(np.float32)
    Xf, Yf = X.ravel(), Y.ravel()
    cx0, cy0 = W / 2, H / 2
    # pixel ray directions (pinhole at the aperture centre)
    ddx = (Xf - cx0) / fpx
    ddy = (Yf - cy0) / fpx
    inv = 1 / np.sqrt(ddx * ddx + ddy * ddy + 1)
    ddx, ddy, ddz = ddx * inv, ddy * inv, inv
    Q = 4                                                          # coverage maps at quarter resolution
    pad_q = int(math.ceil(rho / Q)) + 2
    Hq, Wq = H // Q + 1, W // Q + 1
    yq, xq = np.mgrid[-pad_q:Hq + pad_q, -pad_q:Wq + pad_q].astype(np.float32)
    xq, yq = xq * Q + Q / 2, yq * Q + Q / 2
    rq = rho / Q
    ky, kx = np.mgrid[-int(rq) - 1:int(rq) + 2, -int(rq) - 1:int(rq) + 2].astype(np.float32)
    disc = np.clip(rq - np.hypot(kx, ky) + 0.5, 0, 1)
    disc /= disc.sum()
    sig = np.linspace(-1, 1, args.taps)
    tw = np.sqrt(np.clip(1 - sig * sig, 0, 1)) + 0.15              # chord length of the aperture disc
    tw /= tw.sum()
    band_j = (rng.permutation(args.taps) / max(args.taps - 1, 1) - 0.5) * 0.7   # wavelength jitter inside a band
    ign = np.mod(52.9829189 * np.mod(0.06711056 * Xf + 0.00583715 * Yf, 1.0), 1.0).astype(np.float32)
    PADX, PADY = W, H                                              # scene outside the frame: mirrored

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
        # ---- scene radiance: linear light with highlight headroom restored
        lin = np.clip(fr, 0, 1).astype(np.float32) ** 2.2
        lum = vslib.luminance(lin)
        hl = np.clip((lum - 0.45) / 0.55, 0, 1)
        scene = lin * (1 + args.hdr * hl ** 3)[..., None]
        # camera shake during the exposure: the scene smears along the shake velocity
        sk = shake_at(t)
        vel = (shake_at(t + 0.5 / args.fps) - shake_at(t - 0.5 / args.fps)) * args.shutter
        if abs(vel[0]) + abs(vel[1]) >= 1.5:
            acc = np.zeros_like(scene)
            for j in range(7):
                u = j / 6 - 0.5
                acc += np.roll(scene, (int(round(vel[1] * u)), int(round(vel[0] * u))), (0, 1))
            scene = acc / 7
        if args.show == "source":
            out = vslib.tonemap(scene, args.exposure) ** (1 / 2.2)
        else:
            padded = np.pad(scene, ((PADY, PADY), (PADX, PADX), (0, 0)), mode="symmetric")
            Hp, Wp = padded.shape[:2]
            chans = [np.ascontiguousarray(padded[..., c]).ravel() for c in range(3)]

            # ---- crystal pose (hand-held)
            tf = t * args.flow_speed
            th = 0.3 + args.spin * t
            cth, sth = math.cos(th), math.sin(th)
            drx, dry = args.drift * W * t * 0.8, args.drift * W * t * 0.6
            tilt = math.tan(math.radians(args.tilt))
            tlx = tilt * (math.sin(tf * 1.3 + 0.5) + 0.5 * math.sin(tf * 2.9 + 2.0)) / 1.5
            tly = tilt * (math.cos(tf * 1.1 + 1.0) + 0.5 * math.sin(tf * 3.3 + 4.0)) / 1.5
            swx = W * (0.5 + 0.22 * math.sin(tf * 0.9 + 1.0))       # centre of the fluted cut
            swy = H * (0.5 + 0.2 * math.cos(tf * 0.7 + 2.0))

            # ---- facet labels on the crystal (quarter res, padded by the aperture radius)
            qx = cth * (xq - cx0 - drx) + sth * (yq - cy0 - dry)
            qy = -sth * (xq - cx0 - drx) + cth * (yq - cy0 - dry)
            gx0, gy0 = np.floor(qx / S).astype(np.int64), np.floor(qy / S).astype(np.int64)
            best = np.full(qx.shape, np.inf, np.float32)
            lab = np.zeros(qx.shape, np.int64)
            seedx = np.zeros(qx.shape, np.float32)
            seedy = np.zeros(qx.shape, np.float32)
            for dj in (-1, 0, 1):
                for di in (-1, 0, 1):
                    gx, gy = gx0 + di, gy0 + dj
                    hid = np.abs((gx * 73856093) ^ (gy * 19349663) ^ (args.seed * 83492791)) % TBL
                    px, py = (gx + f_jit[hid, 0]) * S, (gy + f_jit[hid, 1]) * S
                    d = (qx - px) ** 2 + (qy - py) ** 2
                    m = d < best
                    best = np.where(m, d, best)
                    lab = np.where(m, hid, lab)
                    seedx = np.where(m, px, seedx)
                    seedy = np.where(m, py, seedy)

            # ---- waviness of the glass: slope w(u) and its Jacobian (analytic sum of plane waves)
            wxs = np.zeros(W * H, np.float32)
            wys = np.zeros(W * H, np.float32)
            j11 = np.zeros(W * H, np.float32)
            j12 = np.zeros(W * H, np.float32)
            j22 = np.zeros(W * H, np.float32)
            for m_ in range(6):
                kxm, kym = wav_k[m_] * math.cos(wav_dir[m_]), wav_k[m_] * math.sin(wav_dir[m_])
                phs = kxm * Xf + kym * Yf + wav_ph[m_] + tf * wav_w[m_] * 2.0
                c_, s_ = np.cos(phs), np.sin(phs)
                ux, uy = math.cos(wav_dir[m_]), math.sin(wav_dir[m_])
                wxs += wav_a[m_] * ux * c_
                wys += wav_a[m_] * uy * c_
                j11 -= wav_a[m_] * ux * kxm * s_
                j12 -= wav_a[m_] * ux * kym * s_
                j22 -= wav_a[m_] * uy * kym * s_

            out_acc = np.zeros((W * H, 3), np.float32)
            lost = np.zeros(W * H, np.float32)                       # light removed by Fresnel reflection
            cov_vis = np.zeros((W * H, 3), np.float32)
            for hid in np.unique(lab):
                cq = vslib.fft_convolve((lab == hid).astype(np.float32)[..., None], disc)[..., 0]
                cq = cq[pad_q:pad_q + Hq, pad_q:pad_q + Wq]
                if cq.max() < 0.01:
                    continue
                ys_, xs_ = np.nonzero(cq > 0.004)
                y0b, y1b = max(0, ys_.min() * Q - Q), min(H, (ys_.max() + 2) * Q)
                x0b, x1b = max(0, xs_.min() * Q - Q), min(W, (xs_.max() + 2) * Q)
                if y1b <= y0b or x1b <= x0b:
                    continue
                bx, by = X[y0b:y1b, x0b:x1b].ravel(), Y[y0b:y1b, x0b:x1b].ravel()
                cov = tap(cq.ravel(), Wq, Hq, (bx - Q / 2) / Q, (by - Q / 2) / Q)
                sel = cov > 0.004
                if not sel.any():
                    continue
                idx = (by[sel].astype(np.int64) * W + bx[sel].astype(np.int64))
                cov = cov[sel]
                px_, py_ = Xf[idx], Yf[idx]
                # facet seed in screen coordinates
                m0 = lab == hid
                sqx, sqy = float(seedx[m0][0]), float(seedy[m0][0])
                scx = cx0 + drx + cth * sqx - sth * sqy
                scy = cy0 + dry + sth * sqx + cth * sqy
                # smear axis e(u): flutes radiate from the swirl centre -> the slope varies around it
                if args.flute == "swirl":
                    ex, ey = -(py_ - swy), (px_ - swx)
                    nrm = np.sqrt(ex * ex + ey * ey) + 1e-3
                    ex, ey = ex / nrm, ey / nrm
                    cps, sps = math.cos(f_psi[hid]), math.sin(f_psi[hid])
                    ex, ey = cps * ex - sps * ey, sps * ex + cps * ey
                else:
                    ex = np.full(px_.shape, math.cos(f_rand[hid]), np.float32)
                    ey = np.full(px_.shape, math.sin(f_rand[hid]), np.float32)
                # exit-face slope: wedge (rotating with the crystal) + flute curvature + waviness + hand tilt
                phi = f_phi[hid] + th
                ta = math.tan(f_alpha[hid])
                kap = f_len[hid] / (rho * (n_d - 1) * fpx)            # slope change per pixel across the facet
                along = (px_ - scx) * ex + (py_ - scy) * ey
                gxs = ta * math.cos(phi) + kap * along * ex + wxs[idx] + tlx
                gys = ta * math.sin(phi) + kap * along * ey + wys[idx] + tly
                n2i = 1 / np.sqrt(gxs * gxs + gys * gys + 1)
                n2x, n2y, n2z = gxs * n2i, gys * n2i, -n2i
                n1i = 1 / math.sqrt(tlx * tlx + tly * tly + 1)
                n1x, n1y, n1z = tlx * n1i, tly * n1i, -n1i
                dx_, dy_, dz_ = ddx[idx], ddy[idx], ddz[idx]
                pos = []
                trans = None
                for ci, n in enumerate(n_rgb):
                    ax, ay, az, c1i, c1t, _ = refract(dx_, dy_, dz_, n1x, n1y, n1z, 1 / n)
                    bx2, by2, bz2, c2i, c2t, tir = refract(ax, ay, az, n2x, n2y, n2z, n)
                    if tir.any():                                        # total internal reflection: mirrored ghost
                        dn = ax * n2x + ay * n2y + az * n2z
                        rx, ry, rz = ax - 2 * dn * n2x, ay - 2 * dn * n2y, az - 2 * dn * n2z
                        bx2 = np.where(tir, rx, bx2)
                        by2 = np.where(tir, ry, by2)
                        bz2 = np.where(tir, np.abs(rz) + 0.2, bz2)
                    bz2 = np.maximum(bz2, 0.15)
                    pos.append((PADX + cx0 + fpx * bx2 / bz2 + sk[0], PADY + cy0 + fpx * by2 / bz2 + sk[1]))
                    if ci == 1:
                        r1 = fresnel(1.0, n, c1i, c1t)
                        r2 = np.where(tir, 0.0, fresnel(n, 1.0, c2i, c2t))
                        trans = (1 - r1) * (1 - r2)
                # astigmatic smear: the deviation changes across the aperture by (n-1) f rho (kappa e e^T + Dw) e
                jx = j11[idx] * ex + j12[idx] * ey
                jy = j12[idx] * ex + j22[idx] * ey
                vx = f_len[hid] * ex / (n_d - 1) + fpx * rho * jx
                vy = f_len[hid] * ey / (n_d - 1) + fpx * rho * jy
                dbx, dby = pos[2][0] - pos[0][0], pos[2][1] - pos[0][1]   # dispersion vector (R -> B)
                col = np.zeros((len(idx), 3), np.float32)
                dith = (ign[idx] - 0.5) * (2.0 / args.taps)            # per-pixel offset: bands -> fine grain
                for k in range(args.taps):
                    for ci in range(3):
                        s_ = (sig[k] + dith) * (n_rgb[ci] - 1)
                        col[:, ci] += tw[k] * tap(chans[ci], Wp, Hp,
                                                  pos[ci][0] + s_ * vx + band_j[k] * dbx * 0.5,
                                                  pos[ci][1] + s_ * vy + band_j[k] * dby * 0.5)
                wgt = (cov * trans)[:, None]
                out_acc[idx] += col * wgt                              # idx is unique within a facet
                lost[idx] += cov * (1 - trans)
                if args.show == "coverage":
                    hue = np.array([0.5 + 0.5 * math.cos(hid * 1.7), 0.5 + 0.5 * math.cos(hid * 2.9 + 2),
                                    0.5 + 0.5 * math.cos(hid * 4.1 + 4)], np.float32)
                    cov_vis[idx] += cov[:, None] * hue

            if args.show == "coverage":
                out = cov_vis.reshape(H, W, 3)
            else:
                img = out_acc.reshape(H, W, 3)
                # veiling glare: reflected light bounces inside crystal and lens and returns as a soft veil
                if args.glare > 0:
                    small = vslib.downsample(scene[:H // 8 * 8, :W // 8 * 8], 8)
                    veil = vslib.box_blur(vslib.box_blur(small, max(2, small.shape[1] // 6)), max(2, small.shape[1] // 8))
                    veil = np.stack([np.asarray(Image.fromarray(veil[..., c]).resize((W, H), Image.BICUBIC))
                                     for c in range(3)], -1)
                    img = img + veil * lost.reshape(H, W, 1) * args.glare
                if args.bloom > 0:                                        # lens halation of the highlights
                    hi = np.clip(img - 1.0, 0, None)
                    img = img + vslib.soft_bloom(hi, radii=(2, 8, 24), weights=(0.5, 0.35, 0.25), core=0.0) * args.bloom
                # natural vignetting (cos^4) and sensor response
                img = img * (ddz.reshape(H, W, 1) ** 4)
                out = vslib.tonemap(img, args.exposure) ** (1 / 2.2)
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
