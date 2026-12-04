#!/usr/bin/env python3
"""Method 01 — Texture Lookup onto 3D points (code-only port of TouchDesigner's Lookup Texture POP/SOP).

Pipeline (same order as the TD network):
  Grid of points (with Tex/UV attribute)        ~ Grid POP / Grid SOP
  -> sample 2D texture at each point's UV       ~ Lookup Texture (U=Tex(0), V=Tex(1), Normalized)
  -> remap channels From Low/High -> To Low/High
  -> displace points in Z (luma / wave)         ~ Noise / Math POP
  -> perspective camera + point splat           ~ Camera COMP + Render TOP
  -> PNG / MP4 (+ optional PLY point cloud)     ~ Movie File Out TOP

Examples:
  python3 texture_lookup_points.py --input photo.jpg --out still.png
  python3 texture_lookup_points.py --input clip.mp4 --out points.mp4 --grid 320x180 --depth 0.5
  python3 texture_lookup_points.py --input photo.jpg --out orbit.mp4 --frames 150 --orbit 35
  python3 texture_lookup_points.py --out test.mp4 --frames 60          # procedural test texture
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


def parse_wh(s: str):
    """'1080x1350' -> (1080, 1350); rounded down to even numbers (H.264 yuv420p needs even sizes)."""
    w, h = s.lower().split("x")
    return max(2, int(w) // 2 * 2), max(2, int(h) // 2 * 2)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", help="image or video. Omit for a procedural test texture.")
    p.add_argument("--out", required=True, help=".png/.jpg for a still, .mp4 for video")
    p.add_argument("--size", default="1080x1350", help="output WxH (default 1080x1350 = IG portrait)")
    p.add_argument("--grid", default="auto", help="points cols x rows, e.g. 320x180. auto = follow texture aspect, ~360k pts")
    p.add_argument("--frames", type=int, default=0, help="frame count for image input -> video (0 = still)")
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--max-frames", type=int, default=0, help="cap frames for video input (0 = all)")
    # Lookup Texture page
    p.add_argument("--extend", default="hold", choices=["hold", "repeat", "mirror", "zero"], help="Input Extend Mode")
    p.add_argument("--no-interp", action="store_true", help="Interpolate Off (nearest pixel)")
    p.add_argument("--no-pixel-center", action="store_true", help="Pixel Centered Sampling Off")
    p.add_argument("--uv-offset", default="0,0", help="Lookup Index Offset u,v")
    p.add_argument("--uv-scale", default="1,1", help="scale UV around 0.5 (zoom into texture)")
    p.add_argument("--from-range", default="0,1", help="From Low,High (applied to RGBA)")
    p.add_argument("--to-range", default="0,1", help="To Low,High")
    # geometry
    p.add_argument("--displace", default="luma", choices=["none", "luma", "wave", "luma+wave"])
    p.add_argument("--depth", type=float, default=0.35, help="displacement amount")
    p.add_argument("--jitter", type=float, default=0.35, help="random point jitter (breaks grid moire)")
    # camera / render
    p.add_argument("--yaw", type=float, default=-18)
    p.add_argument("--pitch", type=float, default=28)
    p.add_argument("--orbit", type=float, default=0, help="yaw sweep in degrees over the clip")
    p.add_argument("--fov", type=float, default=38)
    p.add_argument("--distance", type=float, default=0, help="camera distance (0 = auto-fit plane in frame)")
    p.add_argument("--mode", default="additive", choices=["additive", "opaque"])
    p.add_argument("--gain", type=float, default=0.9, help="brightness (additive is density-normalized; 1 = average)")
    p.add_argument("--point-size", type=float, default=1.0, help="in output pixels")
    p.add_argument("--ssaa", type=int, default=2, help="supersampling factor (anti-aliasing)")
    p.add_argument("--glow", type=float, default=0.35, help="bloom strength (0 = off)")
    p.add_argument("--bg", default="0,0,0", help="background r,g,b in 0..1")
    p.add_argument("--keep-audio", action="store_true", help="copy audio from video input")
    p.add_argument("--ply", help="also write the point cloud of the first frame to this .ply")
    return p.parse_args(argv)


def floats(s, n=None):
    v = [float(x) for x in s.split(",")]
    return v if n is None else (v * n)[:n]


def make_grid(cols, rows, aspect, jitter, rng):
    """Points on a plane (longest side spans [-1, 1]) with a Tex (u,v) attribute, like Grid POP."""
    u = (np.arange(cols, dtype=np.float32) + 0.5) / cols
    v = (np.arange(rows, dtype=np.float32) + 0.5) / rows
    uu, vv = np.meshgrid(u, v)
    uu, vv = uu.ravel(), vv.ravel()
    if jitter:
        uu = uu + (rng.random(uu.size, dtype=np.float32) - 0.5) * jitter / cols
        vv = vv + (rng.random(vv.size, dtype=np.float32) - 0.5) * jitter / rows
    m = max(aspect, 1.0)
    pos = np.stack([(uu * 2 - 1) * aspect / m, (vv * 2 - 1) / m, np.zeros_like(uu)], 1)
    return pos, uu, vv


def render_frame(tex, a, pos0, u, v, t, cam):
    uo, vo = floats(a.uv_offset, 2)
    us, vs = floats(a.uv_scale, 2)
    lu = (u - 0.5) / us + 0.5 + uo
    lv = (v - 0.5) / vs + 0.5 + vo
    rgba = vslib.sample_texture(tex, lu, lv, extend=a.extend, interpolate=not a.no_interp,
                                pixel_centered=not a.no_pixel_center)
    flo, fhi = floats(a.from_range, 2)
    tlo, thi = floats(a.to_range, 2)
    rgba = np.clip(vslib.remap(rgba, flo, fhi, tlo, thi), 0, None)

    pos = pos0.copy()
    if "luma" in a.displace:
        pos[:, 2] += (vslib.luminance(rgba) - 0.5) * a.depth * 2
    if "wave" in a.displace:
        pos[:, 2] += np.sin(pos[:, 0] * 3.0 + t * 2.0) * np.cos(pos[:, 1] * 2.5 - t * 1.3) * a.depth
        # harmonics: finer animated noise rides on the big wave (Noise POP, Harmonics 4)
        pos += vslib.fine_noise(pos0 * 1.0, t, 6.0, 1.2, seed=3, octaves=4) * (a.depth * 0.06)
    xy, depth = cam.project(pos)
    return pos, rgba, xy, depth


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(7)
    is_video_in = bool(a.input) and Path(a.input).suffix.lower() in vslib.VIDEO_EXT
    want_video = out.suffix.lower() in vslib.VIDEO_EXT

    # ---- source
    if is_video_in:
        info = vslib.probe_video(a.input)
        tw, th = info["width"], info["height"]
        scale = min(1.0, 960 / max(tw, th))            # sampling texture never needs > ~960px
        tw, th = max(2, int(tw * scale) // 2 * 2), max(2, int(th * scale) // 2 * 2)
        frames_iter = iter(vslib.VideoReader(a.input, tw, th))
        fps = a.fps if a.fps != 30 else info["fps"]
        total = info["frames"] or 0
    else:
        tex0 = vslib.read_image(a.input) if a.input else vslib.procedural_texture()
        th, tw = tex0.shape[:2]
        fps = a.fps
        total = a.frames if want_video else 1
        if want_video and total <= 0:
            total = int(fps * 5)
    if a.max_frames:
        total = min(total, a.max_frames) if total else a.max_frames

    aspect = tw / th
    if a.grid == "auto":
        rows = int(round((360000 / aspect) ** 0.5))
        cols = int(round(rows * aspect))
    else:
        cols, rows = parse_wh(a.grid)
    pos0, u, v = make_grid(cols, rows, aspect, a.jitter, rng)
    print(f"[texture_lookup_points] texture {tw}x{th}  points {cols}x{rows}={cols*rows:,}  "
          f"out {W}x{H} ssaa {S}  frames {total or '?'}", file=sys.stderr)

    gain = a.gain
    dist = a.distance or 1.15 / (np.tan(np.radians(a.fov) / 2) * min(W / H, 1.0))
    bg = floats(a.bg, 3)

    writer = vslib.VideoWriter(out, W, H, fps,
                               audio_from=a.input if (a.keep_audio and is_video_in) else None) if want_video else None
    t0 = time.time()
    i = 0
    while True:
        if is_video_in:
            tex = next(frames_iter, None)
            if tex is None:
                break
        else:
            tex = tex0 if a.input else vslib.procedural_texture(t=i / fps)
        n = max(total, 1)
        k = i / max(n - 1, 1)
        cam = vslib.Camera(W * S, H * S, a.fov, dist, a.yaw + (k - 0.5) * a.orbit, a.pitch)
        pos, rgba, xy, depth = render_frame(tex, a, pos0, u, v, i / fps, cam)
        if i == 0 and a.ply:
            vslib.write_ply(a.ply, pos, rgba)
        img = vslib.splat_points(xy, depth, rgba, W * S, H * S, mode=a.mode, point_size=max(1, round(a.point_size * S)),
                                 gain=gain, background=bg)
        img = vslib.downsample(img, S)
        img = vslib.glow(img, radius=max(2, W // 160), strength=a.glow)
        frame = vslib.to_uint8(img)
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
            break
        i += 1
        if i % 30 == 0:
            print(f"  frame {i}/{total or '?'}  {i / (time.time() - t0):.1f} fps", file=sys.stderr)
        if total and i >= total:
            break
    if writer:
        writer.close()
    print(f"[texture_lookup_points] wrote {out} ({i or 1} frame(s), {time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
