"""Render the background parts on Studio Cucurbits VST3 instruments.

Reads the MIDI files from export_midi.py and plays each one on its instrument
through pedalboard (VST3 host), very softly (ppp) with fragile extended
techniques. Each voice of a chord is rendered on its own plugin instance so the
monophonic models keep every chord tone. The instruments' own rooms are turned
off; ambient.py adds the shared hall reverb.

    python3 cucurbits_bed.py VST3_DIR MIDI_DIR OUT_DIR

VST3_DIR holds Violin.vst3, Flute.vst3, Clarinet.vst3, Cello.vst3.
Writes OUT_DIR/bed_<instrument>.wav (stereo, 48 kHz, 24.4 s + tail).
Needs: pip install pedalboard mido
"""
import os
import sys
import wave

import mido
import numpy as np
import pedalboard

import ambient

SR = ambient.SR
TAIL = 1.5
VELOCITY = 22  # ppp

STRINGS_COMMON = {"room": "Off", "dry_wet": 0.0, "vibrato_amount": "±3 ¢",
                  "vel_sync": True, "players": 1.0}

# Each layer: (plugin, parameters, pitch offset in semitones, gain)
LAYERS = {
    # violin: harmonics, light fast bow near the bridge -> airy, rustling highs
    "violin": [("Violin", dict(STRINGS_COMMON, articulation="Harmonic", bow_zone="Ponticello",
                               bow_pressure=18.0, bow_speed=55.0, attack=700.0), 0, 1.0)],
    # flute: air tone plus a thin flutter layer on the same pitch
    "flute": [("Flute", {"room": "Off", "dry_wet": 0.0, "mode": "Air", "air": 0.35,
                         "key_noise": 0.0, "attack": 0.8, "release": 0.7}, 0, 1.0),
              ("Flute", {"room": "Off", "dry_wet": 0.0, "mode": "Flutter", "air": 0.22,
                         "key_noise": 0.0, "attack": 0.8, "release": 0.7}, 0, 0.45)],
    # clarinet: breath, an octave above the bass line (the bass notes lie below the
    # clarinet's range); +2 because the B-flat model sounds a tone below written pitch
    "clarinet": [("Clarinet", {"room": "Off", "dry_wet": 0.0, "preset": "Air", "technique": "Air",
                               "air": 0.3, "key_noise": 0.0, "attack": 0.8, "release": 0.7}, 14, 1.0)],
    # strings: noise-like fine tremolo, sul ponticello, very light
    "cello": [("Cello", dict(STRINGS_COMMON, figure="Tremolo", bow_zone="Ponticello",
                             bow_pressure=22.0, bow_speed=45.0, attack=120.0, out_db=0.0), 0, 1.0)],
}


def read_notes(path):
    """Return [(start_s, end_s, note)] from a type-1 MIDI file at 60 BPM."""
    mid = mido.MidiFile(path)
    t, active, notes = 0.0, {}, []
    for msg in mido.merge_tracks(mid.tracks):
        t += mido.tick2second(msg.time, mid.ticks_per_beat, 1_000_000)
        if msg.type == "note_on" and msg.velocity > 0:
            active[msg.note] = t
        elif msg.type in ("note_off", "note_on") and msg.note in active:
            notes.append((active.pop(msg.note), t, msg.note))
    return sorted(notes)


def split_voices(notes):
    """Voice k = k-th lowest note of each chord (notes sharing a start time)."""
    voices = {}
    for start in sorted({n[0] for n in notes}):
        chord = sorted([n for n in notes if n[0] == start], key=lambda n: n[2])
        for k, n in enumerate(chord):
            voices.setdefault(k, []).append(n)
    return list(voices.values())


def render_voice(vst, params, notes, shift, duration):
    plugin = pedalboard.load_plugin(vst)
    for k, v in params.items():
        setattr(plugin, k, v)
    msgs = []
    for s, e, n in notes:
        # restrike slightly before the chord boundary so legato notes don't glue
        msgs.append(mido.Message("note_on", note=n + shift, velocity=VELOCITY, time=s))
        msgs.append(mido.Message("note_off", note=n + shift, velocity=0, time=max(s, e - 0.02)))
    audio = plugin(msgs, duration=duration, sample_rate=SR, num_channels=2, buffer_size=512)
    return audio.T.astype(np.float64)


def write_wav(path, x):
    peak = np.max(np.abs(x)) + 1e-12
    pcm = (x / peak * 0.5 * 32767).astype(np.int16)  # level is set later in ambient.py
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def main(vst_dir, midi_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    duration = ambient.TOTAL + TAIL
    for name, layers in LAYERS.items():
        notes = read_notes(os.path.join(midi_dir, f"reel_bed_{name}.mid"))
        voices = split_voices(notes)
        mix = np.zeros((int(duration * SR), 2))
        for plug, params, shift, gain in layers:
            vst = os.path.join(vst_dir, f"{plug}.vst3")
            for i, v in enumerate(voices):
                y = render_voice(vst, params, v, shift, duration)[: len(mix)]
                # spread the voices a little across the stereo field
                p = -0.5 + (i / max(1, len(voices) - 1)) if len(voices) > 1 else 0.0
                y = y * np.array([(1 - p) ** 0.5, (1 + p) ** 0.5]) / 2 ** 0.5
                mix[: len(y)] += gain * y
        rms = 20 * np.log10(np.sqrt(np.mean(mix ** 2)) + 1e-12)
        path = os.path.join(out_dir, f"bed_{name}.wav")
        write_wav(path, mix)
        print(f"{path}: {len(voices)} voice(s), raw rms {rms:.1f} dBFS")


if __name__ == "__main__":
    main(*sys.argv[1:4])
