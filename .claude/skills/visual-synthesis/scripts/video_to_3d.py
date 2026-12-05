#!/usr/bin/env python3
"""Method 13 — Video / photo to 3D point cloud with a solved camera, fly-through and cyber HUD.

Port of the "CG-free hacking-style video" workflow (photo -> Depth Anything -> solve the camera ->
Blender point cloud on a grid floor -> layered HUD "noise" -> sound effects placed on the picture's events),
done end to end in numpy + onnxruntime + ffmpeg, per video frame.

Tutorial step                                   code here
  1 元の映像 (source)                            --input photo.jpg | clip.mp4 (video stays live: frame i -> cloud i)
  2 写真を奥行きデータにする (Depth Anything)      vslib.DepthAnything (ONNX, CPU ~0.5 s/frame), temporal smoothing
                                                  --depth model|luma|depth.png|depth.mp4, cached in --depth-cache
  3 正しい位置関係を解析する (FOV 78.8°, 28.2°)    back-projection with --src-fov, RANSAC floor plane -> pitch/height
                                                  of the source camera are solved and printed (and shown in the HUD)
  4 解析データを Blender の 3D に                  world point cloud (y up, floor y = 0), grid floor, source-camera
                                                  frustum, look-at camera flying a keyframed path (--path reveal)
  5 賑やかしを重ねて質感を作る                     blue cyber grade, floor dust, scan rings, lock-on box, HUD text,
                                                  glitch / RGB split, rewind, DOF, bloom, grain
  6 音は絵の出来事に合わせる                       timeline of events (突入 rush, 走査 scan, ロック lock, 移動音 move,
                                                  巻き戻し rewind) -> synthesised SFX placed on those frames
                                                  (--sfx), mixed over the clip's own sound (--src-audio)

Examples:
  python3 video_to_3d.py --input clip.mp4 --out cloud.mp4                    # 3D reveal of your clip
  python3 video_to_3d.py --input clip.mp4 --out still.png --at 0.45          # one frame of the path
  python3 video_to_3d.py --input photo.jpg --out cloud.mp4 --seconds 8       # a photo becomes a 3D shot
  python3 video_to_3d.py --input clip.mp4 --show depth --out depth.mp4       # check the depth stage
  python3 video_to_3d.py --input clip.mp4 --path orbit --hud 0 --palette source --out clean.mp4
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vslib  # noqa: E402

ORANGE = (255, 138, 31)
FONT_PATHS = ["/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]


# ------------------------------------------------------------------------------------------- helpers
def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def norm(v):
    return v / (np.linalg.norm(v) + 1e-9)


def rot_y(v, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([c * v[0] + s * v[2], v[1], -s * v[0] + c * v[2]])


class LookCam:
    """Free camera (~ Camera COMP with a Look At / Blender camera + Track To). World is y-up."""

    def __init__(self, W, H, pos, target, fov_deg, roll_deg=0.0):
        self.W, self.H = W, H
        self.pos = np.asarray(pos, np.float64)
        f = norm(np.asarray(target, np.float64) - self.pos)
        r = norm(np.cross(f, [0, 1, 0]))
        u = np.cross(r, f)
        a = math.radians(roll_deg)
        r, u = r * math.cos(a) + u * math.sin(a), u * math.cos(a) - r * math.sin(a)
        self.f, self.r, self.u = f, r, u
        self.fpx = (H / 2) / math.tan(math.radians(fov_deg) / 2)

    def project(self, P):
        d = P - self.pos
        x, y, z = d @ self.r, d @ self.u, d @ self.f
        z = np.where(z > 1e-4, z, 1e-4)
        return np.stack([self.W / 2 + x / z * self.fpx, self.H / 2 - y / z * self.fpx], 1), z


def catmull(p0, p1, p2, p3, t):
    t2, t3 = t * t, t * t * t
    return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)


def spline(keys, t):
    """keys: list of (time, value ndarray). Catmull-Rom through the values, eased inside each span."""
    ts = [k[0] for k in keys]
    vs = [np.asarray(k[1], np.float64) for k in keys]
    if t <= ts[0]:
        return vs[0]
    if t >= ts[-1]:
        return vs[-1]
    i = int(np.searchsorted(ts, t, side="right") - 1)
    u = (t - ts[i]) / max(ts[i + 1] - ts[i], 1e-9)
    u = u * u * (3 - 2 * u) * 0.6 + u * 0.4                      # soft ease, never fully stops
    p0, p1, p2 = vs[max(i - 1, 0)], vs[i], vs[i + 1]
    p3 = vs[min(i + 2, len(vs) - 1)]
    return catmull(p0, p1, p2, p3, u)


def add_points(acc, xy, z, col, zbuf, W, H, tol=1.02):
    """Additive 1-px points with a depth test against the opaque cloud (~ Render TOP with depth test, add blend)."""
    ix = np.floor(xy[:, 0]).astype(np.int64)
    iy = np.floor(xy[:, 1]).astype(np.int64)
    ok = (ix >= 0) & (ix < W) & (iy >= 0) & (iy < H) & (z > 1e-3)
    ix, iy, z, col = ix[ok], iy[ok], z[ok], col[ok]
    lin = iy * W + ix
    vis = z <= zbuf.reshape(-1)[lin] * tol
    lin, col = lin[vis], col[vis]
    for c in range(3):
        acc[..., c].reshape(-1)[:] += np.bincount(lin, weights=col[:, c], minlength=W * H)[: W * H]


def line_points(a, b, n):
    t = np.linspace(0, 1, max(2, int(n)))[:, None]
    return a[None] * (1 - t) + b[None] * t


def minpool(z, s):
    if s == 1:
        return z
    H, W = z.shape
    return z[: H // s * s, : W // s * s].reshape(H // s, s, W // s, s).min(axis=(1, 3))


def load_font(size):
    for p in FONT_PATHS:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


# ------------------------------------------------------------------------------------------- depth stage
def compute_depth(src, args):
    """Disparity (0..1, 1 = near) for every source frame, temporally smoothed; cached as float16 npz."""
    cache = Path(args.depth_cache) if args.depth_cache else None
    if cache and cache.exists():
        d = np.load(cache)["d"].astype(np.float32)
        if d.shape[0] == src.n and d.shape[1:] == (src.h, src.w):
            print(f"depth: cache {cache}", flush=True)
            return d
    mode = args.depth
    out = np.zeros((src.n, src.h, src.w), np.float32)
    t0 = time.time()
    if mode == "model":
        est = vslib.DepthAnything(args.depth_model, long_side=args.depth_long)
        lo = hi = None
        prev = None
        for i in range(src.n):
            raw = est(src.frame(i))
            l, h = np.percentile(raw, [1.0, 99.5])
            a = args.depth_smooth
            lo = l if lo is None else lo * a + l * (1 - a)           # smooth the normalisation (no exposure pumping)
            hi = h if hi is None else hi * a + h * (1 - a)
            d = np.clip((raw - lo) / max(hi - lo, 1e-6), 0, 1)
            if prev is not None:                                       # temporal smoothing, weaker where it changed
                w = a * np.exp(-np.abs(d - prev) * 12.0)
                d = prev * w + d * (1 - w)
            out[i] = prev = d
            if i % 20 == 0:
                print(f"depth {i + 1}/{src.n}  {time.time() - t0:.0f}s", flush=True)
    elif mode == "luma":
        for i in range(src.n):
            f = src.frame(i)
            y = vslib.box_blur(vslib.luminance(f)[..., None], max(2, src.w // 80))[..., 0]
            ramp = np.linspace(0.0, 1.0, src.h, dtype=np.float32)[:, None]   # lower in frame = nearer
            out[i] = vslib.normalize_disparity(0.6 * ramp + 0.4 * y)
    else:                                                               # a depth image / video (white = near)
        dsrc = vslib.FrameSource(mode, width=src.w, fps=args.fps)
        for i in range(src.n):
            dd = vslib.luminance(dsrc.frame(i))
            if dd.shape != (src.h, src.w):
                dd = np.asarray(Image.fromarray(dd).resize((src.w, src.h), Image.BILINEAR))
            out[i] = 1 - dd if args.invert_depth else dd
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, d=out.astype(np.float16))
    return out


def backproject(d, args, f_src, jit):
    """Disparity -> camera-space points (x right, y up, z forward) per pixel (~ TOP to POP + Point Transform)."""
    h, w = d.shape
    Z = 1.0 / (d * (1 / args.near - 1 / args.far) + 1 / args.far)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xs + jit[..., 0]
    v = ys + jit[..., 1]
    X = (u - w / 2) / f_src * Z
    Y = -(v - h / 2) / f_src * Z
    return np.stack([X, Y, Z], -1), Z


def solve_floor(Pc, d, args, rng):
    """RANSAC plane through the far / background points -> world frame with the floor at y = 0.
    Returns (origin p0, basis rows ex, ey, ez, camera height, pitch in deg)."""
    P = Pc.reshape(-1, 3)
    dd = d.reshape(-1)
    cand = np.flatnonzero(dd <= np.percentile(dd, args.plane_pct))
    if args.plane == "none" or len(cand) < 50:
        n = np.array([0.0, 1.0, 0.0])
        q = np.array([0.0, np.percentile(P[:, 1], 3), 0.0])
    else:
        S = P[rng.choice(cand, min(6000, len(cand)), replace=False)]
        tol = 0.015 * float(np.median(S[:, 2]))
        best, best_n, best_q = -1, None, None
        for _ in range(400):
            a, b, c = S[rng.choice(len(S), 3, replace=False)]
            n = np.cross(b - a, c - a)
            if np.linalg.norm(n) < 1e-9:
                continue
            n = n / np.linalg.norm(n)
            inl = np.abs((S - a) @ n) < tol
            k = int(inl.sum())
            if k > best:
                best, best_n, best_q = k, n, a
        inl = np.abs((S - best_q) @ best_n) < tol
        q = S[inl].mean(0)
        _, _, vt = np.linalg.svd(S[inl] - q, full_matrices=False)
        n = vt[2]
    if n @ (np.zeros(3) - q) < 0:                                      # camera on the + side
        n = -n
    ey = n
    ez = norm(np.array([0, 0, 1.0]) - n[2] * n)
    ex = np.cross(ey, ez)
    hgt = float(n @ (np.zeros(3) - q))
    p0 = np.zeros(3) - hgt * n
    pitch = math.degrees(math.asin(np.clip(-n[2], -1, 1)))
    return p0, np.stack([ex, ey, ez]), hgt, pitch


# ------------------------------------------------------------------------------------------- events + audio
def parse_events(spec, T):
    ev = []
    for tok in spec.split(","):
        tok = tok.strip()
        if "@" in tok:
            k, v = tok.split("@")
            ev.append((k.strip(), float(v)))
    return ev


def default_events(T, keys_t):
    t_rush, t_dive = keys_t
    return [("scan", 0.20 * T), ("move", t_rush - 0.35), ("rush", t_rush), ("scan", t_rush + 0.25),
            ("lock", t_dive), ("move", t_dive + 0.7), ("scan", 0.76 * T), ("lock", 0.9 * T)]


def env_after(t, t0, attack=0.04, decay=0.6):
    a = t - t0
    if a < 0:
        return 0.0
    return min(1.0, a / attack) * math.exp(-max(0.0, a - attack) / decay)


def synth_sfx(events, rewind, T, sr=44100, seed=3):
    """音は絵の出来事に合わせる: one short synthesised sound per picture event (Python timeline -> WAV)."""
    rng = np.random.default_rng(seed)
    n = int((T + 2) * sr)
    out = np.zeros(n, np.float32)

    def put(t0, x):
        i = int(t0 * sr)
        if i < 0 or i >= n:
            return
        m = min(len(x), n - i)
        out[i: i + m] += x[:m]

    def lowpass(x, cut):                                               # one-pole, cut may be an array
        y = np.zeros_like(x)
        a = np.clip(2 * np.pi * np.asarray(cut) / sr, 0, 1) * np.ones_like(x)
        acc = 0.0
        for i in range(len(x)):
            acc += a[i] * (x[i] - acc)
            y[i] = acc
        return y

    for kind, t0 in events:
        if kind == "rush":          # 突入: noise sweep down + sub thump
            L = int(0.9 * sr)
            tt = np.arange(L) / sr
            nz = rng.standard_normal(L).astype(np.float32)
            sweep = lowpass(nz, 9000 * np.exp(-tt * 4) + 200) * np.exp(-tt * 3.5) * 0.5
            thump = np.sin(2 * np.pi * (55 * tt + 40 * (1 - np.exp(-tt * 18)) / 18)) * np.exp(-tt * 6) * 0.9
            put(t0 - 0.05, (sweep + thump).astype(np.float32))
        elif kind == "scan":        # 走査: rising sine sweep with tremolo
            L = int(0.8 * sr)
            tt = np.arange(L) / sr
            f = 600 + 2200 * tt / 0.8
            ph = 2 * np.pi * np.cumsum(f) / sr
            x = np.sin(ph) * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 28 * tt))) * smoothstep(0, 0.05, tt) * \
                (1 - smoothstep(0.6, 0.8, tt)) * 0.18
            put(t0, x.astype(np.float32))
        elif kind == "lock":        # ロック: two square beeps + click
            for k, (f, dt) in enumerate(((1250, 0.0), (1680, 0.11))):
                L = int(0.07 * sr)
                tt = np.arange(L) / sr
                x = np.sign(np.sin(2 * np.pi * f * tt)) * np.exp(-tt * 25) * 0.16
                put(t0 + dt, x.astype(np.float32))
            put(t0 + 0.24, (rng.standard_normal(300) * np.exp(-np.arange(300) / 60) * 0.5).astype(np.float32))
        elif kind == "move":        # 移動音: band-passed whoosh, swelling
            L = int(0.9 * sr)
            tt = np.arange(L) / sr
            nz = rng.standard_normal(L).astype(np.float32)
            bp = lowpass(nz, 1800 + 1200 * np.sin(np.pi * tt / 0.9)) - lowpass(nz, 250)
            put(t0, (bp * np.sin(np.pi * tt / 0.9) ** 2 * 0.6).astype(np.float32))
    if rewind:                      # 巻き戻し: tape warble, pitch falling
        t0, dur = rewind
        L = int(dur * sr)
        tt = np.arange(L) / sr
        f = 900 * np.exp(-tt * 2.2) + 120 + 80 * np.sin(2 * np.pi * 13 * tt)
        x = np.sin(2 * np.pi * np.cumsum(f) / sr) * 0.12 + lowpass(rng.standard_normal(L).astype(np.float32), 3000) * 0.25
        put(t0, (x * smoothstep(0, 0.03, tt) * (1 - smoothstep(dur - 0.05, dur, tt))).astype(np.float32))
    return out


def mix_audio(path_wav, sfx, sr, src_path, src_gain, sfx_gain, T):
    n = int(T * sr)
    mix = np.zeros(n, np.float32)
    if src_path and src_gain > 0:
        try:
            a = vslib.read_audio(src_path, sr)[:n]
            mix[: len(a)] += a * src_gain
        except Exception:
            pass
    mix += sfx[:n] * sfx_gain
    peak = np.abs(mix).max()
    if peak > 0.98:
        mix *= 0.98 / peak
    with wave.open(str(path_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())


# ------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="photo or video")
    ap.add_argument("--out", default="video_to_3d.mp4")
    ap.add_argument("--size", default="1080x1350")
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--seconds", type=float, default=0, help="0 = length of the clip (8 s for a photo)")
    ap.add_argument("--at", type=float, default=0.45, help="still: position on the path 0..1")
    ap.add_argument("--ssaa", type=int, default=2)
    ap.add_argument("--crf", type=int, default=20)
    ap.add_argument("--show", default="final", choices=["final", "depth", "points"])
    # depth + camera solve
    ap.add_argument("--grid", type=int, default=720, help="points across (one per pixel of a grid-wide frame)")
    ap.add_argument("--depth", default="model", help="model | luma | depth image/video (white = near)")
    ap.add_argument("--invert-depth", action="store_true")
    ap.add_argument("--depth-model", default=None, help="ONNX path (default: cache, downloaded on first use)")
    ap.add_argument("--depth-long", type=int, default=518, help="model input long side (multiple of 14)")
    ap.add_argument("--depth-smooth", type=float, default=0.55, help="temporal smoothing 0..0.9")
    ap.add_argument("--depth-cache", default=None, help=".npz to reuse depth between renders")
    ap.add_argument("--near", type=float, default=0.35)
    ap.add_argument("--far", type=float, default=2.6)
    ap.add_argument("--src-fov", type=float, default=62.0, help="vertical FOV of the source camera (phone ~60-70)")
    ap.add_argument("--edge-cut", type=float, default=0.05, help="drop 'flying pixels' at depth jumps (rel.)")
    ap.add_argument("--edge-keep", type=float, default=0.12, help="fraction of them kept as streaks")
    ap.add_argument("--plane", default="auto", choices=["auto", "none"])
    ap.add_argument("--plane-pct", type=float, default=45, help="farthest N%% of pixels are floor candidates")
    ap.add_argument("--point-size", type=float, default=0.6, help="<1 leaves gaps = reads as points, 1.2 = solid")
    ap.add_argument("--shiver", type=float, default=0.004, help="micro noise on every point (world units x height)")
    # camera path
    ap.add_argument("--path", default="reveal", choices=["reveal", "orbit", "source"])
    ap.add_argument("--fov", type=float, default=48)
    ap.add_argument("--pull", type=float, default=2.3, help="reveal: how far the camera backs out")
    ap.add_argument("--yaw", type=float, default=38)
    ap.add_argument("--rise", type=float, default=0.9)
    ap.add_argument("--dive", type=float, default=0.75, help="突入: closest approach (x source-camera distance)")
    ap.add_argument("--shake", type=float, default=0.6)
    # look
    ap.add_argument("--palette", default="cyber", choices=["cyber", "amber", "mono", "source"])
    ap.add_argument("--tint", type=float, default=0.72)
    ap.add_argument("--subject-pct", type=float, default=88, help="nearest N%% = subject (true colour, lock target)")
    ap.add_argument("--floor-grid", type=float, default=0.32)
    ap.add_argument("--grid-step", type=float, default=0, help="0 = camera height / 5")
    ap.add_argument("--floor-dust", type=int, default=90000)
    ap.add_argument("--frustum", type=float, default=0.5)
    ap.add_argument("--dof", type=float, default=7)
    ap.add_argument("--bloom", type=float, default=0.55)
    ap.add_argument("--exposure", type=float, default=1.15)
    ap.add_argument("--glitch", type=float, default=0.7)
    ap.add_argument("--grain", type=float, default=0.035)
    ap.add_argument("--hud", type=int, default=1)
    # events + sound
    ap.add_argument("--events", default="", help="override: 'scan@1.2,rush@2.5,lock@3.4,move@2.0' (seconds)")
    ap.add_argument("--rewind-at", type=float, default=0.80, help="fraction of the clip; 0 = no rewind")
    ap.add_argument("--rewind-len", type=float, default=0.45, help="seconds of output spent rewinding")
    ap.add_argument("--sfx", type=float, default=0.8, help="volume of the synthesised event sounds, 0 = off")
    ap.add_argument("--src-audio", type=float, default=0.6, help="volume of the input clip's own sound")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    W, H = map(int, args.size.lower().split("x"))
    S = max(1, args.ssaa)
    WS, HS = W * S, H * S
    rng = np.random.default_rng(args.seed)
    still = Path(args.out).suffix.lower() in (".png", ".jpg", ".jpeg")

    src = vslib.FrameSource(args.input, width=args.grid, fps=args.fps)
    T = args.seconds or (src.n / args.fps if src.n > 1 else 8.0)
    n_frames = 1 if still else int(round(T * args.fps))
    print(f"source {src.w}x{src.h} x{src.n}  -> {n_frames} frames {W}x{H}", flush=True)

    D = compute_depth(src, args)
    gh, gw = src.h, src.w
    f_src = (gh / 2) / math.tan(math.radians(args.src_fov) / 2)
    jit = rng.uniform(-0.5, 0.5, (gh, gw, 2)).astype(np.float32)
    pr = rng.random((gh, gw)).astype(np.float32)                         # per-point fixed random

    # ---- camera solve on frame 0
    P0c, _ = backproject(D[0], args, f_src, jit * 0)
    p0, Rw, hgt, pitch = solve_floor(P0c, D[0], args, rng)
    print(f"solved camera: vertical FOV {args.src_fov:.1f} deg, pitch {pitch:.1f} deg down, height {hgt:.3f}",
          flush=True)

    def to_world(Pc):
        return ((Pc.reshape(-1, 3) - p0) @ Rw.T).astype(np.float32)

    Pw0 = to_world(P0c)
    sub0 = D[0].reshape(-1) >= np.percentile(D[0], args.subject_pct)
    Tgt = np.median(Pw0[sub0], 0)
    cam0 = (np.zeros(3) - p0) @ Rw.T                                    # = (0, hgt, 0)
    fwd0 = Rw @ np.array([0, 0, 1.0])
    up0 = Rw @ np.array([0, 1.0, 0])
    dist0 = float(np.linalg.norm(Tgt - cam0))
    look0 = cam0 + fwd0 * dist0
    step = args.grid_step or hgt / 5

    # ---- camera keyframes (Blender-style: reveal -> pull back -> 突入 dive -> orbit)
    off = cam0 - Tgt
    if args.path == "reveal":
        kpos = [(0.0, cam0), (0.10, cam0 + (cam0 - Tgt) * 0.05),
                (0.36, Tgt + rot_y(off, args.yaw) * args.pull + np.array([0, hgt * args.rise, 0])),
                (0.58, Tgt + norm(rot_y(off * [1, 1.6, 1], -args.yaw * 0.5)) * dist0 * args.dive),
                (0.78, Tgt + norm(rot_y(off * [1, 1.8, 1], -args.yaw * 1.3)) * dist0 * 1.55),
                (1.0, Tgt + norm(rot_y(off * [1, 1.3, 1], -args.yaw * 2.0)) * dist0 * 1.95)]
        klook = [(0.0, look0), (0.10, look0), (0.36, Tgt * 0.75 + look0 * 0.25), (0.58, Tgt), (0.78, Tgt), (1.0, Tgt)]
        kfov = [(0.0, [args.src_fov]), (0.10, [args.src_fov]), (0.36, [args.fov]), (0.58, [args.fov + 14]),
                (1.0, [args.fov])]
        kroll = [(0.0, [0.0]), (0.36, [-4.0]), (0.58, [7.0]), (1.0, [-2.0])]
        key_t = (0.50 * T, 0.58 * T)
    elif args.path == "orbit":
        kpos = [(t, Tgt + rot_y(off, args.yaw * math.sin(t * math.pi * 1.2)) * (1.25 - 0.3 * t)
                 + np.array([0, hgt * 0.3 * math.sin(t * math.pi), 0])) for t in np.linspace(0, 1, 7)]
        klook = [(0.0, Tgt), (1.0, Tgt)]
        kfov = [(0.0, [args.fov]), (1.0, [args.fov])]
        kroll = [(0.0, [0.0]), (1.0, [0.0])]
        key_t = (0.45 * T, 0.55 * T)
    else:
        kpos = [(0.0, cam0), (1.0, cam0 + (Tgt - cam0) * 0.35)]
        klook = [(0.0, look0), (1.0, look0 * 0.5 + Tgt * 0.5)]
        kfov = [(0.0, [args.src_fov]), (1.0, [args.src_fov])]
        kroll = [(0.0, [0.0]), (1.0, [0.0])]
        key_t = (0.5 * T, 0.6 * T)

    # ---- timeline: events and the rewind time remap (tau = story time)
    events = parse_events(args.events, T) if args.events else default_events(T, key_t)
    rewind = None
    speed = np.ones(max(n_frames, 1))
    if args.rewind_at > 0 and not still:
        r0 = int(args.rewind_at * T * args.fps)
        r1 = r0 + int(args.rewind_len * args.fps)
        speed[r0:r1] = -2.2
        speed[r1:] = 1.0 + 2.2 * args.rewind_len * 2 / max(T - r1 / args.fps, 0.5) * 0.5  # catch up
        rewind = (r0 / args.fps, args.rewind_len)
        events = [e for e in events if not (r0 / args.fps - 0.05 < e[1] < r1 / args.fps + 0.1)]
    tau = np.clip(np.concatenate([[0], np.cumsum(speed[:-1])]) / args.fps, 0, T)
    if still:
        tau = np.array([args.at * T])
    print("events:", ", ".join(f"{k}@{t:.2f}" for k, t in sorted(events, key=lambda e: e[1])),
          (f"rewind@{rewind[0]:.2f}" if rewind else ""), flush=True)

    # ---- sound
    audio_path = None
    if not still and (args.sfx > 0 or args.src_audio > 0):
        sr = 44100
        sfx = synth_sfx(events, rewind, T, sr) if args.sfx > 0 else np.zeros(int((T + 2) * sr), np.float32)
        audio_path = Path(tempfile.mkdtemp()) / "mix.wav"
        has_audio = Path(args.input).suffix.lower() in vslib.VIDEO_EXT
        mix_audio(audio_path, sfx, sr, args.input if has_audio else None, args.src_audio, args.sfx, T)

    # ---- static layers in world space
    R = max(2.5 * float(np.linalg.norm(off * [1, 0, 1])), 6 * step)
    nl = int(R / step)
    glines = []
    for k in range(-nl, nl + 1):
        c = k * step
        glines.append(line_points(np.array([Tgt[0] + c, 0, Tgt[2] - R]), np.array([Tgt[0] + c, 0, Tgt[2] + R]), 1600))
        glines.append(line_points(np.array([Tgt[0] - R, 0, Tgt[2] + c]), np.array([Tgt[0] + R, 0, Tgt[2] + c]), 1600))
    G = np.concatenate(glines)
    Gfade = np.exp(-(np.hypot(G[:, 0] - Tgt[0], G[:, 2] - Tgt[2]) / (0.55 * R)) ** 2)
    dust = np.stack([Tgt[0] + rng.uniform(-R, R, args.floor_dust), rng.normal(0, step * 0.02, args.floor_dust),
                     Tgt[2] + rng.uniform(-R, R, args.floor_dust)], 1)
    dust_ph = rng.uniform(0, 2 * np.pi, args.floor_dust)
    dust_fr = rng.uniform(1.5, 6.0, args.floor_dust)
    dust_b = np.exp(rng.normal(-0.3, 0.7, args.floor_dust))
    dfade = np.exp(-(np.hypot(dust[:, 0] - Tgt[0], dust[:, 2] - Tgt[2]) / (0.6 * R)) ** 2)
    # source camera frustum + image plane (解析: where the photo was taken from)
    tf = math.tan(math.radians(args.src_fov) / 2)
    rgt = np.cross(fwd0, up0)
    zc = dist0 * 1.15
    corners = [cam0 + fwd0 * zc + up0 * sy * tf * zc + rgt * sx * tf * zc * (gw / gh) for sx, sy in
               ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    fr = [line_points(cam0, c, 900) for c in corners] + \
         [line_points(corners[i], corners[(i + 1) % 4], 900) for i in range(4)]
    F = np.concatenate(fr)

    font_s, font_m, font_l = load_font(max(10, W // 70)), load_font(max(12, W // 52)), load_font(max(16, W // 30))
    writer = None if still else vslib.VideoWriter(args.out, W, H, args.fps, crf=args.crf, audio_from=audio_path)
    box_s = None
    t_start = time.time()
    for fi in range(n_frames):
        tt = float(tau[fi])                                   # story time (rewind runs backwards)
        u = tt / T
        k = min(src.n - 1, int(round(tt * args.fps))) if src.n > 1 else 0
        d = D[k]
        rgb = src.frame(k)
        if args.show == "depth":
            img = np.repeat(d[..., None], 3, -1)
            out = np.asarray(Image.fromarray(vslib.to_uint8(img)).resize((W, H), Image.BICUBIC))
            if still:
                Image.fromarray(out).save(args.out)
            else:
                writer.write(out)
            continue

        # ---- points
        Pc, Z = backproject(d, args, f_src, jit)
        gx = np.abs(np.diff(Z, axis=1, append=Z[:, -1:]))
        gy = np.abs(np.diff(Z, axis=0, append=Z[-1:, :]))
        edge = np.maximum(gx, gy) / Z
        keep = (edge < args.edge_cut) | (pr < args.edge_keep)
        Pw = to_world(Pc)
        Pw += vslib.fine_noise(Pw * (1 / max(hgt, 1e-3)), tt, freq=6, speed=0.6, octaves=3) * args.shiver * hgt
        col = rgb.reshape(-1, 3).copy()
        dflat = d.reshape(-1)
        subj = dflat >= np.percentile(dflat, args.subject_pct)
        keep = keep.reshape(-1)
        size_w = (Z / f_src).reshape(-1) * args.point_size        # world footprint of one source pixel

        # ---- grade (賑やかし 1: cyber tint, subject keeps its colour)
        lum = vslib.luminance(col)
        if args.palette == "cyber":
            tint = vslib.ramp(lum, [(0.0, (0.008, 0.015, 0.04)), (0.35, (0.03, 0.08, 0.22)),
                                    (0.7, (0.25, 0.45, 0.85)), (1.0, (0.85, 0.95, 1.0))])
        elif args.palette == "amber":
            tint = vslib.ramp(lum, [(0.0, (0.03, 0.01, 0.0)), (0.5, (0.55, 0.25, 0.05)), (1.0, (1.0, 0.85, 0.6))])
        elif args.palette == "mono":
            tint = np.repeat(lum[:, None], 3, 1)
        else:
            tint = col
        a = np.where(subj, args.tint * 0.25, args.tint)[:, None]
        col = col * (1 - a) + tint * a

        # ---- events -> envelopes
        def env(kind, attack=0.04, decay=0.6):
            return max([env_after(tt, t0, attack, decay) for kk, t0 in events if kk == kind] + [0.0])
        rush = env("rush", 0.02, 0.35)
        lock = env("lock", 0.03, 0.9)
        locked = any(kk == "lock" and tt >= t0 for kk, t0 in events)
        rew = 0.0
        if rewind:
            rew = float(smoothstep(0, 0.05, fi / args.fps - rewind[0]) *
                        (1 - smoothstep(rewind[1] - 0.05, rewind[1], fi / args.fps - rewind[0])))

        # scan rings (走査): expanding ring on the floor around the subject, lights points + grid
        rdist_p = np.hypot(Pw[:, 0] - Tgt[0], Pw[:, 2] - Tgt[2])
        rdist_g = np.hypot(G[:, 0] - Tgt[0], G[:, 2] - Tgt[2])
        rdist_d = np.hypot(dust[:, 0] - Tgt[0], dust[:, 2] - Tgt[2])
        scan_p = np.zeros(len(Pw), np.float32)
        scan_g = np.zeros(len(G), np.float32)
        scan_d = np.zeros(len(dust), np.float32)
        for kk, t0 in events:
            if kk == "scan" and 0 <= tt - t0 < 1.4:
                a_ = tt - t0
                rr = a_ / 1.1 * R
                w_ = step * 0.6
                fade = (1 - a_ / 1.4) ** 1.5
                scan_p += np.exp(-((rdist_p - rr) / w_) ** 2) * fade
                scan_g += np.exp(-((rdist_g - rr) / (w_ * 2)) ** 2) * fade
                scan_d += np.exp(-((rdist_d - rr) / (w_ * 2)) ** 2) * fade
        col += scan_p[:, None] * np.array([0.25, 0.9, 1.6])
        if lock > 0:
            spark = (pr.reshape(-1)[subj] > 0.7).astype(np.float32)[:, None]      # sparkling subset, not a whiteout
            col[subj] += lock * np.array([1.4, 1.5, 1.7]) * (0.15 + 1.2 * spark)
        col *= 1 + rush * 0.8

        # ---- camera
        pos = spline(kpos, u)
        look = spline(klook, u)
        fov = float(spline(kfov, u)[0])
        roll = float(spline(kroll, u)[0])
        sh = args.shake * hgt * 0.012
        nz = np.array([math.sin(tt * 1.7 + 1) + 0.5 * math.sin(tt * 4.3), math.sin(tt * 1.3 + 2) + 0.5 * math.sin(tt * 3.7 + 1),
                       math.sin(tt * 1.1 + 4)])
        nz += np.array([math.sin(fi * 2.1), math.cos(fi * 1.7), 0]) * rush * 3
        shk = float(smoothstep(0.08, 0.2, u)) if args.path == "reveal" else 1.0   # exact source view first
        cam = LookCam(WS, HS, pos + nz * sh * shk,
                      look, fov, roll + rush * 2 * math.sin(fi * 3.1))

        # ---- opaque cloud
        sel = keep
        xy, z = cam.project(Pw[sel])
        vis = (z > 0.02) & (xy[:, 0] > -4) & (xy[:, 0] < WS + 4) & (xy[:, 1] > -4) & (xy[:, 1] < HS + 4)
        xy, z = xy[vis], z[vis]
        c = col[sel][vis]
        psz = np.clip(np.round(size_w[sel][vis] * cam.fpx / z * 1.1), 1, 5 * S).astype(np.int64)
        if args.show == "points":
            psz = np.ones_like(psz)
        rgba = np.concatenate([c, np.ones((len(c), 1), np.float32)], 1)
        img, zb = vslib.splat_points(xy, z, rgba, WS, HS, mode="opaque", point_size=psz, return_depth=True)
        bg = np.linspace(0.0, 1.0, HS, dtype=np.float32)[:, None, None]
        empty = ~np.isfinite(zb)
        img = np.where(empty[..., None], np.array([0.004, 0.008, 0.02], np.float32) +
                       bg * np.array([0.01, 0.02, 0.045], np.float32), img)

        # ---- additive layers: grid floor, dust, frustum (賑やかし 2)
        acc = np.zeros((HS, WS, 3), np.float32)
        away = float(smoothstep(0.03, 0.4, np.linalg.norm(pos - cam0) / max(hgt, 1e-6)))
        gxy, gz = cam.project(G)
        gcol = (args.floor_grid * Gfade * (0.35 + 0.65 * away) + scan_g * 1.4)[:, None] * np.array([0.55, 0.75, 1.0])
        add_points(acc, gxy, gz, gcol.astype(np.float32), zb, WS, HS)
        twk = 0.25 + 1.6 * np.clip(np.sin(dust_ph + tt * dust_fr), 0, 1) ** 12
        dcol = ((dust_b * twk * 0.5 * dfade * (0.5 + 0.5 * away) + scan_d * 1.5) * (1 + rush))[:, None] * \
            np.array([0.75, 0.88, 1.0])
        dxy, dz = cam.project(dust)
        add_points(acc, dxy, dz, dcol.astype(np.float32), zb, WS, HS)
        if args.frustum > 0 and away > 0.01:
            fxy, fz = cam.project(F)
            add_points(acc, fxy, fz, np.full((len(F), 3), args.frustum * away * 0.6, np.float32) *
                       np.array([0.8, 0.9, 1.0], np.float32), np.full((HS, WS), np.inf), WS, HS)
        img = vslib.downsample(img, S)
        acc = vslib.downsample(acc, S) * (S * 0.9)
        zo = minpool(zb, S)

        # ---- lens: DOF, bloom, tonemap
        if args.dof > 0:
            fz = float(np.linalg.norm(Tgt - pos))
            img = vslib.depth_of_field(img, zo, focus=fz, near_range=fz * 0.6, max_radius=int(args.dof), levels=4)
        img = img + acc
        if args.bloom > 0:
            hi = np.clip(img - 0.6, 0, None)
            img = img + vslib.soft_bloom(hi, radii=(3, 9, 24), weights=(0.6, 0.4, 0.3), core=0.0) * args.bloom
        img = vslib.tonemap(img, args.exposure * (1 + rush * 0.4))
        img = img ** 0.92
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        vig = 1 - 0.45 * (((xx / W - 0.5) * 1.4) ** 2 + ((yy / H - 0.5) * 1.2) ** 2)
        img *= vig[..., None]

        # ---- glitch (rush hits, rewind)
        gamt = args.glitch * max(rush, rew)
        if gamt > 0.02:
            sh_px = int(round(gamt * W * 0.012))
            img[..., 0] = np.roll(img[..., 0], sh_px, 1)
            img[..., 2] = np.roll(img[..., 2], -sh_px, 1)
            grng = np.random.default_rng(fi)
            for _ in range(int(4 + 14 * gamt)):
                y0 = grng.integers(0, H - 4)
                hh = grng.integers(2, max(3, H // 40))
                img[y0: y0 + hh] = np.roll(img[y0: y0 + hh], int(grng.normal(0, W * 0.04 * gamt)), 1)
            if rew > 0:
                img[::3] *= 1 - 0.35 * rew
                img = img * (1 - 0.25 * rew) + np.array([0.0, 0.05, 0.12]) * rew
        if args.grain > 0:
            img += np.random.default_rng(fi + 99).normal(0, args.grain, (H, W, 1)).astype(np.float32) * (0.4 + img)
        out8 = vslib.to_uint8(img)

        # ---- HUD (賑やかし 3)
        if args.hud:
            im = Image.fromarray(out8)
            dr = ImageDraw.Draw(im, "RGBA")
            m = W // 28
            L = W // 18
            for (x0, y0, sx, sy) in ((m, m, 1, 1), (W - m, m, -1, 1), (m, H - m, 1, -1), (W - m, H - m, -1, -1)):
                dr.line([(x0, y0), (x0 + sx * L, y0)], fill=(220, 235, 255, 150), width=max(1, W // 540))
                dr.line([(x0, y0), (x0, y0 + sy * L)], fill=(220, 235, 255, 150), width=max(1, W // 540))
            tc = fi / args.fps
            info = [f"SRC FOV {args.src_fov:5.1f}°", f"PITCH  {pitch:5.1f}°",
                    f"CAM {pos[0]:+.2f} {pos[1]:+.2f} {pos[2]:+.2f}", f"PTS {int(sel.sum()):,}"]
            for j, s in enumerate(info):
                dr.text((m + 6, m + L * 0.45 + j * font_s.size * 1.35), s, font=font_s, fill=(200, 220, 255, 170))
            dr.text((W - m - 6, m + L * 0.45), "REC ●", font=font_s, fill=(255, 80, 60, 200), anchor="ra")
            dr.text((W - m - 6, m + L * 0.45 + font_s.size * 1.35), f"{int(tc // 60):02d}:{tc % 60:05.2f}",
                    font=font_s, fill=(200, 220, 255, 170), anchor="ra")
            stage = "REWIND <<" if rew > 0.1 else ("SCANNING" if scan_g.max() > 0.2 else
                                                    ("TARGET LOCK" if lock > 0.3 else "DEPTH → 3D"))
            dr.text((m + 6, H - m - L * 0.45), stage, font=font_m, fill=ORANGE + (220,), anchor="ld")
            if scan_g.max() > 0.05:
                bars = int(min(1.0, scan_g.max()) * 12)
                dr.text((m + 6, H - m - L * 0.45 - font_m.size * 1.4), "█" * bars + "░" * (12 - bars),
                        font=font_s, fill=(120, 220, 255, 200), anchor="ld")
            # lock-on box around the subject (ロック)
            if locked:
                sp = np.flatnonzero(subj & keep)
                if len(sp) > 50:
                    sp = sp[:: max(1, len(sp) // 4000)]
                    sxy, sz = cam.project(Pw[sp])
                    ok = sz > 0.02
                    if ok.sum() > 20:
                        sxy = sxy[ok] / S
                        bx = np.array([*np.percentile(sxy[:, 0], [4, 96]), *np.percentile(sxy[:, 1], [4, 96])])
                        box_s = bx if box_s is None else box_s * 0.6 + bx * 0.4
                        cx, cy = (box_s[0] + box_s[1]) / 2, (box_s[2] + box_s[3]) / 2
                        hw, hh = (box_s[1] - box_s[0]) / 2, (box_s[3] - box_s[2]) / 2
                        sc = 1 + 0.6 * lock * (1 - min(1.0, lock * 1.5)) + 0.25 * math.exp(-(tt - max(
                            t0 for kk, t0 in events if kk == "lock" and tt >= t0)) * 8)
                        hw, hh = hw * sc + W * 0.02, hh * sc + W * 0.02
                        x0, x1, y0, y1 = cx - hw, cx + hw, cy - hh, cy + hh
                        cl = min(hw, hh) * 0.35
                        wd = max(2, W // 400)
                        a_ = int(150 + 105 * min(1.0, lock + 0.4))
                        for (px, py, sx, sy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
                            dr.line([(px, py), (px + sx * cl, py)], fill=ORANGE + (a_,), width=wd)
                            dr.line([(px, py), (px, py + sy * cl)], fill=ORANGE + (a_,), width=wd)
                        dr.line([(cx - W * 0.012, cy), (cx + W * 0.012, cy)], fill=ORANGE + (120,), width=1)
                        dr.line([(cx, cy - W * 0.012), (cx, cy + W * 0.012)], fill=ORANGE + (120,), width=1)
                        lx = min(W - m - W * 0.2, x1 + W * 0.04)
                        ly = max(m + L, y0)
                        dr.line([(x1, y0 + cl * 0.5), (lx, ly), (lx + W * 0.18, ly)], fill=ORANGE + (200,), width=1)
                        dist = float(np.linalg.norm(Tgt - pos))
                        dr.rectangle([lx, ly + 4, lx + W * 0.18, ly + 4 + font_l.size * 1.3], fill=ORANGE + (215,))
                        dr.text((lx + 6, ly + 6), "T-054", font=font_l, fill=(20, 12, 4, 255))
                        for j, s in enumerate([f"DIST {dist:5.2f}", f"CONF {0.91 + 0.08 * lock:4.2f}",
                                               "LOCK" if lock > 0.05 else "TRACK"]):
                            dr.text((lx + 4, ly + 10 + font_l.size * 1.3 + j * font_s.size * 1.3), s, font=font_s,
                                    fill=ORANGE + (220,))
            out8 = np.asarray(im)

        if still:
            Image.fromarray(out8).save(args.out)
        else:
            writer.write(out8)
        if fi % 15 == 0 or still:
            el = time.time() - t_start
            print(f"frame {fi + 1}/{n_frames}  {el:.0f}s  (~{el / (fi + 1) * (n_frames - fi - 1) / 60:.1f} min left)",
                  flush=True)
    if writer:
        writer.close()
    print("wrote", args.out)


if __name__ == "__main__":
    main()
