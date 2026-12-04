#!/usr/bin/env python3
"""Method 11 — Audio-reactive depth map to point cloud (code-only port of den_hoelscher's TD network).

Look: ONE image + its depth map become a 3D-ish point cloud of fine white grains; layers of noise
displacement react to the kick and snare, so the figure breathes, frays and sheds dust on the beat.

TD network (tutorial screenshots)                       code equivalent here
  depth_map_upscaled (Movie File In) -> Level           --depth map.png, --depth-black / --depth-gamma / --invert-depth
  Threshold (thresh1)                                   --threshold: drop background pixels (far / empty depth)
  Multiply (image x mask) -> RGB Key                    colour/brightness per point (--color mono|image)
  TOP to POP (TTo) -> Transform                         one point per pixel of a --grid sized image; z = depth*--relief
  Noise (noise1) <- Math <- Lag <- Select <- Audio      base displacement, amplitude = --noise + --kick-gain * kick
     Analysis (kick / snare) <- Audio File In
  Delete (delete1, delete2): random subsets             2 extra layers: --dust 0.25 of points with stronger noise
     -> extra noise layers                                 on the snare, --scatter 0.04 flying far, drifting away
  Merge -> Geo (point sprite) -> Render                 vslib.render_particles_3d (perspective size, fog, DOF)
  Level -> Bloom -> Lum Blur                            --exposure, --bloom

No depth map? Pass --depth luma to use blurred luminance as a stand-in (rough), or make one with any monocular
depth estimator (Depth Anything, MiDaS, Blender TrueDepth add-on) and pass the PNG. Video input is re-read every
frame, with a matching depth video (or luma depth) - points follow the footage.

Examples:
  python3 depth_points.py --out test.png                                   # procedural figure + depth
  python3 depth_points.py --input photo.jpg --depth photo_depth.png --audio song.mp3 --out reel.mp4
  python3 depth_points.py --input photo.jpg --depth luma --out reel.mp4 --bpm 128
  python3 depth_points.py --input clip.mp4 --depth clip_depth.mp4 --audio clip.mp4 --out reel.mp4   # per-frame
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


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", help="image or video (omit for a procedural test figure)")
    p.add_argument("--depth", help="depth map image/video (white = near), or 'luma'")
    p.add_argument("--audio", help="audio file or video with sound; omit for a synthetic --bpm beat")
    p.add_argument("--bpm", type=float, default=120)
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--grid", type=int, default=1000, help="points across (rows follow the image aspect)")
    # depth handling
    p.add_argument("--invert-depth", action="store_true", help="depth map is black = near")
    p.add_argument("--depth-black", type=float, default=0.0, help="Level: black point")
    p.add_argument("--depth-gamma", type=float, default=1.0, help="Level: gamma")
    p.add_argument("--threshold", type=float, default=0.08, help="Threshold: depth below this is background")
    p.add_argument("--relief", type=float, default=0.9, help="depth -> z scale")
    p.add_argument("--color", default="mono", choices=["mono", "image"])
    # noise layers driven by audio
    p.add_argument("--noise", type=float, default=0.006, help="base noise amplitude (always on)")
    p.add_argument("--kick-gain", type=float, default=0.05, help="extra base-layer amplitude per kick")
    p.add_argument("--noise-freq", type=float, default=6.0)
    p.add_argument("--dust", type=float, default=0.25, help="fraction of points in the snare-driven dust layer")
    p.add_argument("--dust-gain", type=float, default=0.12)
    p.add_argument("--scatter", type=float, default=0.04, help="fraction of points drifting off as far scatter")
    p.add_argument("--scatter-dist", type=float, default=0.6)
    p.add_argument("--wind", default="0.25,0.35,0.1", help="drift direction of the scatter layer")
    # camera + look
    p.add_argument("--fov", type=float, default=36)
    p.add_argument("--yaw", type=float, default=-10)
    p.add_argument("--pitch", type=float, default=4)
    p.add_argument("--orbit", type=float, default=16, help="yaw sweep over the clip")
    p.add_argument("--zoom", type=float, default=1.3)
    p.add_argument("--dof", type=float, default=5)
    p.add_argument("--fog", type=float, default=0.5)
    p.add_argument("--gain", type=float, default=0.8)
    p.add_argument("--exposure", type=float, default=1.0)
    p.add_argument("--bloom", type=float, default=0.9)
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--seed", type=int, default=5)
    return p.parse_args(argv)


def procedural_figure(w, h):
    """A standing figure on a plinth (image + depth), so the method runs without assets."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = x / w, y / h
    d = np.zeros((h, w), np.float32)

    def ell(cx, cy, rx, ry, z, bulge):
        q = ((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2
        m = q < 1
        d[m] = np.maximum(d[m], z + bulge * np.sqrt(1 - q[m]))

    ell(0.5, 0.17, 0.065, 0.055, 0.55, 0.12)                     # head
    ell(0.5, 0.36, 0.15, 0.16, 0.5, 0.18)                        # torso (hoodie)
    ell(0.38, 0.38, 0.05, 0.14, 0.52, 0.08)                      # arms
    ell(0.63, 0.36, 0.05, 0.13, 0.52, 0.08)
    ell(0.45, 0.62, 0.06, 0.16, 0.5, 0.1)                        # legs
    ell(0.56, 0.62, 0.06, 0.16, 0.48, 0.1)
    plinth = (v > 0.78) & (v < 0.86) & (u > 0.12) & (u < 0.88)
    d[plinth] = 0.75 - (v[plinth] - 0.78) * 0.5
    legs = (v >= 0.86) & (((u > 0.15) & (u < 0.19)) | ((u > 0.81) & (u < 0.85)))
    d[legs] = 0.6
    shade = 0.35 + 0.65 * np.clip(np.gradient(d, axis=1) * -30 + 0.6, 0, 1)
    grain = np.random.default_rng(1).random((h, w)).astype(np.float32)
    img = np.clip(shade * (0.7 + 0.3 * grain), 0, 1) * (d > 0)
    return np.repeat(img[..., None], 3, -1), d


def load_gray(path, w, h):
    return np.asarray(Image.open(path).convert("L").resize((w, h), Image.BILINEAR), np.float32) / 255.0


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(a.seed)

    gw = a.grid
    src = vslib.FrameSource(a.input, gw, a.fps) if a.input else None
    dsrc = vslib.FrameSource(a.depth, gw, a.fps) if (a.depth and a.depth != "luma") else None
    if src is not None and dsrc is None:
        print("[depth_points] no depth map: using blurred luminance as depth (rough)", file=sys.stderr)
    gh = src.h if src is not None else int(round(gw * 1.25))
    aspect = gw / gh
    # per-pixel randoms, fixed for the whole clip so layers stay coherent when the source is a video
    jit = rng.uniform(-1, 1, (gh, gw, 2)).astype(np.float32) / gh
    rnd = rng.random((gh, gw))
    brt = np.exp(rng.normal(0, 0.35, (gh, gw))).astype(np.float32)          # log-normal grain brightness
    spd = rng.uniform(0.3, 1.0, (gh, gw)).astype(np.float32)
    phs = rng.random((gh, gw)).astype(np.float32)

    def frame_data(i):
        """Level -> Threshold -> TOP to POP for source frame i: points, colours and layer membership."""
        if src is None:
            img, dep = procedural_figure(gw, gh)
        else:
            img = src.frame(i)
            if dsrc is not None:
                d = dsrc.frame(i)
                dep = np.asarray(Image.fromarray(vslib.to_uint8(d)).convert("L").resize((gw, gh)), np.float32) / 255
            else:
                dep = vslib.box_blur(vslib.luminance(img)[..., None], 3)[..., 0]
        if a.invert_depth:
            dep = 1 - dep
        dep = np.clip((dep - a.depth_black) / max(1 - a.depth_black, 1e-6), 0, 1) ** (1 / a.depth_gamma)
        yy, xx = np.nonzero(dep > a.threshold)
        P0 = np.stack([(xx / gw - 0.5) * aspect * 2, (0.5 - yy / gh) * 2, dep[yy, xx] * a.relief], 1)
        P0 = P0.astype(np.float32)
        P0[:, 2] -= 0.5 * a.relief
        P0[:, :2] += jit[yy, xx]                                                 # break the pixel grid
        if a.color == "mono":
            lum = vslib.luminance(img)[yy, xx]
            col = np.repeat((0.25 + 0.75 * lum)[:, None], 3, 1)
        else:
            col = img[yy, xx]
        col = (col * brt[yy, xx, None]).astype(np.float32)
        r = rnd[yy, xx]
        return P0, col, r < a.dust, r < a.scatter, spd[yy, xx], phs[yy, xx]

    P0, col, dust, scat, scat_speed, scat_phase = frame_data(0)
    wind = np.array([float(v) for v in a.wind.split(",")], np.float32)
    print(f"[depth_points] {len(P0):,} points ({gw}x{gh} grid)", file=sys.stderr)

    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    if a.audio:
        env = vslib.audio_bands(vslib.read_audio(a.audio), 22050, a.fps, total)
    else:
        env = vslib.synthetic_beat(total, a.fps, a.bpm)
    writer = vslib.VideoWriter(out, W, H, a.fps, audio_from=a.audio) if want_video else None
    dist = 2.4 / np.tan(np.radians(a.fov) / 2) / a.zoom * max(1.0, aspect / (W / H)) * 0.62
    hits = None
    t0 = time.time()
    for i in range(total):
        t = i / a.fps
        kk = i / max(total - 1, 1)
        kick, snare = float(env["kick"][i]), float(env["snare"][i])
        if src is not None and src.n > 1 and i > 0:                              # video: new depth frame
            P0, col, dust, scat, scat_speed, scat_phase = frame_data(i)
        if not want_video:
            kick, snare = 0.6, 0.5                                               # a still shows a mid-hit state
        # layer 1: everything, noise amp rises with the kick (Noise POP amplitude <- Math <- Lag <- kick)
        nz = vslib.fine_noise(P0, t, a.noise_freq, 1.2, seed=a.seed)
        P = P0 + nz * (a.noise + a.kick_gain * kick) * np.array([1, 1, 0.6], np.float32)
        # micro shiver on everything: high-frequency, low-amplitude harmonics (grain never sits still)
        P += vslib.fine_noise(P0 * 3.1, t * 2.3, a.noise_freq * 5, 3.0, seed=a.seed + 9, octaves=2) * a.noise * 0.5
        # layer 2: dust, a stronger, finer noise on the snare
        nz2 = vslib.fine_noise(P0[dust] * 2.3, t * 1.7, a.noise_freq * 1.8, 2.0, seed=a.seed + 1)
        P[dust] += nz2 * (a.noise * 2 + a.dust_gain * snare)
        # layer 3: scatter, particles drift off downwind and fade, then re-form (looping life)
        life = np.mod(t * 0.25 * scat_speed[scat] + scat_phase[scat], 1.0)
        P[scat] += (wind[None, :] * life[:, None] * a.scatter_dist
                    + vslib.fine_noise(P0[scat], t, 3.0, 0.8, seed=a.seed + 2) * 0.08 * life[:, None])
        c = col.copy()
        c[scat] *= (1 - life[:, None]) ** 1.5
        c *= (0.85 + 0.35 * kick)                                                # flash a little on the beat
        cam = vslib.Camera(W * S, H * S, a.fov, dist, a.yaw + (kk - 0.5) * a.orbit, a.pitch)
        if hits is None:
            hits = vslib.mean_hits(cam.project(P0)[0], W * S, H * S)
        img_o = vslib.render_particles_3d(P, c, cam, W, H, S, dof=a.dof, fog=a.fog, gain=a.gain, hits=hits)
        img_o = vslib.soft_bloom(img_o, radii=(max(1, W // 540), max(4, W // 120), max(12, W // 40)),
                                 weights=(0.3 * a.bloom, 0.25 * a.bloom, 0.2 * a.bloom), core=0.9)
        frame = vslib.to_uint8(vslib.tonemap(img_o, a.exposure))
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(time.time() - t0) / (i + 1):.2f} s/frame", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[depth_points] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
