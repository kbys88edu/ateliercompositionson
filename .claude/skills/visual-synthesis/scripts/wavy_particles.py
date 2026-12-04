#!/usr/bin/env python3
"""Method 07 — Wavy particle sheets in the wind (code-only port of TD 'Wavy Particle Systems with POPs').

TD network (tutorial)                                   code equivalent here
  Line / Plane POP (emitter)                            emitter line across x, several stacked lines (--sheets)
  Particle POP (Birth from points, Life Expect)          persistent particles, age = frac(t/life + phase)
  Math Mix POP  driven by PartLifeNormalized            position = f(emit x, life 0..1, time):
     (P += wave(P, life) * life, scale by life)            travel downwind + travelling waves + folds, amplitude
                                                           grows with life -> silk / flag ribbons
  Noise POP (optional)                                  small curl-noise flutter, gusts in time
  Ramp TOP -> Lookup by PartLifeNormalized              colour along life (deep blue -> cyan -> white)
  Render (point sprites, additive) -> Bloom/Blur TOPs   soft sprites + motion streaks + soft bloom + tonemap

Soft + windy texture comes from: life fade-in/out (sin π·life), sub-frame motion streaks along the wind,
gust envelope (amplitude/speed breathe over seconds), fine flutter noise, depth-dependent sprite size,
and a stacked soft bloom with filmic roll-off (no hard white clipping).

Examples:
  python3 wavy_particles.py --out wavy.png
  python3 wavy_particles.py --out wavy.mp4 --seconds 8
  python3 wavy_particles.py --out wavy.mp4 --palette ember --gust 0.8 --streak 6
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

PALETTES = {   # ramp over PartLifeNormalized
    "ice":   [(0.0, (0.00, 0.05, 0.25)), (0.35, (0.00, 0.35, 0.95)), (0.7, (0.10, 0.75, 1.00)), (1.0, (0.75, 0.95, 1.00))],
    "ember": [(0.0, (0.20, 0.02, 0.00)), (0.4, (0.85, 0.25, 0.02)), (0.75, (1.00, 0.65, 0.20)), (1.0, (1.00, 0.95, 0.80))],
    "mist":  [(0.0, (0.10, 0.10, 0.14)), (0.5, (0.55, 0.58, 0.66)), (1.0, (0.97, 0.97, 1.00))],
    "aurora": [(0.0, (0.02, 0.10, 0.12)), (0.4, (0.05, 0.75, 0.55)), (0.75, (0.40, 0.55, 1.00)), (1.0, (0.95, 0.85, 1.00))],
}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--size", default="1080x1350")
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--particles", type=int, default=600000)
    p.add_argument("--sheets", type=int, default=3, help="stacked emitter lines (ribbons)")
    p.add_argument("--life", type=float, default=6.0, help="Life Expect (s): time to cross the frame")
    p.add_argument("--travel", type=float, default=3.2, help="distance travelled downwind over one life")
    p.add_argument("--amp", type=float, default=0.42, help="wave amplitude at end of life")
    p.add_argument("--freq", type=float, default=1.3, help="wave frequency along the sheet")
    p.add_argument("--wave-speed", type=float, default=0.6, help="how fast waves run along the sheet")
    p.add_argument("--fold", type=float, default=0.3, help="fold/curl-over strength (silk overlaps)")
    p.add_argument("--gust", type=float, default=0.5, help="0..1 how much amplitude/speed breathe over time")
    p.add_argument("--flutter", type=float, default=0.06, help="large-scale curl-noise sway (units)")
    p.add_argument("--noise-amp", type=float, default=0.11, help="fine animated 3D noise displacement (units, ~Noise POP Amplitude)")
    p.add_argument("--noise-freq", type=float, default=2.2, help="fine noise frequency (1/Period)")
    p.add_argument("--noise-speed", type=float, default=2.4, help="how fast the fine noise moves (time = 4th dim)")
    p.add_argument("--dof", type=float, default=7, help="depth-of-field blur radius px at near/far (0 = off)")
    p.add_argument("--fog", type=float, default=0.9, help="far particles fade (depth cue)")
    p.add_argument("--orbit", type=float, default=24, help="camera yaw sweep over the clip (parallax)")
    p.add_argument("--dolly", type=float, default=0.12, help="camera pushes in by this fraction over the clip")
    p.add_argument("--spread", type=float, default=0.02, help="sheet thickness (softness of the ribbon)")
    p.add_argument("--streak", type=int, default=4, help="motion-streak samples per particle (1 = dots)")
    p.add_argument("--streak-len", type=float, default=0.5, help="streak length in frames")
    p.add_argument("--palette", default="ice", choices=sorted(PALETTES))
    p.add_argument("--input", help="image/video: ribbons are coloured by it (u = emit position, v = life)")
    p.add_argument("--exposure", type=float, default=4.0)
    p.add_argument("--bloom", type=float, default=1.0, help="soft bloom amount")
    p.add_argument("--yaw", type=float, default=-8)
    p.add_argument("--pitch", type=float, default=30)
    p.add_argument("--fov", type=float, default=42)
    p.add_argument("--zoom", type=float, default=1.6)
    p.add_argument("--ssaa", type=int, default=2)
    p.add_argument("--seed", type=int, default=4)
    return p.parse_args(argv)


class Sheets:
    def __init__(self, a, rng):
        n = a.particles
        self.a = a
        self.x0 = rng.uniform(-2.6, 2.6, n).astype(np.float32)           # emitter line position
        self.sheet = rng.integers(0, a.sheets, n)
        self.phase = rng.random(n).astype(np.float32)                    # birth offset
        self.jit = rng.normal(0, 1, (n, 3)).astype(np.float32)           # thickness
        sh = np.arange(a.sheets, dtype=np.float32)
        self.y_off = ((sh - (a.sheets - 1) / 2) * 0.45)[self.sheet]
        self.sh_phase = (sh * 2.1)[self.sheet]
        self.sh_freq = (1.0 + sh * 0.17)[self.sheet]
        self.field = vslib.CurlField("sines", scale=3.0, octaves=2, seed=a.seed, evolve=0.6)

    def gust(self, t):
        g = self.a.gust
        return 1.0 + g * (0.35 * np.sin(t * 0.7) + 0.25 * np.sin(t * 1.9 + 1.3) + 0.15 * np.sin(t * 3.7 + 0.4))

    def positions(self, t):
        a = self.a
        life = np.mod(t / a.life + self.phase, 1.0)                      # PartLifeNormalized
        g = self.gust(t)
        x, f = self.x0, a.freq * self.sh_freq
        z = 1.0 - life * a.travel                                         # downwind (away from camera)
        x = x + 0.25 * life * np.sin(t * 0.3 + self.sh_phase)             # sideways drift
        ph = f * x * 2.0 + f * z * 1.4 - t * a.wave_speed * 6.283 * g * 0.25 + self.sh_phase
        amp = a.amp * (0.25 + life) * g                                   # Math Mix scaled by life
        y = self.y_off - 0.3 + amp * np.sin(ph) + amp * 0.35 * np.sin(ph * 2.3 + x * 1.7)
        z = z + a.fold * life * g * np.cos(ph)                            # folds -> overlapping silk
        P = np.stack([x, y, z], 1).astype(np.float32)
        if a.flutter > 0:                                                 # big slow sway
            v = self.field.velocity(P * 0.8, t)
            P += v / (np.sqrt((v ** 2).sum(1).mean()) + 1e-6) * a.flutter * (0.3 + life)[:, None] * g
        if a.noise_amp > 0:                                               # Noise POP (Simplex 4D, time = 4th dim)
            # sampled in each particle's OWN coordinates (emit x, distance travelled, sheet) so the noise
            # rides along with the ribbon and visibly flutters it, instead of being a static bump field
            M = np.stack([self.x0, life * a.travel, self.sheet.astype(np.float32) * 1.7], 1)
            nz = vslib.fine_noise(M, t, a.noise_freq, a.noise_speed * g, seed=a.seed)
            P += nz * np.array([0.5, 1.0, 0.7], np.float32) * a.noise_amp * (0.3 + life)[:, None]
        P += self.jit * a.spread * (0.4 + life)[:, None]
        return P, life


def main(argv=None):
    a = parse_args(argv)
    out = Path(a.out)
    W, H = parse_wh(a.size)
    S = max(1, a.ssaa)
    rng = np.random.default_rng(a.seed)
    sheets = Sheets(a, rng)
    ramp = PALETTES[a.palette]
    want_video = out.suffix.lower() in vslib.VIDEO_EXT
    total = max(1, int(round(a.seconds * a.fps))) if want_video else 1
    writer = vslib.VideoWriter(out, W, H, a.fps) if want_video else None
    dist = 2.0 / (np.tan(np.radians(a.fov) / 2) * min(W / H, 1.0)) / a.zoom
    print(f"[wavy_particles] {a.particles:,} particles x {a.streak} streak samples, {total} frame(s)", file=sys.stderr)
    src = vslib.FrameSource(a.input, 480, a.fps) if a.input else None
    t0 = time.time()
    for i in range(total):
        t = i / a.fps + 3.0                                               # start mid-flow, not empty
        kk = i / max(total - 1, 1)
        cam = vslib.Camera(W * S, H * S, a.fov, dist * (1 - a.dolly * kk),
                           a.yaw + (kk - 0.5) * a.orbit + 3 * np.sin(t * 0.2), a.pitch + 4 * np.sin(t * 0.13))
        acc, hits = None, None
        for k in range(max(1, a.streak)):                                 # motion streaks (sub-frame samples)
            ts = t - k / max(1, a.streak - 1 if a.streak > 1 else 1) * a.streak_len / a.fps
            P, life = sheets.positions(ts)
            fade = np.sin(np.pi * life) ** 1.5                            # soft birth & death
            if src is not None:
                col = src.sample((sheets.x0 + 2.6) / 5.2, 1 - life, i) * 1.6 * fade[:, None]
            else:
                col = vslib.ramp(life, ramp) * fade[:, None]
            if hits is None:
                hits = vslib.mean_hits(cam.project(P)[0], W * S, H * S)
            img = vslib.render_particles_3d(P, col, cam, W, H, S, dof=a.dof, fog=a.fog, hits=hits)
            acc = img if acc is None else acc + img
        img = acc / max(1, a.streak)
        img = vslib.soft_bloom(img, radii=(max(1, W // 540), max(3, W // 180), max(8, W // 60)),
                               weights=(0.4 * a.bloom, 0.25 * a.bloom, 0.18 * a.bloom), core=0.85)
        frame = vslib.to_uint8(vslib.tonemap(img, a.exposure))
        if writer:
            writer.write(frame)
        else:
            Image.fromarray(frame).save(out)
        if (i + 1) % 30 == 0:
            print(f"  frame {i + 1}/{total}  {(i + 1) / (time.time() - t0):.2f} fps", file=sys.stderr)
    if writer:
        writer.close()
    print(f"[wavy_particles] wrote {out} ({time.time() - t0:.1f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
