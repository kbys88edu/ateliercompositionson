"""Background bed: fragile extended-technique textures on floating 9th/11th chords.

Flute air + flutter, violin harmonics, clarinet breath, string tremolo — all made
from band-limited noise (no plain sine tones), then a long synthetic hall reverb.
Mixed under the click/glass effects track. Usage:
    python3 ambient.py sfx.wav out.wav
    python3 ambient.py sfx.wav out.wav --stems DIR

With --stems, the bed is the Studio Cucurbits recordings made by
cucurbits_bed.py (DIR/bed_violin.wav, bed_flute.wav, bed_clarinet.wav,
bed_cello.wav) instead of the noise synthesis; reverb, low cut and levels are
the same.
"""
import sys
import wave

import numpy as np

SR = 48000
rng = np.random.default_rng(23)
SCENES = [3.6, 4.0, 4.0, 4.2, 4.0, 4.6]  # must match render.py
TOTAL = sum(SCENES)
XF = 0.6  # chord crossfade (s)


def hz(note):
    names = {"C": -9, "C#": -8, "D": -7, "D#": -6, "E": -5, "F": -4, "F#": -3,
             "G": -2, "G#": -1, "A": 0, "A#": 1, "B": 2}
    name, octave = note[:-1], int(note[-1])
    return 440.0 * 2 ** ((names[name] + 12 * (octave - 4)) / 12)


CHORDS = [  # bass, middle (tremolo), top (flute / harmonics)
    (["D3"], ["A3", "E4", "F#4", "C#5"], ["G#5", "E5"]),      # Dmaj9#11
    (["B2"], ["F#3", "A3", "C#4", "D4"], ["E5", "C#5"]),      # Bm11
    (["G2"], ["D3", "A3", "B3", "F#4"], ["C#5", "A4"]),       # Gmaj9#11
    (["E3"], ["B3", "D4", "F#4", "G4"], ["A4", "F#4"]),       # Em11
    (["C3"], ["G3", "B3", "D4", "F#4"], ["E5", "D5"]),        # Cmaj9#11
    (["D3"], ["A3", "E4", "F#4", "B4"], ["G#5", "C#5"]),      # Dmaj9#11(13)
]


def band_noise(n, bands):
    """Noise shaped in the frequency domain: bands = [(center_hz, width_hz, amp)]."""
    spec = np.fft.rfft(rng.normal(0, 1, n))
    f = np.fft.rfftfreq(n, 1 / SR)
    mask = np.zeros_like(f)
    for c, w, a in bands:
        mask += a * np.exp(-0.5 * ((f - c) / w) ** 2)
    y = np.fft.irfft(spec * mask, n)
    return y / (np.std(y) + 1e-9)


def smooth_rand(n, rate_hz, lo=0.0, hi=1.0):
    """Slowly wandering random curve (for swells and flicker)."""
    k = max(2, int(n / SR * rate_hz) + 2)
    pts = rng.uniform(lo, hi, k)
    x = np.linspace(0, k - 1, n)
    i = np.floor(x).astype(int).clip(0, k - 2)
    fr = x - i
    fr = fr * fr * (3 - 2 * fr)
    return pts[i] * (1 - fr) + pts[i + 1] * fr


def flute_air_flutter(n, f):
    t = np.arange(n) / SR
    tone = band_noise(n, [(f, 6, 1.0), (2 * f, 8, 0.35)])
    air = band_noise(n, [(6000, 2200, 1.0)])
    rate = 24 + 3 * smooth_rand(n, 0.7)
    flutter = 0.55 + 0.45 * np.sin(2 * np.pi * np.cumsum(rate) / SR)
    swell = smooth_rand(n, 0.6, 0.15, 1.0)
    return (0.6 * tone + 0.5 * air) * flutter * swell


def violin_harmonic(n, f):
    shimmer = smooth_rand(n, 9, 0.25, 1.0) * smooth_rand(n, 0.8, 0.4, 1.0)
    tone = band_noise(n, [(f, 3, 1.0), (2 * f, 4, 0.15)])
    bow = band_noise(n, [(f * 1.5, 900, 1.0)]) * 0.12
    return (tone + bow) * shimmer


def clarinet_breath(n, f):
    bands = [(f * k, 10 + 3 * k, 1.0 / k) for k in (1, 3, 5, 7, 9)]
    body = band_noise(n, bands)
    breath = band_noise(n, [(1400, 700, 1.0)]) * 0.6
    swell = smooth_rand(n, 0.35, 0.2, 1.0)
    return (0.7 * body + breath) * swell


def string_tremolo(n, f):
    bands = [(f * k, 3 + k, 1.0 / k ** 0.9) for k in range(1, 8)]
    body = band_noise(n, bands)
    hiss = band_noise(n, [(f * 6, f, 1.0)]) * 0.15
    rate = float(rng.uniform(13, 17)) + 1.5 * smooth_rand(n, 1.2, -1, 1)
    trem = 0.5 + 0.5 * np.abs(np.sin(np.pi * np.cumsum(rate) / SR))
    return (body + hiss) * trem * smooth_rand(n, 0.5, 0.5, 1.0)


def pan(sig, p):
    return np.stack([sig * (1 - p) ** 0.5, sig * (1 + p) ** 0.5], axis=1) / 2 ** 0.5


def scene_bed(n, chord):
    bass, mid, top = chord
    out = np.zeros((n, 2))
    out += pan(clarinet_breath(n, hz(bass[0])), -0.1) * 0.55
    for i, note in enumerate(mid):
        out += pan(string_tremolo(n, hz(note) * 2), -0.6 + 0.4 * i) * 0.22
    out += pan(flute_air_flutter(n, hz(top[0]) * 2), 0.35) * 0.35
    for i, note in enumerate(top):
        out += pan(violin_harmonic(n, hz(note) * 4), 0.5 - 0.9 * i) * 0.20
    return out


def hall_ir(seconds=3.6):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    decay = np.exp(-6.9 * t / seconds)
    ir = rng.normal(0, 1, (n, 2)) * decay[:, None]
    # darken the tail: a gentle one-pole lowpass whose cutoff falls over time
    for ch in range(2):
        y, a_prev = np.zeros(n), 0.0
        x = ir[:, ch]
        alpha = 0.55 + 0.4 * (t / seconds)
        for i in range(0, n, 256):
            a = alpha[i]
            seg = x[i:i + 256]
            out = np.empty_like(seg)
            for j, v in enumerate(seg):
                a_prev = a * a_prev + (1 - a) * v
                out[j] = a_prev
            y[i:i + 256] = out
        ir[:, ch] = y
    pre = int(0.022 * SR)
    ir = np.vstack([np.zeros((pre, 2)), ir])
    return ir / np.sqrt(np.sum(ir ** 2, axis=0))


def convolve(x, ir):
    n = len(x) + len(ir) - 1
    size = 1 << (n - 1).bit_length()
    out = np.zeros((n, 2))
    for ch in range(2):
        out[:, ch] = np.fft.irfft(np.fft.rfft(x[:, ch], size) * np.fft.rfft(ir[:, ch], size), size)[:n]
    return out


def highpass(x, fc, order=4):
    """Zero-phase Butterworth-shaped highpass in the frequency domain."""
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    with np.errstate(divide="ignore"):
        g = 1.0 / np.sqrt(1.0 + (fc / np.maximum(f, 1e-6)) ** (2 * order))
    g[0] = 0.0
    out = np.empty_like(x)
    for ch in range(x.shape[1]):
        out[:, ch] = np.fft.irfft(np.fft.rfft(x[:, ch]) * g, n)
    return out


def read_wav(path):
    with wave.open(path) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2)
    return x.astype(np.float64) / 32768


def write_wav(path, x):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


# relative loudness of each recorded part (dB, after RMS matching)
STEM_LEVELS = {"violin": -2.0, "flute": 0.0, "clarinet": -3.0, "cello": -2.0}


def stems_bed(stem_dir, length):
    bed = np.zeros((length, 2))
    for name, db in STEM_LEVELS.items():
        x = read_wav(f"{stem_dir}/bed_{name}.wav")[:length]
        x = x / (np.sqrt(np.mean(x ** 2)) + 1e-12) * 10 ** (db / 20)
        bed[: len(x)] += x
    return bed


def synth_bed(length):
    bed = np.zeros((length, 2))
    start = 0.0
    for dur, chord in zip(SCENES, CHORDS):
        s0 = max(0.0, start - XF / 2)
        s1 = min(TOTAL + 0.5, start + dur + XF / 2)
        n = int((s1 - s0) * SR)
        seg = scene_bed(n, chord)
        ramp = int(XF * SR)
        w = np.ones(n)
        w[:ramp] = np.sin(np.linspace(0, np.pi / 2, ramp)) ** 2
        w[-ramp:] = np.cos(np.linspace(0, np.pi / 2, ramp)) ** 2
        i0 = int(s0 * SR)
        bed[i0:i0 + n] += seg * w[:, None]
        start += dur
    return bed


def main(sfx_path, out_path, stem_dir=None):
    length = int((TOTAL + 0.5) * SR)
    bed = stems_bed(stem_dir, length) if stem_dir else synth_bed(length)

    ir = hall_ir()
    bed = highpass(bed, 220)
    wet = highpass(convolve(bed, ir)[:length], 260)
    bed = 0.45 * bed + 0.9 * wet

    fade_in, fade_out = int(1.0 * SR), int(1.5 * SR)
    end = int(TOTAL * SR)
    bed[:fade_in] *= np.linspace(0, 1, fade_in)[:, None] ** 2
    bed[end - fade_out:end] *= np.linspace(1, 0, fade_out)[:, None] ** 2
    bed[end:] = 0

    sfx = read_wav(sfx_path)[:length]
    sfx = np.vstack([sfx, np.zeros((length - len(sfx), 2))])
    sfx_wet = highpass(convolve(sfx, ir)[:length], 300)
    sfx = sfx + 0.18 * sfx_wet

    # bed sits well under the effects
    bed *= 10 ** ((-31 - rms_db(bed)) / 20)
    mix = highpass(bed + sfx, 100)
    peak = np.max(np.abs(mix))
    mix *= 0.89 / peak  # about -1 dBFS peak
    write_wav(out_path, mix[: int(TOTAL * SR)])
    write_wav(out_path.replace(".wav", "_bedonly.wav"), (bed * 0.89 / peak)[: int(TOTAL * SR)])
    print(f"bed rms {rms_db(bed * 0.89 / peak):.1f} dBFS, mix peak -1 dBFS")


if __name__ == "__main__":
    args = sys.argv[1:]
    stems = None
    if "--stems" in args:
        i = args.index("--stems")
        stems = args[i + 1]
        del args[i:i + 2]
    main(args[0], args[1], stems)
