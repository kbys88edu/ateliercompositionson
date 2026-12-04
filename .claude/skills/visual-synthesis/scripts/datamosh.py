#!/usr/bin/env python3
"""Method 05 — Datamosh (code-only port of TD 'Movie File In -> opticalFlow -> GLSL Multi <-> Feedback').

The six steps from the reference write-up, in order:
  1. motion vectors for the whole image       ~ opticalFlow palette COMP   -> optical_flow()
  2. displace the sampling UV by the motion   ~ texture(fb, uv - mot)      -> warp()
  3. recycle pixels (don't clear each frame)  ~ Feedback TOP into input 3  -> `feedback` buffer
  4. blend unprocessed / processed pixels     ~ mix(col, moshed, amount)
  5. quantize sampling into blocks            ~ floor(uv*blocks)/blocks    -> block_average()
  6. per-block noise                          ~ hash(block, frame)         -> random refresh / jitter

Plus the codec idea behind it: an "I-frame" resets the feedback to the clean frame;
between I-frames only motion ("P-frame") is applied, so old pixels smear along new motion.

Optical flow: OpenCV Farneback if `cv2` is importable (pip install opencv-python-headless),
otherwise a pure-numpy block-matching fallback (slower, blockier — which suits the look).

Examples:
  python3 datamosh.py --input clip.mp4 --out mosh.mp4
  python3 datamosh.py --input clip.mp4 --out mosh.mp4 --iframe-every 90 --block 24 --refresh 0.01
  python3 datamosh.py --input a.mp4 --out mosh.mp4 --mosh-at 2.0,5.5      # I-frames only at these seconds
  python3 datamosh.py --input clip.mp4 --out debug.mp4 --show-flow        # Example 1: col += mot
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vslib  # noqa: E402

try:
    import cv2  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", required=True, help="video with motion (static shots won't mosh)")
    p.add_argument("--out", required=True, help=".mp4")
    p.add_argument("--width", type=int, default=0, help="processing/output width (0 = source, max 1080)")
    p.add_argument("--max-seconds", type=float, default=0)
    p.add_argument("--block", type=int, default=16, help="macroblock size in px (step 5)")
    p.add_argument("--multiscale", type=float, default=0.6,
                   help="0..1 share of regions split into half-size blocks or merged into 2x blocks "
                        "(codec-like partition, changes every ~0.5 s) - mixes coarse and fine smear")
    p.add_argument("--gain", type=float, default=1.0, help="motion vector multiplier")
    p.add_argument("--amount", type=float, default=1.0, help="blend clean->moshed (step 4)")
    p.add_argument("--refresh", type=float, default=0.004, help="per-block chance per frame to show clean pixels (step 6)")
    p.add_argument("--still-refresh", type=float, default=0.0,
                   help="blocks with |motion| < this (px) take the clean frame (keeps static areas sharp)")
    p.add_argument("--jitter", type=float, default=0.6, help="per-block random extra displacement in px (step 6)")
    p.add_argument("--iframe-every", type=float, default=0, help="seconds between I-frame resets (0 = only first frame)")
    p.add_argument("--mosh-at", default="", help="comma list of seconds where a clean I-frame is inserted")
    p.add_argument("--keep-audio", action="store_true")
    p.add_argument("--show-flow", action="store_true", help="debug: output col + motion (reference example 1)")
    p.add_argument("--fallback", action="store_true", help="force numpy block matching even if cv2 exists")
    p.add_argument("--seed", type=int, default=0)
    return p.parse_args(argv)


# ---------------------------------------------------------------- step 1: motion vectors
def flow_blockmatch(prev_l, cur_l, block=16, search=6):
    """Numpy block matching: for each block in cur, find the offset into prev minimising SAD.

    Returns per-pixel flow (H, W, 2) in pixels such that cur(x) ~= prev(x - flow).
    """
    h, w = cur_l.shape
    s = 2                                                         # search on half-res for speed
    pl, cl = prev_l[::s, ::s], cur_l[::s, ::s]
    b = max(2, block // s)
    hh, ww = (cl.shape[0] // b) * b, (cl.shape[1] // b) * b
    cl = cl[:hh, :ww]
    pad = np.pad(pl, search, mode="edge")
    best = np.full((hh // b, ww // b), np.inf, np.float32)
    bx = np.zeros_like(best)
    by = np.zeros_like(best)
    for dy in range(-search, search + 1):
        for dx in range(-search, search + 1):
            shifted = pad[search - dy: search - dy + hh, search - dx: search - dx + ww]
            sad = np.abs(shifted - cl).reshape(hh // b, b, ww // b, b).sum((1, 3))
            sad += 1e-3 * (dx * dx + dy * dy)                    # prefer small motion on ties
            m = sad < best
            best[m], bx[m], by[m] = sad[m], dx, dy
    f = np.stack([bx, by], -1) * s
    f = np.repeat(np.repeat(f, block, 0), block, 1)
    out = np.zeros((h, w, 2), np.float32)
    out[: min(h, f.shape[0]), : min(w, f.shape[1])] = f[:h, :w]
    return out


def optical_flow(prev_rgb, cur_rgb, block, force_fallback=False):
    if cv2 is not None and not force_fallback:
        a = (vslib.luminance(prev_rgb) * 255).astype(np.uint8)
        b = (vslib.luminance(cur_rgb) * 255).astype(np.uint8)
        # flow from cur back to prev: prev(x + f) ~= cur(x)  -> we want cur(x) ~= prev(x - mot), mot = -f
        f = cv2.calcOpticalFlowFarneback(b, a, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        return -f
    return flow_blockmatch(vslib.luminance(prev_rgb), vslib.luminance(cur_rgb), block)


# ---------------------------------------------------------------- step 5: quantize into blocks
def block_average(f, block):
    h, w = f.shape[:2]
    hh, ww = -(-h // block) * block, -(-w // block) * block
    pad = np.pad(f, ((0, hh - h), (0, ww - w), (0, 0)), mode="edge")
    m = pad.reshape(hh // block, block, ww // block, block, -1).mean((1, 3))
    return m                                                       # (by, bx, C)


def upsample_blocks(m, block, h, w):
    return np.repeat(np.repeat(m, block, 0), block, 1)[:h, :w]


# ---------------------------------------------------------------- step 2: displace UV
def warp(img, mot):
    """out(x) = img(x - mot)  (bilinear, clamp)."""
    h, w = img.shape[:2]
    if cv2 is not None:
        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        return cv2.remap(img, gx - mot[..., 0], gy - mot[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u = (x - mot[..., 0] + 0.5) / w
    v = 1 - (y - mot[..., 1] + 0.5) / h
    return vslib.sample_texture(img, u, v, extend="hold")


def main(argv=None):
    a = parse_args(argv)
    info = vslib.probe_video(a.input)
    W = a.width or min(info["width"], 1080)
    W -= W % 2
    H = int(round(info["height"] * W / info["width"])) // 2 * 2
    fps = info["fps"] or 30
    rng = np.random.default_rng(a.seed)
    mosh_at = sorted(int(round(float(s) * fps)) for s in a.mosh_at.split(",") if s.strip())
    every = int(round(a.iframe_every * fps)) if a.iframe_every > 0 else 0
    writer = vslib.VideoWriter(a.out, W, H, fps, audio_from=a.input if a.keep_audio else None)
    backend = "numpy-blockmatch" if (cv2 is None or a.fallback) else "opencv-farneback"
    print(f"[datamosh] {W}x{H} @ {fps:.2f}  flow={backend}  block={a.block}", file=sys.stderr)

    prev = feedback = None
    t0 = time.time()
    i = 0
    for frame in vslib.VideoReader(a.input, W, H):
        cur = frame[..., :3]
        if a.max_seconds and i >= a.max_seconds * fps:
            break
        iframe = feedback is None or (every and i % every == 0) or (i in mosh_at)
        if iframe:
            out = cur.copy()
        else:
            mot = optical_flow(prev, cur, a.block, a.fallback) * a.gain                # 1
            mb = block_average(mot, a.block)                                               # 5
            by, bx = mb.shape[:2]
            if a.multiscale > 0:                     # variable block partition, like a real encoder
                fine = upsample_blocks(block_average(mot, max(2, a.block // 2)), max(2, a.block // 2), H, W)
                coarse = upsample_blocks(block_average(mot, a.block * 2), a.block * 2, H, W)
                bb = a.block * 2
                prng = np.random.default_rng(a.seed * 7919 + i // int(max(1, fps / 2)))
                part = prng.random(((H + bb - 1) // bb, (W + bb - 1) // bb))
                part = np.repeat(np.repeat(part, bb, 0), bb, 1)[:H, :W, None]
                mid = upsample_blocks(mb, a.block, H, W)
                lo, hi = a.multiscale / 2, 1 - a.multiscale / 2
                mot_px = np.where(part < lo, fine, np.where(part > hi, coarse, mid))
            else:
                mot_px = None
            if a.show_flow:
                out = np.clip(cur + np.abs(upsample_blocks(mb, a.block, H, W)).mean(-1, keepdims=True) * 0.05
                              * np.array([1, 0.3, 0.8], np.float32), 0, 1)
            else:
                disp = mot_px if mot_px is not None else upsample_blocks(mb, a.block, H, W)
                if a.jitter:
                    disp = disp + upsample_blocks(rng.normal(0, a.jitter, mb.shape).astype(np.float32), a.block, H, W)
                moshed = warp(feedback, disp)                                              # 2 + 3
                clean = rng.random((by, bx)) < a.refresh                                   # 6
                if a.still_refresh > 0:
                    clean |= np.hypot(mb[..., 0], mb[..., 1]) < a.still_refresh
                cm = upsample_blocks(clean[..., None].astype(np.float32), a.block, H, W)
                moshed = moshed * (1 - cm) + cur * cm
                out = cur * (1 - a.amount) + moshed * a.amount                             # 4
        feedback = out
        prev = cur
        writer.write(vslib.to_uint8(out))
        i += 1
        if i % 30 == 0:
            print(f"  frame {i}  {i / (time.time() - t0):.1f} fps", file=sys.stderr)
    writer.close()
    print(f"[datamosh] wrote {a.out} ({i} frames, {time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
