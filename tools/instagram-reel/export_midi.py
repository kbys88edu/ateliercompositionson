"""Write one MIDI file per instrument for the reel's background harmony.

The parts follow ambient.py exactly (same chords, same scene lengths, 60 BPM so
one beat = one second), so they can be played on Studio Cucurbits instruments
(violin, flute, clarinet, cello) in a DAW or a VST host and replace the
synthesized bed. Pure Python, no dependencies.

    python3 export_midi.py out_dir/
"""
import os
import struct
import sys

import ambient

PPQ = 480
BPM = 60  # 1 beat == 1 second, so scene lengths in seconds map to beats


def note_number(name):
    return int(round(69 + 12 * __import__("math").log2(ambient.hz(name) / 440.0)))


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def track(events, name):
    """events: list of (tick, bytes). Returns an MTrk chunk."""
    data = bytearray()
    data += vlq(0) + b"\xff\x03" + vlq(len(name)) + name.encode()
    tempo = int(60_000_000 / BPM)
    data += vlq(0) + b"\xff\x51\x03" + tempo.to_bytes(3, "big")
    last = 0
    for tick, msg in sorted(events, key=lambda e: (e[0], e[1][0] & 0xF0 != 0x80)):
        data += vlq(tick - last) + msg
        last = tick
    data += vlq(0) + b"\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(data)) + bytes(data)


def write_midi(path, notes, name, velocity=28):
    """notes: list of (start_s, end_s, midi_note)."""
    ev = []
    for s, e, n in notes:
        ev.append((int(s * PPQ), bytes([0x90, n, velocity])))
        ev.append((int(e * PPQ), bytes([0x80, n, 0])))
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ)
    with open(path, "wb") as f:
        f.write(header + track(ev, name))


def parts():
    """Voice assignment mirrors ambient.scene_bed():
    clarinet = bass (breath), cello/strings = middle tones an octave up (tremolo),
    flute = top tone an octave up (air + flutter), violin = top two tones two
    octaves up (harmonics)."""
    out = {"clarinet": [], "cello": [], "flute": [], "violin": []}
    t = 0.0
    for dur, (bass, mid, top) in zip(ambient.SCENES, ambient.CHORDS):
        s, e = t, t + dur
        out["clarinet"] += [(s, e, note_number(bass[0]))]
        out["cello"] += [(s, e, note_number(n) + 12) for n in mid]
        out["flute"] += [(s, e, note_number(top[0]) + 12)]
        out["violin"] += [(s, e, note_number(n) + 24) for n in top]
        t = e
    return out


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    for name, notes in parts().items():
        path = os.path.join(out_dir, f"reel_bed_{name}.mid")
        write_midi(path, notes, name)
        print(path, len(notes), "notes")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "midi")
