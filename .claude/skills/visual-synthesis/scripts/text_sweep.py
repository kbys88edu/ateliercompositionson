#!/usr/bin/env python3
"""Method 08 — Particle sweep (code-only port of TD 'Let's sweep some particles' POPs).

TD network (tutorial)                                   code equivalent here
  Text TOP (white text on black)                        PIL text render (--text, --font) or --input image
  TOP to POP -> Transform POP (Translate 0.5)           one point per pixel, centred
  Delete POP  Attribute Color(0) < 0.01                 drop black pixels (only the letters remain)
  Particle POP  Max/Birth 100000, Life 10, Speed 50,    particles keep the text shape until released
                Randomize Input Points ON
  Group POP  P(0) < slider1, Invert ON                  sweep line: points the line has passed are released
  Noise POP  Simplex 4D, Period 2, Amplitude 0.005,     noise acts ONLY on the released group
             Group = group1
  Copy POP (Box) -> Geometry + PBR -> Render            crisp tiny boxes (--look crisp) or soft sprites (--look soft)

Wind feel (added): released points drift downwind with a gust envelope, flutter in curl noise that
grows with age, fade out softly, and leave short motion streaks.

Examples:
  python3 text_sweep.py --text "LET'S\\nSWEEP\\nSOME\\nPARTICLES" --out sweep.mp4
  python3 text_sweep.py --text "風を\\n感じる" --out kaze.mp4 --look soft
  python3 text_sweep.py --input logo.png --out logo.mp4 --direction right-to-left --wind 0.6,0.25,0
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vslib  # noqa: E402
from texture_lookup_points import parse_wh  # noqa: E402

FONT_CANDIDATES = [  # bold Latin first, then fonts with Japanese glyphs
    "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
FONT_CJK = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W8.ttc",
    "C:/Windows/Fonts/YuGothB.ttc",
]


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group()
    src.add_argument("--text", default="LET'S\\nSWEEP\\nSOME\\nPARTICLES", help="text, \\n for new lines")
    src.add_argument("--input", help="image instead of text (bright pixels become particles)")
    p.add_argument("--font", help="path to a .ttf/.otf/.ttc (auto: bold Latin, or a CJK font if text has Japanese)")
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=7)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--points", type=int, default=260000, help="max particles (TD Max Particles)")
    p.add_argument("--threshold", type=float, default=0.01, help="Delete POP: drop pixels with Color(0) below this")
    p.add_argument("--direction", default="left-to-right",
                   choices=["left-to-right", "right-to-left", "top-to-bottom", "bottom-to-top"])
    p.add_argument("--sweep-start", type=float, default=0.8, help="seconds before the sweep line starts")
    p.add_argument("--sweep-time", type=float, default=3.5, help="seconds for the line to cross")
    p.add_argument("--edge-jitter", type=float, default=0.06, help="ragged sweep edge (fraction of width)")
    p.add_argument("--wind", default="0.16,0.2,-0.22", help="drift x,y,z (units/s) of released particles")
    p.add_argument("--gust", type=float, default=0.5)
    p.add_argument("--noise", type=float, default=0.12, help="3D noise displacement of released particles (units)")
    p.add_argument("--noise-freq", type=float, default=3.0, help="noise frequency (1/Period)")
    p.add_argument("--noise-speed", type=float, default=3.0, help="how fast the noise moves (time = 4th dim)")
    p.add_argument("--idle-noise", type=float, default=0.004, help="tiny noise on the unreleased letters (0 = rock solid)")
    p.add_argument("--depth", type=float, default=0.06, help="text thickness in z (extrusion, gives parallax)")
    p.add_argument("--dof", type=float, default=4)
    p.add_argument("--smoke-gain", type=float, default=0.35, help="brightness of released particles vs the letters")
    p.add_argument("--fog", type=float, default=0.8)
    p.add_argument("--period", type=float, default=2.0, help="noise period")
    p.add_argument("--life", type=float, default=3.5, help="seconds until a released particle has faded")
    p.add_argument("--look", default="soft", choices=["soft", "crisp"], help="soft sprites+bloom or crisp boxes")
    p.add_argument("--streak", type=int, default=3)
    p.add_argument("--exposure", type=float, default=1.2)
    p.add_argument("--color", default="1,1,1", help="r,g,b, or 'image' to keep the --input picture's colours")
    p.add_argument("--bg", default="0,0,0")
    p.add_argument("--yaw", type=float, default=-22)
    p.add_argument("--pitch", type=float, default=8)
    p.add_argument("--orbit", type=float, default=30)
    p.add_argument("--fov", type=float, default=35)
    p.add_argument("--zoom", type=float, default=1.15)
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--seed", type=int, default=5)
    return p.parse_args(argv)


def pick_font(text, path, size):
    has_cjk = any(ord(c) > 0x2E80 for c in text)
    cands = ([path] if path else []) + (FONT_CJK if has_cjk else FONT_CANDIDATES + FONT_CJK)
    for c in cands:
        if c and Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def text_image(text, font_path, w=900, h=1100):
    """Text TOP: white bold text, left aligned, filling the canvas."""
    text = text.replace("\\n", "\n")
    lines = text.split("\n")
    size = 400
    while size > 10:                                              # largest size that fits
        f = pick_font(text, font_path, size)
        d = ImageDraw.Draw(Image.new("L", (w, h)))
        bb = d.multiline_textbbox((0, 0), text, font=f, spacing=size * 0.05)
        if bb[2] - bb[0] <= w * 0.92 and bb[3] - bb[1] <= h * 0.92:
            break
        size = int(size * 0.92)
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    x = (w - (bb[2] - bb[0])) / 2 - bb[0]
    y = (h - (bb[3] - bb[1])) / 2 - bb[1]
    d.multiline_text((x, y), text, font=f, fill=255, spacing=size * 0.05)
    del lines
    return np.asarray(img, np.float32) / 255.0


def to_points(lum, n_max, threshold, rng):
    """TOP to POP + Delete POP: keep pixels brighter than threshold, at most n_max, randomized order."""
    h, w = lum.shape
    ys, xs = np.nonzero(lum > threshold)
    if len(xs) > n_max:
        keep = rng.choice(len(xs), n_max, replace=False)
        xs, ys = xs[keep], ys[keep]
    s = 2.0 / max(w, h)
    jit = rng.random((len(xs), 2))                                 # fill pixel area -> no grid look
    x = ((xs + jit[:, 0]) - w / 2) * s
    y = (h / 2 - (ys + jit[:, 1])) * s
    pos = np.stack([x, y, np.zeros_like(x)], 1).astype(np.float32)
    return pos, lum[ys, xs].astype(np.float32), (ys, xs)


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(a.seed)
    rgb = None
    if a.input:
        rgb = vslib.read_image(a.input)[..., :3]
        lum = vslib.luminance(rgb)
    else:
        lum = text_image(a.text, a.font, 900, int(900 * H / W))
    P0, bright, (ys, xs) = to_points(lum, a.points, a.threshold, rng)
    n = len(P0)
    P0[:, 2] = (rng.random(n).astype(np.float32) - 0.5) * a.depth          # extrude: letters have thickness

    # Group POP: when does the sweep line pass each point (+ ragged edge)
    axis = {"left-to-right": (0, 1), "right-to-left": (0, -1), "top-to-bottom": (1, -1), "bottom-to-top": (1, 1)}[a.direction]
    coord = P0[:, axis[0]] * axis[1]
    lo, hi = coord.min(), coord.max()
    frac = (coord - lo) / max(hi - lo, 1e-6) + rng.normal(0, a.edge_jitter, n)
    t_release = a.sweep_start + np.clip(frac, 0, 1.2) * a.sweep_time
    wind = np.array([float(x) for x in a.wind.split(",")], np.float32)
    field = vslib.CurlField("sines", scale=1.0 / a.period * 2.5, octaves=4, seed=a.seed, evolve=1.2)
    personal = rng.uniform(0.6, 1.4, (n, 1)).astype(np.float32)   # each particle catches the wind differently
    if a.color == "image" and rgb is not None:            # keep the picture's colours per particle
        pcol = (rgb[ys, xs] ** 1.8 * 0.55).astype(np.float32)        # linearised: additive piles up
    else:
        base_col = np.array([float(x) for x in (a.color if a.color != "image" else "1,1,1").split(",")], np.float32)
        pcol = base_col * bright[:, None]
    bg = [float(x) for x in a.bg.split(",")]

    def gust(t):
        return 1.0 + a.gust * (0.4 * np.sin(t * 0.9) + 0.25 * np.sin(t * 2.3 + 0.7))

    def positions(t):
        age = np.clip(t - t_release, 0, None)[:, None].astype(np.float32)   # 0 = still part of the text
        drift = wind * personal * (age + 0.35 * age * age) * gust(t)          # accelerate as they catch the wind
        P = P0 + drift
        rel = age[:, 0] > 0
        if rel.any():                                                         # Noise POP on group1 only
            v = field.velocity(P[rel], t)
            v /= np.sqrt((v ** 2).sum(1).mean()) + 1e-6
            grow = np.minimum(age[rel], 1.5) / 1.5
            P[rel] += v * a.noise * 1.5 * grow                                # big swirl
            # Noise POP sampled at each particle's own rest position (+time) -> it flutters, not just drifts
            P[rel] += vslib.fine_noise(P0[rel], t, a.noise_freq, a.noise_speed, seed=a.seed) * a.noise * grow
        if a.idle_noise > 0 and (~rel).any():
            P[~rel] += vslib.fine_noise(P0[~rel], t, a.noise_freq * 3, a.noise_speed * 2, seed=a.seed + 1) * a.idle_noise
        fade = np.clip(1 - age[:, 0] / a.life, 0, 1) ** 1.5
        fade = np.where(rel, fade * (a.smoke_gain + (1 - a.smoke_gain) * np.exp(-age[:, 0] * 4)), fade)
        return P, fade

    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    t_still = a.sweep_start + a.sweep_time * 0.45
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    dist = 1.15 / (np.tan(np.radians(a.fov) / 2) * min(W / H, 1.0)) / a.zoom
    print(f"[text_sweep] {n:,} particles, look={a.look}, {total} frame(s)", file=sys.stderr)
    t0 = time.time()
    for i in range(total):
        t = i / a.fps if want_video else t_still
        k = i / max(total - 1, 1) if want_video else 0.5
        cam = vslib.Camera(W * S, H * S, a.fov, dist, a.yaw + (k - 0.5) * a.orbit, a.pitch)
        if a.look == "crisp":
            P, fade = positions(t)
            col = np.concatenate([pcol, fade[:, None]], 1)
            keep = fade > 0.02
            xy, depth = cam.project(P[keep])
            img = vslib.splat_points(xy, depth, col[keep], W * S, H * S, mode="opaque",
                                     point_size=S, background=bg)
            img = vslib.downsample(img, S)
            img = vslib.glow(img, max(2, W // 300), 0.15)
        else:
            acc, hits = None, None
            ns = max(1, a.streak)
            focus = dist                                                      # keep the text plane sharp
            for j in range(ns):                                               # motion streaks
                tj = t - j / max(1, ns) * 0.6 / a.fps
                P, fade = positions(tj)
                col = pcol * fade[:, None]
                if hits is None:
                    hits = vslib.mean_hits(cam.project(P0)[0], W * S, H * S)  # exposure from the intact text
                im = vslib.render_particles_3d(P, col, cam, W, H, S, focus=focus, dof=a.dof, fog=a.fog,
                                               layers=5, hits=hits)
                acc = im if acc is None else acc + im
            img = acc / ns
            img = vslib.soft_bloom(img, radii=(max(1, W // 540), max(3, W // 180), max(8, W // 60)),
                                   weights=(0.5, 0.3, 0.2), core=0.8)
            img = vslib.tonemap(img, a.exposure) + np.array(bg, np.float32)
        frame = vslib.to_uint8(img)
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(i + 1) / (time.time() - t0):.1f} fps", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[text_sweep] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
