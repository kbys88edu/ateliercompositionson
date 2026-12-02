"""Click / knock / pop sound design synced to each element's appearance.

Cues are detected from the renderer itself: consecutive grain-free frames are
compared, and every frame where something new appears gets a sound. The size
of the change picks the sound family. Writes a 48 kHz stereo WAV.
"""
import sys
import wave

import numpy as np
from PIL import Image

OUT_WAV = sys.argv[1] if len(sys.argv) > 1 else "sfx.wav"
sys.argv = [sys.argv[0]]  # keep render.py's argv parsing quiet
import render  # noqa: E402
import ambient  # noqa: E402  (chords, so effects are tuned to the harmony)

SR = 48000
FPS = render.FPS
N = int(render.TOTAL * FPS)
rng = np.random.default_rng(11)


def small_gray(img):
    return np.asarray(img.convert("L").resize((270, 480), Image.BILINEAR), dtype=np.int16)


def detect_cues():
    cues, prev = [], None
    for i in range(N):
        cur = small_gray(render.frame_at(i / FPS))
        if prev is not None:
            changed = float(np.mean(np.abs(cur - prev) > 14))
            if changed > 0.0015:
                cues.append((i / FPS, changed))
        prev = cur
    return cues


def env(n, decay):
    t = np.arange(n) / SR
    return np.exp(-t / decay)


def chord_pitch_classes(t):
    """Frequencies (any octave) of the chord sounding at time t."""
    acc = 0.0
    for dur, chord in zip(ambient.SCENES, ambient.CHORDS):
        if t < acc + dur:
            break
        acc += dur
    bass, mid, top = chord
    return [ambient.hz(n) for n in bass + mid + top]


def place(freqs, lo, hi):
    """All octave transpositions of the chord tones that fall in [lo, hi]."""
    out = set()
    for f in freqs:
        g = f
        while g > lo:
            g /= 2
        while g < lo:
            g *= 2
        while g <= hi:
            out.add(round(g, 3))
            g *= 2
    return sorted(out)


def kachi(tone):
    """Light dry click with a faint tone on a chord pitch."""
    n = int(0.03 * SR)
    noise = np.diff(rng.normal(0, 1, n), prepend=0)
    t = np.arange(n) / SR
    return (0.55 * noise + 0.35 * np.sin(2 * np.pi * tone * t)) * env(n, 0.0035)


def kacha(tone1, tone2):
    """Double click, a few ms apart, each on a chord pitch."""
    a, b = kachi(tone1), kachi(tone2) * 0.8
    gap = int(0.018 * SR)
    out = np.zeros(len(a) + gap)
    out[: len(a)] += a
    out[gap: gap + len(b)] += b
    return out


def glass(f0, upper, length, decays, gain):
    """Glass-like ring whose partials are all chord tones: a fundamental plus
    chord tones in higher octaves (non-integer spacing keeps the glass colour)."""
    n = int(length * SR)
    t = np.arange(n) / SR
    freqs = [f0] + upper
    amps = [1.0, 0.5, 0.28, 0.15, 0.08][: len(freqs)]
    out = np.zeros(n)
    for f, a, d in zip(freqs, amps, decays):
        out += a * np.sin(2 * np.pi * f * t + float(rng.uniform(0, 2 * np.pi))) * np.exp(-t / d)
    strike = np.diff(rng.normal(0, 1, n), prepend=0) * np.exp(-t / 0.0007) * 0.4
    return (out * (1 - np.exp(-t / 0.0004)) + strike) * gain


def pick_upper(freqs, f0, count, lo_mult, hi_mult):
    cands = [f for f in place(freqs, f0 * lo_mult, f0 * hi_mult) if abs(f / f0 - round(f / f0)) > 0.04]
    if len(cands) < count:
        cands = place(freqs, f0 * lo_mult, f0 * hi_mult)
    idx = np.sort(rng.choice(len(cands), size=min(count, len(cands)), replace=False))
    return [cands[i] for i in idx]


def toko(freqs):
    """Small glass bead (tiles): higher and shorter."""
    f0 = float(rng.choice(place(freqs, 2200, 3600)))
    upper = pick_upper(freqs, f0, 3, 1.9, 6.0)
    return glass(f0, upper, 0.22, [0.11, 0.06, 0.035, 0.02], 0.32)


def poko(freqs):
    """Glass tap (photos, scene changes)."""
    f0 = float(rng.choice(place(freqs, 1400, 2400)))
    upper = pick_upper(freqs, f0, 4, 1.9, 8.0)
    return glass(f0, upper, 0.45, [0.26, 0.16, 0.09, 0.05, 0.03], 0.45)


def choose(changed, t):
    freqs = chord_pitch_classes(t)
    high = place(freqs, 3000, 4500)
    if changed < 0.012:
        return kachi(float(rng.choice(high))), 0.55
    if changed < 0.06:
        a, b = rng.choice(high, size=2, replace=len(high) < 2)
        return kacha(float(a), float(b)), 0.75
    if changed < 0.2:
        return toko(freqs), 0.8
    return poko(freqs), 0.9


def main(out):
    cues = detect_cues()
    length = int((render.TOTAL + 0.5) * SR)
    mix = np.zeros((length, 2))
    for t, changed in cues:
        s, gain = choose(changed, t)
        pan = float(rng.uniform(-0.35, 0.35))
        start = int(t * SR)
        end = min(length, start + len(s))
        seg = s[: end - start] * gain
        mix[start:end, 0] += seg * (1 - pan)
        mix[start:end, 1] += seg * (1 + pan)
    # tiny room: two quiet early reflections
    for delay, g in ((0.011, 0.18), (0.023, 0.10)):
        d = int(delay * SR)
        mix[d:] += mix[:-d] * g
    peak = np.max(np.abs(mix)) or 1.0
    mix = mix / peak * 0.7
    pcm = (mix * 32767).astype(np.int16)
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"{len(cues)} cues")
    for t, c in cues:
        print(f"{t:6.2f}s  change={c:.3f}")


if __name__ == "__main__":
    main(OUT_WAV)
